from __future__ import annotations

import re
import secrets
import shlex
import shutil
import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path
from types import EllipsisType

from deployer.engine import CommandResult, DeployResult, DeploymentEngine
from deployer.errors import CommandError, DeployerError
from deployer.manifest import load_manifest
from deployer.oidc_probe import validate_issuer
from deployer.project_spec import build_project_spec, project_file_secret_root, validate_checkpoint_file
from deployer.runner import CommandRunner
from deployer.state import (
    DeploymentRecord,
    EnvironmentProfileRecord,
    EnvironmentProjectRecord,
    EnvironmentRecord,
    ProjectComponentRecord,
    ProjectDependencyRecord,
    ProjectEndpointRecord,
    ProjectResourceBindingRecord,
    ServiceRecord,
    StateStore,
)


DEFAULT_RUNTIME_DIR = Path("/var/lib/deployer")
_SERVICE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
_TARGET_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_URL_PREFIX_RE = re.compile(r"^$|^[a-z0-9][a-z0-9-]{0,62}$")
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
DEPLOY_MODES = {"manual", "webhook_auto", "webhook_gated"}
DEPLOY_SOURCES = {"branch", "tag"}
DEPLOY_PATTERN_TYPES = {"exact", "regex"}


@dataclass(frozen=True)
class ServiceRuntime:
    service: ServiceRecord
    environment: EnvironmentRecord
    project_dir: Path
    override_dir: Path
    env_file: Path
    ref: str | None
    commit_hash: str | None
    prepare_log: str


@dataclass(frozen=True)
class EnvironmentProjectRuntime:
    project: EnvironmentProjectRecord
    source_dir: Path
    override_dir: Path
    env_file: Path
    ref: str | None
    commit_hash: str | None
    prepare_log: str


@dataclass(frozen=True)
class ServiceHistory:
    service: ServiceRecord
    environments: tuple[EnvironmentRecord, ...]
    records: tuple[DeploymentRecord, ...]


@dataclass(frozen=True)
class SourceStatus:
    available: bool
    path_exists: bool
    is_git_repo: bool
    current_ref: str | None
    current_commit: str | None
    error: str | None = None


@dataclass(frozen=True)
class EnvironmentProjectConfig:
    project: EnvironmentProjectRecord
    components: tuple[ProjectComponentRecord, ...]
    endpoints: tuple[ProjectEndpointRecord, ...]
    dependencies: tuple[ProjectDependencyRecord, ...]
    resource_bindings: tuple[ProjectResourceBindingRecord, ...]


@dataclass(frozen=True)
class ResourceProvisionPlan:
    environment: str
    project: str
    binding: str
    resource: str
    resource_type: str
    config: dict
    outputs: dict[str, str]
    steps: tuple[str, ...]
    commands: tuple[tuple[str, ...], ...]
    warnings: tuple[str, ...] = ()


class CatalogError(DeployerError):
    pass


class ServiceCatalog:
    def __init__(
        self,
        state: StateStore,
        runtime_dir: Path = DEFAULT_RUNTIME_DIR,
        runner: CommandRunner | None = None,
    ):
        self.state = state
        self.runtime_dir = runtime_dir
        self.runner = runner or CommandRunner()

    def add_local(self, name: str, path: Path) -> ServiceRecord:
        _validate_service_name(name)
        self._ensure_service_absent(name)
        project_dir = path.resolve()
        if not project_dir.exists():
            raise CatalogError(f"Local source does not exist: {project_dir}")
        load_manifest(project_dir)
        try:
            return self.state.add_service(name, "local", str(project_dir))
        except sqlite3.IntegrityError as exc:
            raise CatalogError(f"Service already exists: {name}") from exc
        except ValueError as exc:
            raise CatalogError(f"Cannot add service {name}: {exc}") from exc

    def add_project_local(
        self,
        environment: str,
        name: str,
        path: Path,
        default_ref: str | None = None,
        compose_files: tuple[str, ...] = ("docker-compose.yml",),
        deploy_mode: str = "manual",
        deploy_source: str | None = None,
        deploy_pattern: str | None = None,
        deploy_pattern_type: str | None = None,
    ) -> EnvironmentProjectRecord:
        _validate_target_name(environment)
        _validate_service_name(name)
        _validate_compose_files(compose_files)
        _validate_deploy_policy(deploy_mode, deploy_source, deploy_pattern, deploy_pattern_type)
        source_path = path.resolve()
        if not source_path.exists():
            raise CatalogError(f"Local source does not exist: {source_path}")
        try:
            return self.state.add_project(
                environment,
                name,
                "local",
                str(source_path),
                default_ref=default_ref,
                compose_files=compose_files,
                deploy_mode=deploy_mode,
                deploy_source=deploy_source,
                deploy_pattern=deploy_pattern,
                deploy_pattern_type=deploy_pattern_type,
            )
        except KeyError as exc:
            raise CatalogError(f"Unknown environment: {environment}") from exc
        except sqlite3.IntegrityError as exc:
            raise CatalogError(f"Project already exists: {environment}/{name}") from exc
        except ValueError as exc:
            raise CatalogError(f"Cannot add project {environment}/{name}: {exc}") from exc

    def add_project_git(
        self,
        environment: str,
        name: str,
        git_url: str,
        default_ref: str | None = None,
        compose_files: tuple[str, ...] = ("docker-compose.yml",),
        deploy_mode: str = "manual",
        deploy_source: str | None = None,
        deploy_pattern: str | None = None,
        deploy_pattern_type: str | None = None,
    ) -> EnvironmentProjectRecord:
        _validate_target_name(environment)
        _validate_service_name(name)
        _validate_compose_files(compose_files)
        _validate_deploy_policy(deploy_mode, deploy_source, deploy_pattern, deploy_pattern_type)
        project_dir = self.project_dir(environment, name)
        repo_dir = project_dir / "repo"
        if repo_dir.exists():
            raise CatalogError(f"Repository already exists: {repo_dir}")
        project_dir.mkdir(parents=True, exist_ok=True)
        self.runner.run(["git", "clone", git_url, str(repo_dir)], cwd=project_dir)
        if default_ref:
            self.runner.run(["git", "checkout", default_ref], cwd=repo_dir)
        try:
            return self.state.add_project(
                environment,
                name,
                "git",
                str(repo_dir),
                source_url=git_url,
                default_ref=default_ref,
                compose_files=compose_files,
                deploy_mode=deploy_mode,
                deploy_source=deploy_source,
                deploy_pattern=deploy_pattern,
                deploy_pattern_type=deploy_pattern_type,
            )
        except KeyError as exc:
            raise CatalogError(f"Unknown environment: {environment}") from exc
        except sqlite3.IntegrityError as exc:
            raise CatalogError(f"Project already exists: {environment}/{name}") from exc
        except ValueError as exc:
            raise CatalogError(f"Cannot add project {environment}/{name}: {exc}") from exc

    def list_projects(self, environment: str | None = None) -> list[EnvironmentProjectRecord]:
        if environment is not None:
            _validate_target_name(environment)
        return self.state.list_projects(environment)

    def get_project(self, environment: str, name: str) -> EnvironmentProjectRecord:
        _validate_target_name(environment)
        _validate_service_name(name)
        try:
            return self.state.require_project(environment, name)
        except KeyError as exc:
            raise CatalogError(f"Unknown project: {environment}/{name}") from exc

    def update_project_policy(
        self,
        environment: str,
        name: str,
        deploy_mode: str,
        deploy_source: str | None = None,
        deploy_pattern: str | None = None,
        deploy_pattern_type: str | None = None,
    ) -> EnvironmentProjectRecord:
        _validate_target_name(environment)
        _validate_service_name(name)
        _validate_deploy_policy(deploy_mode, deploy_source, deploy_pattern, deploy_pattern_type)
        try:
            return self.state.update_project_policy(
                environment,
                name,
                deploy_mode,
                deploy_source,
                deploy_pattern,
                deploy_pattern_type,
            )
        except KeyError as exc:
            raise CatalogError(f"Unknown project: {environment}/{name}") from exc

    def remove_project(self, environment: str, name: str, delete_files: bool = False) -> bool:
        _validate_target_name(environment)
        _validate_service_name(name)
        removed = self.state.remove_project(environment, name)
        if delete_files:
            shutil.rmtree(self.project_dir(environment, name), ignore_errors=True)
        return removed

    def project_config(self, environment: str, name: str) -> EnvironmentProjectConfig:
        project = self.get_project(environment, name)
        return EnvironmentProjectConfig(
            project=project,
            components=tuple(self.state.list_components(environment, name)),
            endpoints=tuple(self.state.list_endpoints(environment, name)),
            dependencies=tuple(self.state.list_dependencies(environment, name)),
            resource_bindings=tuple(self.state.list_project_resource_bindings(environment, name)),
        )

    def add_component(
        self,
        environment: str,
        project: str,
        name: str,
        mode: str = "compose",
        compose_service: str | None = None,
        build_context: str | None = None,
        dockerfile: str | None = None,
        image: str | None = None,
        command: str | None = None,
        port: int | None = None,
        env_vars: dict[str, str] | None = None,
        shared_env_keys: tuple[str, ...] | None = (),
    ) -> ProjectComponentRecord:
        _validate_project_scope(environment, project)
        _validate_component_name(name)
        _validate_component(mode, compose_service, build_context, dockerfile, image, port)
        _validate_shared_env_keys(shared_env_keys)
        for key, value in (env_vars or {}).items():
            _validate_env_key(key)
            if "\n" in value:
                raise CatalogError("Environment values must be single-line")
        try:
            return self.state.add_component(
                environment,
                project,
                name,
                mode=mode,
                compose_service=compose_service,
                build_context=build_context,
                dockerfile=dockerfile,
                image=image,
                command=command,
                port=port,
                env_vars=env_vars,
                shared_env_keys=shared_env_keys,
            )
        except KeyError as exc:
            raise CatalogError(f"Unknown project: {environment}/{project}") from exc
        except sqlite3.IntegrityError as exc:
            raise CatalogError(f"Component already exists: {environment}/{project}/{name}") from exc

    def add_endpoint(
        self,
        environment: str,
        project: str,
        name: str,
        component: str,
        port: int,
        host: str | None = None,
        subdomain: str | None = None,
        path_prefix: str | None = None,
        auth: str = "none",
        middlewares: tuple[str, ...] = (),
        healthcheck_path: str | None = None,
    ) -> ProjectEndpointRecord:
        _validate_project_scope(environment, project)
        _validate_component_name(name)
        _validate_component_name(component)
        if port <= 0:
            raise CatalogError("Endpoint port must be positive")
        if not host and not subdomain:
            raise CatalogError("Endpoint must define host or subdomain")
        if host and subdomain:
            raise CatalogError("Endpoint must not define both host and subdomain")
        if auth not in {"none", "sso"}:
            raise CatalogError("Endpoint auth must be one of: none, sso")
        if path_prefix is not None and not path_prefix.startswith("/"):
            raise CatalogError("Endpoint path prefix must start with /")
        if healthcheck_path is not None and not healthcheck_path.startswith("/"):
            raise CatalogError("Endpoint healthcheck path must start with /")
        try:
            return self.state.add_endpoint(
                environment,
                project,
                name,
                component,
                port,
                host=host,
                subdomain=subdomain,
                path_prefix=path_prefix,
                auth=auth,
                middlewares=middlewares,
                healthcheck_path=healthcheck_path,
            )
        except KeyError as exc:
            raise CatalogError(f"Unknown project component: {environment}/{project}/{component}") from exc
        except sqlite3.IntegrityError as exc:
            raise CatalogError(f"Endpoint already exists: {environment}/{project}/{name}") from exc

    def update_component(
        self,
        environment: str,
        project: str,
        name: str,
        mode: str = "compose",
        compose_service: str | None = None,
        build_context: str | None = None,
        dockerfile: str | None = None,
        image: str | None = None,
        command: str | None = None,
        port: int | None = None,
        env_vars: dict[str, str] | None = None,
        shared_env_keys: tuple[str, ...] | None | EllipsisType = ...,
    ) -> ProjectComponentRecord:
        _validate_project_scope(environment, project)
        _validate_component_name(name)
        _validate_component(mode, compose_service, build_context, dockerfile, image, port)
        if shared_env_keys is not ...:
            _validate_shared_env_keys(shared_env_keys)
        for key, value in (env_vars or {}).items():
            _validate_env_key(key)
            if "\n" in value:
                raise CatalogError("Environment values must be single-line")
        try:
            return self.state.update_component(
                environment,
                project,
                name,
                mode=mode,
                compose_service=compose_service,
                build_context=build_context,
                dockerfile=dockerfile,
                image=image,
                command=command,
                port=port,
                env_vars=env_vars,
                shared_env_keys=shared_env_keys,
            )
        except KeyError as exc:
            raise CatalogError(f"Unknown component: {environment}/{project}/{name}") from exc

    def delete_component(self, environment: str, project: str, name: str) -> bool:
        _validate_project_scope(environment, project)
        _validate_component_name(name)
        return self.state.delete_component(environment, project, name)

    def update_endpoint(
        self,
        environment: str,
        project: str,
        name: str,
        component: str,
        port: int,
        host: str | None = None,
        subdomain: str | None = None,
        path_prefix: str | None = None,
        auth: str = "none",
        middlewares: tuple[str, ...] = (),
        healthcheck_path: str | None = None,
    ) -> ProjectEndpointRecord:
        _validate_project_scope(environment, project)
        _validate_component_name(name)
        _validate_component_name(component)
        if port <= 0:
            raise CatalogError("Endpoint port must be positive")
        if not host and not subdomain:
            raise CatalogError("Endpoint must define host or subdomain")
        if host and subdomain:
            raise CatalogError("Endpoint must not define both host and subdomain")
        if auth not in {"none", "sso"}:
            raise CatalogError("Endpoint auth must be one of: none, sso")
        if path_prefix is not None and not path_prefix.startswith("/"):
            raise CatalogError("Endpoint path prefix must start with /")
        if healthcheck_path is not None and not healthcheck_path.startswith("/"):
            raise CatalogError("Endpoint healthcheck path must start with /")
        try:
            return self.state.update_endpoint(
                environment,
                project,
                name,
                component=component,
                port=port,
                host=host,
                subdomain=subdomain,
                path_prefix=path_prefix,
                auth=auth,
                middlewares=middlewares,
                healthcheck_path=healthcheck_path,
            )
        except KeyError as exc:
            raise CatalogError(f"Unknown endpoint or component: {environment}/{project}/{name}") from exc

    def delete_endpoint(self, environment: str, project: str, name: str) -> bool:
        _validate_project_scope(environment, project)
        _validate_component_name(name)
        return self.state.delete_endpoint(environment, project, name)

    def add_dependency(
        self,
        environment: str,
        project: str,
        name: str,
        type: str,
        target: str,
        outputs: dict[str, str] | None = None,
    ) -> ProjectDependencyRecord:
        _validate_project_scope(environment, project)
        _validate_component_name(name)
        if not type.strip():
            raise CatalogError("Dependency type must be non-empty")
        if not target.strip():
            raise CatalogError("Dependency target must be non-empty")
        for key, value in (outputs or {}).items():
            _validate_env_key(key)
            if "\n" in value:
                raise CatalogError("Dependency outputs must be single-line")
        try:
            return self.state.add_dependency(environment, project, name, type, target, outputs=outputs)
        except KeyError as exc:
            raise CatalogError(f"Unknown project: {environment}/{project}") from exc
        except sqlite3.IntegrityError as exc:
            raise CatalogError(f"Dependency already exists: {environment}/{project}/{name}") from exc

    def update_dependency(
        self,
        environment: str,
        project: str,
        name: str,
        type: str,
        target: str,
        outputs: dict[str, str] | None = None,
    ) -> ProjectDependencyRecord:
        _validate_project_scope(environment, project)
        _validate_component_name(name)
        if not type.strip():
            raise CatalogError("Dependency type must be non-empty")
        if not target.strip():
            raise CatalogError("Dependency target must be non-empty")
        for key, value in (outputs or {}).items():
            _validate_env_key(key)
            if "\n" in value:
                raise CatalogError("Dependency outputs must be single-line")
        try:
            return self.state.update_dependency(environment, project, name, type=type, target=target, outputs=outputs)
        except KeyError as exc:
            raise CatalogError(f"Unknown dependency: {environment}/{project}/{name}") from exc

    def delete_dependency(self, environment: str, project: str, name: str) -> bool:
        _validate_project_scope(environment, project)
        _validate_component_name(name)
        return self.state.delete_dependency(environment, project, name)

    def add_environment_resource(
        self,
        environment: str,
        name: str,
        type: str,
        config: dict | None = None,
    ):
        _validate_target_name(environment)
        _validate_component_name(name)
        if not type.strip():
            raise CatalogError("Resource type must be non-empty")
        if type in {"file-secret", "checkpoint-client"}:
            _file_secret_mount(environment, "validation", config or {}, {"target": "/run/secrets/file"})
        try:
            return self.state.add_environment_resource(environment, name, type, config=config)
        except KeyError as exc:
            raise CatalogError(f"Unknown environment: {environment}") from exc
        except sqlite3.IntegrityError as exc:
            raise CatalogError(f"Environment resource already exists: {environment}/{name}") from exc

    def bind_project_resource(
        self,
        environment: str,
        project: str,
        name: str,
        resource_name: str,
        component: str | None = None,
        config: dict | None = None,
        outputs: dict[str, str] | None = None,
        mounts: tuple[dict, ...] = (),
    ) -> ProjectResourceBindingRecord:
        _validate_project_scope(environment, project)
        _validate_component_name(name)
        _validate_component_name(resource_name)
        if component is not None:
            _validate_component_name(component)
        resolved_outputs = dict(outputs or {})
        try:
            resource = self.state.require_environment_resource(environment, resource_name)
        except KeyError as exc:
            raise CatalogError(f"Unknown environment resource: {environment}/{resource_name}") from exc
        if resource.type == "postgres":
            resolved_outputs.update(_postgres_binding_outputs(resource.config, config or {}, resolved_outputs))
        if resource.type in {"file-secret", "checkpoint-client"}:
            if not component or outputs or mounts:
                raise CatalogError("File secrets require one component and do not accept explicit outputs or mounts")
            settings = config or {}
            if resource.type == "checkpoint-client":
                if set(settings) != {"target", "issuer", "endpoint", "client_id", "redirect_uri"} or not all(
                    isinstance(value, str) and value.strip() for value in settings.values()
                ):
                    raise CatalogError("Checkpoint binding requires target, issuer, endpoint, client_id and redirect_uri")
                try:
                    validate_issuer(settings["issuer"])
                except ValueError as exc:
                    raise CatalogError(str(exc)) from None
            mount = _file_secret_mount(environment, project, resource.config, {"target": settings.get("target")})
            mounts = ({**mount, "type": resource.type if resource.type == "checkpoint-client" else "secret-file"},)
            if resource.type == "file-secret" and set(settings) != {"target"}:
                raise CatalogError("File secret binding accepts only target")
        elif any(mount.get("type") in {"secret-file", "checkpoint-client"} for mount in mounts):
            raise CatalogError("Secret-file mounts require a file-secret resource")
        for key, value in resolved_outputs.items():
            _validate_env_key(key)
            if "\n" in value:
                raise CatalogError("Resource binding outputs must be single-line")
        for mount in mounts:
            _validate_mount(mount)
        try:
            return self.state.add_project_resource_binding(
                environment,
                project,
                name,
                resource_name,
                component=component,
                config=config,
                outputs=resolved_outputs,
                mounts=mounts,
            )
        except KeyError as exc:
            raise CatalogError(f"Unknown project resource binding target: {environment}/{project}/{resource_name}") from exc
        except sqlite3.IntegrityError as exc:
            raise CatalogError(f"Resource binding already exists: {environment}/{project}/{name}") from exc

    def checkpoint_client_history(self, environment: str, project: str, name: str) -> list[dict]:
        return self.state.checkpoint_client_history(self._checkpoint_binding(environment, project, name).id)

    def _checkpoint_binding(self, environment: str, project: str, name: str) -> ProjectResourceBindingRecord:
        binding = self.state.get_project_resource_binding(environment, project, name)
        if binding is None or not binding.mounts or binding.mounts[0].get("type") != "checkpoint-client":
            raise CatalogError("Unknown Checkpoint client binding")
        return binding

    def change_checkpoint_client(
        self, environment: str, project: str, name: str, *,
        client_id: str | None = None, reference: str | None = None,
        rollback: int | None = None, expected_version: str | None = None, actor: str = "",
    ) -> dict:
        binding = self._checkpoint_binding(environment, project, name)
        before = {"client_id": binding.config["client_id"], "reference": Path(binding.mounts[0]["source"]).name}
        if rollback is not None:
            history = self.state.checkpoint_client_history(binding.id)
            event = history[0] if history else None
            if event is None or event["id"] != rollback or before != event["after"]:
                raise CatalogError("Rollback must refer to the latest change whose result is still selected")
            client_id, reference = event["before"]["client_id"], event["before"]["reference"]
        if not client_id or not client_id.strip() or not reference:
            raise CatalogError("Client ID and file reference are required")
        if reference == before["reference"]:
            raise CatalogError("Use a different versioned file; keep the old file for rollback")
        mount = _file_secret_mount(environment, project, {"reference": reference}, {"target": binding.mounts[0]["target"]})
        mount["type"] = "checkpoint-client"
        config = {**binding.config, "client_id": client_id}
        current = self.project_spec(environment, project)
        selected = next(item for item in current.checkpoint_bindings if item.component == binding.component)
        validate_checkpoint_file(
            replace(selected, client_id=client_id, source=Path(mount["source"])),
            project_file_secret_root(environment, project),
        )
        plan = {"binding": name, "component": binding.component, "issuer": config["issuer"],
                "redirect_uri": config["redirect_uri"], "before": before,
                "after": {"client_id": client_id, "reference": reference}, "version": binding.updated_at}
        if expected_version is not None:
            if expected_version != binding.updated_at:
                raise CatalogError("Binding changed after preview; generate a new plan")
            if not actor:
                raise CatalogError("An operator identity is required")
            self.state.replace_checkpoint_client(binding, config, mount, actor, "rollback" if rollback is not None else "rotate")
        return plan

    def plan_project_resource_binding(
        self,
        environment: str,
        project: str,
        name: str,
    ) -> ResourceProvisionPlan:
        _validate_project_scope(environment, project)
        _validate_component_name(name)
        try:
            binding = self.state.require_project_resource_binding(environment, project, name)
            resource = self.state.require_environment_resource(environment, binding.resource_name)
        except KeyError as exc:
            raise CatalogError(f"Unknown resource binding: {environment}/{project}/{name}") from exc
        if resource.type == "postgres":
            return self._plan_postgres_binding(environment, project, binding, resource)
        if resource.type in {"docker-volumes", "docker-volume", "volume"}:
            return self._plan_volume_binding(environment, project, binding, resource)
        if resource.type in {"file-secret", "checkpoint-client"}:
            mount = binding.mounts[0]
            return ResourceProvisionPlan(
                environment, project, binding.name, resource.name, resource.type,
                {**binding.config, "component": binding.component, "target": mount["target"], "reference": Path(mount["source"]).name,
                 "read_only": True}, {}, ("Use the operator-provisioned file; mount it read-only on the selected component",), (),
            )
        raise CatalogError(f"Managed provisioning is not supported for resource type: {resource.type}")

    def _plan_postgres_binding(
        self,
        environment: str,
        project: str,
        binding: ProjectResourceBindingRecord,
        resource,
    ) -> ResourceProvisionPlan:
        config = _managed_postgres_config(environment, project, binding)
        outputs = {
            **binding.outputs,
            **_postgres_binding_outputs(resource.config, config, binding.outputs),
        }
        commands = _postgres_provision_commands(resource.config, config)
        warnings = []
        if not _postgres_admin_mode(resource.config):
            warnings.append("Postgres resource must define admin_dsn or container before apply can run")
        if not config.get("password"):
            warnings.append("Password will be generated during apply and stored in binding config until secret storage exists")
        return ResourceProvisionPlan(
            environment=environment,
            project=project,
            binding=binding.name,
            resource=resource.name,
            resource_type=resource.type,
            config=config,
            outputs=outputs,
            steps=(
                f"ensure role {config['username']} exists",
                f"ensure database {config['database']} exists",
                f"grant database privileges on {config['database']} to {config['username']}",
                f"store generated outputs on binding {environment}/{project}/{binding.name}",
            ),
            commands=commands,
            warnings=tuple(warnings),
        )

    def _plan_volume_binding(
        self,
        environment: str,
        project: str,
        binding: ProjectResourceBindingRecord,
        resource,
    ) -> ResourceProvisionPlan:
        config = _managed_volume_config(environment, project, binding, resource.config)
        commands = _volume_provision_commands(resource.config, config)
        return ResourceProvisionPlan(
            environment=environment,
            project=project,
            binding=binding.name,
            resource=resource.name,
            resource_type=resource.type,
            config=config,
            outputs=binding.outputs,
            steps=(
                f"ensure Docker volume {config['source']} exists",
                f"mount {config['source']} to {config['target']} on binding {environment}/{project}/{binding.name}",
                "do not delete volume data automatically",
            ),
            commands=commands,
        )

    def _apply_postgres_binding(
        self,
        environment: str,
        project: str,
        binding: ProjectResourceBindingRecord,
        resource,
        dry_run: bool,
    ) -> tuple[ResourceProvisionPlan, str]:
        config = _managed_postgres_config(environment, project, binding, generate_password=not dry_run)
        outputs = {
            **binding.outputs,
            **_postgres_binding_outputs(resource.config, config, binding.outputs),
        }
        commands = _postgres_provision_commands(resource.config, config)
        plan = ResourceProvisionPlan(
            environment=environment,
            project=project,
            binding=binding.name,
            resource=resource.name,
            resource_type=resource.type,
            config=config,
            outputs=outputs,
            steps=(
                f"ensure role {config['username']} exists",
                f"ensure database {config['database']} exists",
                f"grant database privileges on {config['database']} to {config['username']}",
                f"store generated outputs on binding {environment}/{project}/{binding.name}",
            ),
            commands=commands,
        )
        log_lines = [f"Plan: {step}" for step in plan.steps]
        if dry_run:
            log_lines.extend(f"Dry run command: {' '.join(_redact_command(command))}" for command in commands)
            return plan, "\n".join(log_lines)
        if not _postgres_admin_mode(resource.config):
            raise CatalogError("Postgres resource must define admin_dsn or container before apply can run")
        for command in commands:
            result = self.runner.run(command, cwd=self.runtime_dir)
            if result.output.strip():
                log_lines.append(result.output.strip())
        self.state.update_project_resource_binding(
            environment,
            project,
            binding.name,
            config=config,
            outputs=outputs,
            mounts=binding.mounts,
            status="active",
        )
        log_lines.append(f"updated binding {environment}/{project}/{binding.name}")
        return plan, "\n".join(log_lines)

    def _apply_volume_binding(
        self,
        environment: str,
        project: str,
        binding: ProjectResourceBindingRecord,
        resource,
        dry_run: bool,
    ) -> tuple[ResourceProvisionPlan, str]:
        config = _managed_volume_config(environment, project, binding, resource.config)
        mount = _volume_mount(config)
        commands = _volume_provision_commands(resource.config, config)
        plan = ResourceProvisionPlan(
            environment=environment,
            project=project,
            binding=binding.name,
            resource=resource.name,
            resource_type=resource.type,
            config=config,
            outputs=binding.outputs,
            steps=(
                f"ensure Docker volume {config['source']} exists",
                f"mount {config['source']} to {config['target']} on binding {environment}/{project}/{binding.name}",
                "do not delete volume data automatically",
            ),
            commands=commands,
        )
        log_lines = [f"Plan: {step}" for step in plan.steps]
        if dry_run:
            log_lines.extend(f"Dry run command: {' '.join(command)}" for command in commands)
            return plan, "\n".join(log_lines)
        for command in commands:
            result = self.runner.run(command, cwd=self.runtime_dir)
            if result.output.strip():
                log_lines.append(result.output.strip())
        self.state.update_project_resource_binding(
            environment,
            project,
            binding.name,
            config=config,
            outputs=binding.outputs,
            mounts=(mount,),
            status="active",
        )
        log_lines.append(f"updated binding {environment}/{project}/{binding.name}")
        return plan, "\n".join(log_lines)

    def apply_project_resource_binding(
        self,
        environment: str,
        project: str,
        name: str,
        dry_run: bool = False,
    ) -> tuple[ResourceProvisionPlan, str]:
        try:
            binding = self.state.require_project_resource_binding(environment, project, name)
            resource = self.state.require_environment_resource(environment, binding.resource_name)
        except KeyError as exc:
            raise CatalogError(f"Unknown resource binding: {environment}/{project}/{name}") from exc
        if resource.type == "postgres":
            return self._apply_postgres_binding(environment, project, binding, resource, dry_run)
        if resource.type in {"docker-volumes", "docker-volume", "volume"}:
            return self._apply_volume_binding(environment, project, binding, resource, dry_run)
        if resource.type in {"file-secret", "checkpoint-client"}:
            plan = self.plan_project_resource_binding(environment, project, name)
            return plan, "File reference saved; deploy applies this mount"
        raise CatalogError(f"Managed provisioning is not supported for resource type: {resource.type}")

    def set_project_env(self, environment: str, project: str, key: str, value: str) -> EnvironmentProjectRecord:
        _validate_project_scope(environment, project)
        _validate_env_key(key)
        if "\n" in value:
            raise CatalogError("Environment values must be single-line")
        try:
            return self.state.set_project_env_var(environment, project, key, value)
        except KeyError as exc:
            raise CatalogError(f"Unknown project: {environment}/{project}") from exc

    def unset_project_env(self, environment: str, project: str, key: str) -> EnvironmentProjectRecord:
        _validate_project_scope(environment, project)
        _validate_env_key(key)
        try:
            return self.state.unset_project_env_var(environment, project, key)
        except KeyError as exc:
            raise CatalogError(f"Unknown project: {environment}/{project}") from exc

    def render_project_env_file(self, environment: str, project: str) -> Path:
        config = self.project_config(environment, project)
        env_file = self.project_dir(environment, project) / "env" / "project.env"
        env_file.parent.mkdir(parents=True, exist_ok=True)
        env_vars = _project_runtime_env(config)
        env_file.write_text(render_env(env_vars))
        return env_file

    def project_runtime_env(self, environment: str, project: str) -> dict[str, str]:
        return _project_runtime_env(self.project_config(environment, project))

    def deploy_project(
        self,
        environment: str,
        project_name: str,
        engine: DeploymentEngine,
        ref: str | None = None,
        version: str | None = None,
        dry_run: bool = False,
    ) -> DeployResult:
        runtime = self.prepare_project_runtime(environment, project_name, ref)
        if not dry_run:
            self.state.update_project_source_state(
                environment,
                project_name,
                version or runtime.ref,
                runtime.ref,
                runtime.commit_hash,
            )
        spec = self.project_spec(environment, project_name)
        result = engine.deploy_project(
            spec,
            version=version or runtime.ref,
            dry_run=dry_run,
            override_dir=runtime.override_dir,
            env_file=str(runtime.env_file),
        )
        merged_log = _merge_logs(runtime.prepare_log, result.log)
        result = DeployResult(
            result.deployment_id,
            result.project,
            result.environment,
            result.status,
            merged_log,
            result.override_path,
        )
        if result.status == "success" and not dry_run:
            self.state.update_project_version(
                environment,
                project_name,
                result.deployment_id,
                version or runtime.ref,
                runtime.ref,
                runtime.commit_hash,
            )
        return result

    def stop_project(
        self,
        environment: str,
        project_name: str,
        engine: DeploymentEngine,
        dry_run: bool = False,
    ) -> DeployResult:
        runtime = self.resolve_project_runtime(environment, project_name)
        self.render_project_env_file(environment, project_name)
        spec = self.project_spec(environment, project_name)
        return engine.stop_project(spec, dry_run=dry_run, override_dir=runtime.override_dir, env_file=str(runtime.env_file))

    def down_project(
        self,
        environment: str,
        project_name: str,
        engine: DeploymentEngine,
        dry_run: bool = False,
    ) -> DeployResult:
        runtime = self.resolve_project_runtime(environment, project_name)
        self.render_project_env_file(environment, project_name)
        spec = self.project_spec(environment, project_name)
        return engine.down_project(spec, dry_run=dry_run, override_dir=runtime.override_dir, env_file=str(runtime.env_file))

    def restart_project(
        self,
        environment: str,
        project_name: str,
        engine: DeploymentEngine,
        dry_run: bool = False,
    ) -> DeployResult:
        runtime = self.resolve_project_runtime(environment, project_name)
        self.render_project_env_file(environment, project_name)
        spec = self.project_spec(environment, project_name)
        return engine.restart_project(spec, dry_run=dry_run, override_dir=runtime.override_dir, env_file=str(runtime.env_file))

    def status_project(
        self,
        environment: str,
        project_name: str,
        engine: DeploymentEngine,
    ) -> CommandResult:
        runtime = self.resolve_project_runtime(environment, project_name)
        self.render_project_env_file(environment, project_name)
        spec = self.project_spec(environment, project_name)
        return engine.status_project(spec, override_dir=runtime.override_dir, env_file=str(runtime.env_file))

    def logs_project(
        self,
        environment: str,
        project_name: str,
        engine: DeploymentEngine,
        tail: int = 200,
    ) -> CommandResult:
        runtime = self.resolve_project_runtime(environment, project_name)
        self.render_project_env_file(environment, project_name)
        spec = self.project_spec(environment, project_name)
        return engine.logs_project(spec, override_dir=runtime.override_dir, env_file=str(runtime.env_file), tail=tail)

    def project_spec(self, environment: str, project_name: str):
        config = self.project_config(environment, project_name)
        profile = self.get_environment_profile(environment)
        return build_project_spec(
            config.project,
            profile,
            config.components,
            config.endpoints,
            config.dependencies,
            config.resource_bindings,
            env_file=str(self.project_dir(environment, project_name) / "env" / "project.env"),
        )

    def prepare_project_runtime(
        self,
        environment: str,
        project_name: str,
        ref: str | None = None,
    ) -> EnvironmentProjectRuntime:
        project = self.get_project(environment, project_name)
        source_dir = Path(project.source_path)
        commit_hash = None
        actual_ref = ref or project.default_ref
        prepare_log: list[str] = []
        if project.source_type == "git":
            prepare_log.append("git fetch --all --tags")
            self.runner.run(["git", "fetch", "--all", "--tags"], cwd=source_dir)
            if actual_ref:
                prepare_log.append(f"git checkout {actual_ref}")
                self._checkout_ref(source_dir, actual_ref)
            commit_hash = self.runner.run(["git", "rev-parse", "HEAD"], cwd=source_dir).output.strip()
            current_ref = self.runner.run(["git", "branch", "--show-current"], cwd=source_dir).output.strip()
            prepare_log.append(f"git branch --show-current -> {current_ref or '(detached)'}")
            prepare_log.append(f"git rev-parse HEAD -> {commit_hash}")
        elif _is_git_repo(source_dir):
            commit_hash = self.runner.run(["git", "rev-parse", "HEAD"], cwd=source_dir).output.strip()
            prepare_log.append(f"git rev-parse HEAD -> {commit_hash}")
        env_file = self.render_project_env_file(environment, project_name)
        project_dir = self.project_dir(environment, project_name)
        return EnvironmentProjectRuntime(
            project=project,
            source_dir=source_dir,
            override_dir=project_dir / "overrides",
            env_file=env_file,
            ref=actual_ref,
            commit_hash=commit_hash,
            prepare_log="\n".join(prepare_log),
        )

    def resolve_project_runtime(self, environment: str, project_name: str) -> EnvironmentProjectRuntime:
        project = self.get_project(environment, project_name)
        project_dir = self.project_dir(environment, project_name)
        return EnvironmentProjectRuntime(
            project=project,
            source_dir=Path(project.source_path),
            override_dir=project_dir / "overrides",
            env_file=project_dir / "env" / "project.env",
            ref=None,
            commit_hash=None,
            prepare_log="",
        )

    def add_git(self, name: str, git_url: str, default_branch: str | None = None) -> ServiceRecord:
        _validate_service_name(name)
        self._ensure_service_absent(name)
        service_dir = self.service_dir(name)
        repo_dir = service_dir / "repo"
        if repo_dir.exists():
            raise CatalogError(f"Repository already exists: {repo_dir}")
        service_dir.mkdir(parents=True, exist_ok=True)
        self.runner.run(["git", "clone", git_url, str(repo_dir)], cwd=service_dir)
        if default_branch:
            self.runner.run(["git", "checkout", default_branch], cwd=repo_dir)
        load_manifest(repo_dir)
        try:
            return self.state.add_service(name, "git", str(repo_dir), source_url=git_url, default_branch=default_branch)
        except sqlite3.IntegrityError as exc:
            raise CatalogError(f"Service already exists: {name}") from exc
        except ValueError as exc:
            raise CatalogError(f"Cannot add service {name}: {exc}") from exc

    def list_services(self) -> list[ServiceRecord]:
        return self.state.list_services()

    def list_environment_profiles(self) -> list[EnvironmentProfileRecord]:
        return self.state.list_environment_profiles()

    def get_environment_profile(self, name: str) -> EnvironmentProfileRecord:
        _validate_target_name(name)
        try:
            return self.state.require_environment_profile(name)
        except KeyError as exc:
            raise CatalogError(f"Unknown environment profile: {name}") from exc

    def add_environment_profile(
        self,
        name: str,
        url_prefix: str | None = None,
        deploy_mode: str = "manual",
        deploy_source: str | None = None,
        deploy_pattern: str | None = None,
        deploy_pattern_type: str | None = None,
    ) -> EnvironmentProfileRecord:
        _validate_target_name(name)
        if url_prefix is not None:
            _validate_url_prefix(url_prefix)
        _validate_deploy_policy(deploy_mode, deploy_source, deploy_pattern, deploy_pattern_type)
        try:
            return self.state.add_environment_profile(
                name,
                url_prefix=url_prefix,
                deploy_mode=deploy_mode,
                deploy_source=deploy_source,
                deploy_pattern=deploy_pattern,
                deploy_pattern_type=deploy_pattern_type,
            )
        except sqlite3.IntegrityError as exc:
            raise CatalogError(f"Environment profile already exists: {name}") from exc

    def update_environment_profile(
        self,
        name: str,
        url_prefix: str | None = None,
        deploy_mode: str | None = None,
        deploy_source: str | None = None,
        deploy_pattern: str | None = None,
        deploy_pattern_type: str | None = None,
    ) -> EnvironmentProfileRecord:
        _validate_target_name(name)
        if url_prefix is not None:
            _validate_url_prefix(url_prefix)
        try:
            current = self.state.require_environment_profile(name)
            next_policy = {
                "deploy_mode": current.deploy_mode if deploy_mode is None else deploy_mode,
                "deploy_source": current.deploy_source if deploy_source is None else deploy_source,
                "deploy_pattern": current.deploy_pattern if deploy_pattern is None else deploy_pattern,
                "deploy_pattern_type": current.deploy_pattern_type if deploy_pattern_type is None else deploy_pattern_type,
            }
            _validate_deploy_policy(**next_policy)
            return self.state.update_environment_profile(
                name,
                url_prefix=url_prefix,
                deploy_mode=deploy_mode,
                deploy_source=deploy_source,
                deploy_pattern=deploy_pattern,
                deploy_pattern_type=deploy_pattern_type,
            )
        except KeyError as exc:
            raise CatalogError(f"Unknown environment profile: {name}") from exc

    def remove_environment_profile(self, name: str) -> bool:
        _validate_target_name(name)
        try:
            return self.state.remove_environment_profile(name)
        except ValueError as exc:
            raise CatalogError(str(exc)) from exc

    def history(
        self,
        service_name: str,
        environment: str | None = None,
        limit: int = 20,
    ) -> ServiceHistory:
        service = self.get_service(service_name)
        env_records = (
            tuple(self.list_environments(service_name))
            if environment is None
            else (self.get_environment(service_name, environment),)
        )
        records = tuple(self.state.history(service.name, environment=environment, limit=limit))
        return ServiceHistory(service, env_records, records)

    def get_service(self, name: str) -> ServiceRecord:
        try:
            return self.state.require_service(name)
        except KeyError as exc:
            raise CatalogError(f"Unknown service: {name}") from exc

    def remove_service(self, name: str, delete_files: bool = False) -> bool:
        removed = self.state.remove_service(name)
        if delete_files:
            shutil.rmtree(self.service_dir(name), ignore_errors=True)
        return removed

    def refs(self, name: str) -> str:
        service = self.get_service(name)
        if service.source_type != "git":
            raise CatalogError(f"Service {name} is not git-backed")
        if service.source_url:
            result = self.runner.run(["git", "ls-remote", "--heads", "--tags", service.source_url], cwd=Path(service.source_path))
        else:
            result = self.runner.run(["git", "show-ref", "--heads", "--tags"], cwd=Path(service.source_path))
        return result.output

    def source_status(self, name: str) -> SourceStatus:
        service = self.get_service(name)
        source_path = Path(service.source_path)
        path_exists = source_path.exists()
        is_git_repo = _is_git_repo(source_path)
        current_ref = None
        current_commit = None
        error = None

        if service.source_type == "git" and not path_exists:
            return SourceStatus(False, False, False, None, None, f"Repository is missing: {source_path}")
        if service.source_type == "git" and not is_git_repo:
            return SourceStatus(False, path_exists, False, None, None, f"Repository is not a git checkout: {source_path}")
        if not path_exists:
            return SourceStatus(False, False, False, None, None, f"Source path is missing: {source_path}")

        if is_git_repo:
            try:
                current_ref = self.runner.run(["git", "branch", "--show-current"], cwd=source_path).output.strip() or None
                current_commit = self.runner.run(["git", "rev-parse", "HEAD"], cwd=source_path).output.strip() or None
            except CommandError as exc:
                error = exc.output.strip() or str(exc)

        return SourceStatus(error is None, path_exists, is_git_repo, current_ref, current_commit, error)

    def set_env(self, service_name: str, environment: str, key: str, value: str) -> EnvironmentRecord:
        _validate_target_name(environment)
        _validate_env_key(key)
        if "\n" in value:
            raise CatalogError("Environment values must be single-line")
        try:
            return self.state.set_env_var(service_name, environment, key, value)
        except KeyError as exc:
            raise CatalogError(f"Unknown service environment: {service_name}/{environment}") from exc

    def unset_env(self, service_name: str, environment: str, key: str) -> EnvironmentRecord:
        _validate_target_name(environment)
        _validate_env_key(key)
        try:
            return self.state.unset_env_var(service_name, environment, key)
        except KeyError as exc:
            raise CatalogError(f"Unknown service environment: {service_name}/{environment}") from exc

    def list_environments(self, service_name: str) -> list[EnvironmentRecord]:
        self.get_service(service_name)
        return self.state.list_environments(service_name)

    def add_environment(
        self,
        service_name: str,
        environment: str,
    ) -> EnvironmentRecord:
        _validate_target_name(environment)
        try:
            return self.state.add_environment(service_name, environment)
        except KeyError as exc:
            missing = str(exc).strip("'")
            if missing == service_name:
                raise CatalogError(f"Unknown service: {service_name}") from exc
            raise CatalogError(f"Unknown environment profile: {environment}") from exc
        except sqlite3.IntegrityError as exc:
            raise CatalogError(f"Runtime target already exists: {service_name}/{environment}") from exc

    def remove_environment(self, service_name: str, environment: str) -> bool:
        _validate_target_name(environment)
        self.get_service(service_name)
        return self.state.remove_environment(service_name, environment)

    def get_environment(self, service_name: str, environment: str) -> EnvironmentRecord:
        _validate_target_name(environment)
        try:
            return self.state.require_environment(service_name, environment)
        except KeyError as exc:
            raise CatalogError(f"Unknown service environment: {service_name}/{environment}") from exc

    def render_env_file(self, service_name: str, environment: str) -> Path:
        runtime = self.resolve_runtime(service_name, environment)
        runtime.env_file.parent.mkdir(parents=True, exist_ok=True)
        runtime.env_file.write_text(render_env(runtime.environment.env_vars))
        return runtime.env_file

    def deploy(
        self,
        service_name: str,
        engine: DeploymentEngine,
        environment: str = "prod",
        ref: str | None = None,
        version: str | None = None,
        dry_run: bool = False,
    ) -> DeployResult:
        runtime = self.prepare_runtime(service_name, environment, ref)
        self.state.update_environment_source_state(
            service_name,
            environment,
            version or runtime.ref,
            runtime.ref,
            runtime.commit_hash,
        )
        result = engine.deploy(
            runtime.project_dir,
            version=version or runtime.ref,
            dry_run=dry_run,
            environment=environment,
            override_dir=runtime.override_dir,
            env_file=str(runtime.env_file),
            url_prefix=runtime.environment.url_prefix,
            env_vars=runtime.environment.env_vars,
        )
        merged_log = _merge_logs(runtime.prepare_log, result.log)
        result = DeployResult(
            result.deployment_id,
            result.project,
            result.environment,
            result.status,
            merged_log,
            result.override_path,
        )
        if result.status == "success":
            self.state.update_environment_version(
                service_name,
                environment,
                result.deployment_id,
                version or runtime.ref,
                runtime.ref,
                runtime.commit_hash,
            )
        return result

    def stop(
        self,
        service_name: str,
        engine: DeploymentEngine,
        environment: str = "prod",
        dry_run: bool = False,
    ) -> DeployResult:
        runtime = self.resolve_runtime(service_name, environment)
        self.render_env_file(service_name, environment)
        return engine.stop(
            runtime.project_dir,
            dry_run=dry_run,
            environment=environment,
            override_dir=runtime.override_dir,
            env_file=str(runtime.env_file),
            url_prefix=runtime.environment.url_prefix,
            env_vars=runtime.environment.env_vars,
        )

    def down(
        self,
        service_name: str,
        engine: DeploymentEngine,
        environment: str = "prod",
        dry_run: bool = False,
    ) -> DeployResult:
        runtime = self.resolve_runtime(service_name, environment)
        self.render_env_file(service_name, environment)
        return engine.down(
            runtime.project_dir,
            dry_run=dry_run,
            environment=environment,
            override_dir=runtime.override_dir,
            env_file=str(runtime.env_file),
            url_prefix=runtime.environment.url_prefix,
            env_vars=runtime.environment.env_vars,
        )

    def restart(
        self,
        service_name: str,
        engine: DeploymentEngine,
        environment: str = "prod",
        dry_run: bool = False,
    ) -> DeployResult:
        runtime = self.resolve_runtime(service_name, environment)
        self.render_env_file(service_name, environment)
        return engine.restart(
            runtime.project_dir,
            dry_run=dry_run,
            environment=environment,
            override_dir=runtime.override_dir,
            env_file=str(runtime.env_file),
            url_prefix=runtime.environment.url_prefix,
            env_vars=runtime.environment.env_vars,
        )

    def status(self, service_name: str, engine: DeploymentEngine, environment: str = "prod") -> CommandResult:
        runtime = self.resolve_runtime(service_name, environment)
        self.render_env_file(service_name, environment)
        return engine.status(
            runtime.project_dir,
            environment=environment,
            override_dir=runtime.override_dir,
            env_file=str(runtime.env_file),
            url_prefix=runtime.environment.url_prefix,
            env_vars=runtime.environment.env_vars,
        )

    def logs(
        self,
        service_name: str,
        engine: DeploymentEngine,
        environment: str = "prod",
        tail: int = 200,
    ) -> CommandResult:
        runtime = self.resolve_runtime(service_name, environment)
        self.render_env_file(service_name, environment)
        return engine.logs(
            runtime.project_dir,
            environment=environment,
            override_dir=runtime.override_dir,
            env_file=str(runtime.env_file),
            tail=tail,
            url_prefix=runtime.environment.url_prefix,
            env_vars=runtime.environment.env_vars,
        )

    def prepare_runtime(self, service_name: str, environment: str, ref: str | None = None) -> ServiceRuntime:
        runtime = self.resolve_runtime(service_name, environment)
        commit_hash = None
        actual_ref = ref or runtime.service.default_branch
        prepare_log: list[str] = []
        if runtime.service.source_type == "git":
            repo_dir = runtime.project_dir
            prepare_log.append("git fetch --all --tags")
            self.runner.run(["git", "fetch", "--all", "--tags"], cwd=repo_dir)
            if actual_ref:
                prepare_log.append(f"git checkout {actual_ref}")
                self._checkout_ref(repo_dir, actual_ref)
            commit_hash = self.runner.run(["git", "rev-parse", "HEAD"], cwd=repo_dir).output.strip()
            current_ref = self.runner.run(["git", "branch", "--show-current"], cwd=repo_dir).output.strip()
            prepare_log.append(f"git branch --show-current -> {current_ref or '(detached)'}")
            prepare_log.append(f"git rev-parse HEAD -> {commit_hash}")
        elif _is_git_repo(runtime.project_dir):
            commit_hash = self.runner.run(["git", "rev-parse", "HEAD"], cwd=runtime.project_dir).output.strip()
            prepare_log.append(f"git rev-parse HEAD -> {commit_hash}")
        self.render_env_file(service_name, environment)
        return ServiceRuntime(
            runtime.service,
            runtime.environment,
            runtime.project_dir,
            runtime.override_dir,
            runtime.env_file,
            actual_ref,
            commit_hash,
            "\n".join(prepare_log),
        )

    def resolve_runtime(self, service_name: str, environment: str) -> ServiceRuntime:
        _validate_target_name(environment)
        service = self.get_service(service_name)
        env = self.get_environment(service_name, environment)
        service_dir = self.service_dir(service_name)
        return ServiceRuntime(
            service=service,
            environment=env,
            project_dir=Path(service.source_path),
            override_dir=service_dir / "overrides",
            env_file=service_dir / "env" / f"{environment}.env",
            ref=None,
            commit_hash=None,
            prepare_log="",
        )

    def service_dir(self, name: str) -> Path:
        return self.runtime_dir / "services" / name

    def project_dir(self, environment: str, name: str) -> Path:
        return self.runtime_dir / "environments" / environment / "projects" / name

    def _ensure_service_absent(self, name: str) -> None:
        if self.state.get_service(name) is not None:
            raise CatalogError(f"Service already exists: {name}")

    def _checkout_ref(self, repo_dir: Path, ref: str) -> None:
        remote_ref = f"origin/{ref}"
        if self._has_ref(repo_dir, f"refs/remotes/{remote_ref}"):
            self.runner.run(["git", "checkout", "-B", ref, "--track", remote_ref], cwd=repo_dir)
            return
        if self._has_ref(repo_dir, f"refs/heads/{ref}"):
            self.runner.run(["git", "checkout", ref], cwd=repo_dir)
            return
        self.runner.run(["git", "checkout", "--detach", ref], cwd=repo_dir)

    def _has_ref(self, repo_dir: Path, ref: str) -> bool:
        try:
            self.runner.run(["git", "show-ref", "--verify", ref], cwd=repo_dir)
            return True
        except CommandError:
            return False


def render_env(env_vars: dict[str, str]) -> str:
    return "".join(f"{key}={_env_value(value)}\n" for key, value in sorted(env_vars.items()))


def _project_runtime_env(config: EnvironmentProjectConfig) -> dict[str, str]:
    env_vars = dict(config.project.env_vars)
    for dependency in config.dependencies:
        env_vars.update(dependency.outputs)
    for binding in config.resource_bindings:
        env_vars.update(binding.outputs)
    return env_vars


def _postgres_binding_outputs(resource_config: dict, binding_config: dict, explicit_outputs: dict[str, str]) -> dict[str, str]:
    output_key = str(binding_config.get("output") or "DATABASE_URL")
    if output_key in explicit_outputs:
        return {}
    host = binding_config.get("host") or resource_config.get("host")
    database = binding_config.get("database")
    username = binding_config.get("username")
    password = binding_config.get("password")
    if not all((host, database, username, password)):
        return {}
    port = binding_config.get("port") or resource_config.get("port") or 5432
    scheme = binding_config.get("scheme") or resource_config.get("scheme") or "postgresql"
    params = binding_config.get("params") or resource_config.get("params") or ""
    suffix = f"?{params}" if params else ""
    return {output_key: f"{scheme}://{username}:{password}@{host}:{port}/{database}{suffix}"}


def _managed_postgres_config(
    environment: str,
    project: str,
    binding: ProjectResourceBindingRecord,
    generate_password: bool = False,
) -> dict:
    config = dict(binding.config)
    default_name = _postgres_safe_name(f"{environment}_{project}")
    config.setdefault("database", default_name)
    config.setdefault("username", default_name)
    if generate_password and not config.get("password"):
        config["password"] = secrets.token_urlsafe(24)
    return config


def _managed_volume_config(
    environment: str,
    project: str,
    binding: ProjectResourceBindingRecord,
    resource_config: dict,
) -> dict:
    config = dict(binding.config)
    default_source = _volume_safe_name(config.get("source") or config.get("volume") or f"{environment}_{project}_{binding.name}")
    target = str(config.get("target") or "").strip()
    if not target:
        if binding.mounts:
            target = str(binding.mounts[0].get("target") or "").strip()
        if not target:
            raise CatalogError("Volume binding config must define target, for example --config target=/app/data")
    config["source"] = default_source
    config["target"] = target
    config["type"] = "volume"
    if "read_only" in config:
        config["read_only"] = str(config["read_only"]).lower() in {"1", "true", "yes", "on"}
    if resource_config.get("driver") and not config.get("driver"):
        config["driver"] = resource_config["driver"]
    return config


def _volume_mount(config: dict) -> dict:
    mount = {
        "source": config["source"],
        "target": config["target"],
        "type": "volume",
        "external": True,
    }
    if config.get("read_only"):
        mount["read_only"] = True
    return mount


def _volume_provision_commands(resource_config: dict, config: dict) -> tuple[tuple[str, ...], ...]:
    command = ["docker", "volume", "create"]
    driver = config.get("driver") or resource_config.get("driver")
    if driver:
        command.extend(["--driver", str(driver)])
    labels = resource_config.get("labels")
    if isinstance(labels, dict):
        for key, value in sorted(labels.items()):
            command.extend(["--label", f"{key}={value}"])
    command.append(str(config["source"]))
    return (tuple(command),)


def _volume_safe_name(value: object) -> str:
    name = re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(value)).strip("_.-").lower()
    return name or "deployer_volume"


def _postgres_provision_commands(resource_config: dict, binding_config: dict) -> tuple[tuple[str, ...], ...]:
    database = str(binding_config["database"])
    username = str(binding_config["username"])
    password = str(binding_config.get("password") or "<generated-on-apply>")
    admin_database = str(resource_config.get("admin_database") or resource_config.get("database") or "postgres")
    commands = [
        _postgres_admin_command(resource_config, admin_database, _postgres_role_sql(username, password)),
        _postgres_create_database_command(resource_config, admin_database, database, username),
        _postgres_admin_command(resource_config, database, _postgres_grants_sql(database, username)),
    ]
    return tuple(command for command in commands if command)


def _redact_command(command: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(_redact_secret_text(part) for part in command)


def _redact_secret_text(value: str) -> str:
    return re.sub(r"(PASSWORD\s+')([^']*)(')", r"\1***\3", value)


def _postgres_admin_mode(resource_config: dict) -> str | None:
    if resource_config.get("admin_dsn"):
        return "dsn"
    if resource_config.get("container"):
        return "container"
    return None


def _postgres_admin_command(resource_config: dict, database: str, sql: str) -> tuple[str, ...]:
    if resource_config.get("admin_dsn"):
        return (
            "psql",
            "-v",
            "ON_ERROR_STOP=1",
            "-d",
            _postgres_connection_string(resource_config, database),
            "-c",
            sql,
        )
    container = str(resource_config.get("container") or "<postgres-container>")
    admin_user = str(resource_config.get("admin_user") or "postgres")
    return (
        "docker",
        "exec",
        container,
        "psql",
        "-U",
        admin_user,
        "-d",
        database,
        "-v",
        "ON_ERROR_STOP=1",
        "-c",
        sql,
    )


def _postgres_create_database_command(
    resource_config: dict,
    admin_database: str,
    database: str,
    username: str,
) -> tuple[str, ...]:
    check_sql = f"SELECT 1 FROM pg_database WHERE datname = {_sql_literal(database)}"
    if resource_config.get("admin_dsn"):
        dsn = _postgres_connection_string(resource_config, admin_database)
        command = (
            f"psql -d {shlex.quote(dsn)} -tAc {shlex.quote(check_sql)} | grep -q 1 "
            f"|| createdb -d {shlex.quote(dsn)} -O {shlex.quote(username)} {shlex.quote(database)}"
        )
        return ("sh", "-c", command)
    container = str(resource_config.get("container") or "<postgres-container>")
    admin_user = str(resource_config.get("admin_user") or "postgres")
    command = (
        f"psql -U {shlex.quote(admin_user)} -d {shlex.quote(admin_database)} -tAc {shlex.quote(check_sql)} "
        "| grep -q 1 "
        f"|| createdb -U {shlex.quote(admin_user)} -O {shlex.quote(username)} {shlex.quote(database)}"
    )
    return ("docker", "exec", container, "sh", "-c", command)


def _postgres_role_sql(username: str, password: str) -> str:
    return (
        "DO $$ BEGIN "
        f"IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = {_sql_literal(username)}) THEN "
        f"CREATE ROLE {_sql_ident(username)} LOGIN PASSWORD {_sql_literal(password)}; "
        "ELSE "
        f"ALTER ROLE {_sql_ident(username)} WITH LOGIN PASSWORD {_sql_literal(password)}; "
        "END IF; END $$;"
    )


def _postgres_connection_string(resource_config: dict, database: str) -> str:
    dsn = str(resource_config["admin_dsn"])
    if "{database}" in dsn:
        return dsn.format(database=database)
    return dsn


def _postgres_grants_sql(database: str, username: str) -> str:
    return (
        f"GRANT CONNECT ON DATABASE {_sql_ident(database)} TO {_sql_ident(username)}; "
        f"GRANT USAGE, CREATE ON SCHEMA public TO {_sql_ident(username)}; "
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO {_sql_ident(username)}; "
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO {_sql_ident(username)};"
    )


def _postgres_safe_name(value: str) -> str:
    name = re.sub(r"[^a-zA-Z0-9_]+", "_", value).strip("_").lower()
    return name or "app"


def _sql_ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _validate_mount(mount: dict) -> None:
    source = str(mount.get("source") or "").strip()
    target = str(mount.get("target") or "").strip()
    if not source or not target:
        raise CatalogError("Resource binding mounts must define source and target")
    if not target.startswith("/"):
        raise CatalogError("Resource binding mount target must be an absolute path")


def _file_secret_mount(environment: str, project: str, resource_config: dict, config: dict) -> dict:
    reference = resource_config.get("reference")
    target = config.get("target")
    if set(resource_config) != {"reference"} or not isinstance(reference, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", reference):
        raise CatalogError("File secret resource requires a single filename in reference")
    if set(config) != {"target"} or not isinstance(target, str) or not re.fullmatch(r"(?:/[a-zA-Z0-9][a-zA-Z0-9._-]*)+", target):
        raise CatalogError("File secret binding requires an absolute target file path")
    return {
        "type": "secret-file",
        "source": str(project_file_secret_root(environment, project) / reference),
        "target": target,
        "read_only": True,
    }


def _merge_logs(*parts: str) -> str:
    return "\n".join(part for part in parts if part)


def _env_value(value: str) -> str:
    if value == "" or any(char.isspace() for char in value) or "#" in value:
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def _validate_service_name(name: str) -> None:
    if not _SERVICE_NAME_RE.fullmatch(name):
        raise CatalogError("Service name must contain lowercase letters, digits, and dashes")


def _validate_target_name(environment: str) -> None:
    if not _TARGET_NAME_RE.fullmatch(environment):
        raise CatalogError("Runtime target name must contain lowercase letters, digits, and dashes")


def _validate_project_scope(environment: str, project: str) -> None:
    _validate_target_name(environment)
    _validate_service_name(project)


def _validate_component_name(name: str) -> None:
    if not _TARGET_NAME_RE.fullmatch(name):
        raise CatalogError("Component name must contain lowercase letters, digits, and dashes")


def _validate_shared_env_keys(keys: tuple[str, ...] | None) -> None:
    if keys is None:
        return
    for key in keys:
        _validate_env_key(key)
    if len(set(keys)) != len(keys):
        raise CatalogError("Shared environment keys must be unique")


def _validate_compose_files(compose_files: tuple[str, ...]) -> None:
    if not compose_files:
        return
    for file in compose_files:
        if not file or file.startswith("/") or ".." in Path(file).parts:
            raise CatalogError("Compose files must be relative paths inside the source checkout")


def _validate_component(
    mode: str,
    compose_service: str | None,
    build_context: str | None,
    dockerfile: str | None,
    image: str | None,
    port: int | None,
) -> None:
    if mode not in {"compose", "build", "image"}:
        raise CatalogError("Component mode must be compose, build, or image")
    if mode == "compose" and not compose_service:
        raise CatalogError("Compose component requires compose_service")
    if mode == "build" and not build_context:
        raise CatalogError("Build component requires build_context")
    if mode == "image" and not image:
        raise CatalogError("Image component requires image")
    if dockerfile is not None and not dockerfile.strip():
        raise CatalogError("Dockerfile must be non-empty")
    if port is not None and port <= 0:
        raise CatalogError("Component port must be positive")


def _validate_url_prefix(url_prefix: str) -> None:
    if not _URL_PREFIX_RE.fullmatch(url_prefix):
        raise CatalogError("URL prefix must be empty or contain lowercase letters, digits, and dashes")


def _validate_deploy_policy(
    deploy_mode: str,
    deploy_source: str | None,
    deploy_pattern: str | None,
    deploy_pattern_type: str | None,
) -> None:
    if deploy_mode not in DEPLOY_MODES:
        raise CatalogError("Deploy mode must be manual, webhook_auto, or webhook_gated")
    if deploy_mode == "manual":
        return
    if deploy_source not in DEPLOY_SOURCES:
        raise CatalogError("Deploy source must be branch or tag for webhook targets")
    if not deploy_pattern:
        raise CatalogError("Deploy pattern is required for webhook targets")
    if deploy_pattern_type not in DEPLOY_PATTERN_TYPES:
        raise CatalogError("Deploy pattern type must be exact or regex for webhook targets")
    if deploy_pattern_type == "regex":
        try:
            re.compile(deploy_pattern)
        except re.error as exc:
            raise CatalogError(f"Invalid deploy pattern regex: {exc}") from exc


def _validate_env_key(key: str) -> None:
    if not _ENV_KEY_RE.fullmatch(key):
        raise CatalogError("Invalid environment variable name")


def _is_git_repo(path: Path) -> bool:
    return (path / ".git").exists()
