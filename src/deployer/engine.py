from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from deployer import oidc_probe
from deployer.errors import CommandError
from deployer.health import check_health, check_project_health, project_health_targets
from deployer.manifest import Manifest, load_manifest
from deployer.override import write_override
from deployer.project_spec import (
    MountSpec,
    ProjectSpec,
    project_compose_command,
    project_file_secret_root,
    validate_project_routes,
    write_project_override,
)
from deployer.runner import CommandRunner
from deployer.state import StateStore


COMPOSE_BUILD_ENV = {
    "DOCKER_BUILDKIT": "1",
    "COMPOSE_DOCKER_CLI_BUILD": "1",
}

_locks_guard = threading.Lock()
_locks: dict[str, threading.Lock] = {}


@dataclass(frozen=True)
class DeployResult:
    deployment_id: int
    project: str
    environment: str
    status: str
    log: str
    override_path: Path


@dataclass(frozen=True)
class CommandResult:
    project: str
    environment: str
    status: str
    log: str
    override_path: Path


class DeploymentEngine:
    def __init__(
        self,
        state: StateStore,
        runner: CommandRunner | None = None,
        health_checker=check_health,
        project_health_checker=check_project_health,
    ):
        self.state = state
        self.runner = runner or CommandRunner()
        self.health_checker = health_checker
        self.project_health_checker = project_health_checker

    def deploy(
        self,
        project_dir: Path,
        version: str | None = None,
        dry_run: bool = False,
        manifest_path: Path | None = None,
        environment: str = "prod",
        override_dir: Path | None = None,
        env_file: str | None = None,
        url_prefix: str | None = None,
        env_vars: dict[str, str] | None = None,
    ) -> DeployResult:
        project_dir = project_dir.resolve()
        manifest = load_manifest(project_dir, manifest_path=manifest_path)
        deployment_id = self.state.create_deployment(
            manifest.project_name,
            environment,
            "deploy",
            version,
        )
        log_parts: list[str] = []
        override_path = (override_dir or project_dir / ".deployer") / f"{environment}.override.yml"

        lock = _project_lock(manifest.project_name)
        with lock:
            try:
                override_path = write_override(
                    project_dir,
                    manifest,
                    environment=environment,
                    output_dir=override_dir,
                    env_file=env_file,
                    url_prefix=url_prefix,
                    env_vars=env_vars,
                )
                log_parts.append(f"Generated override: {override_path}")
                command = compose_command(manifest, override_path, environment=environment, env_file=env_file)
                log_parts.append(f"Command: {' '.join(command)}")

                if dry_run:
                    log_parts.append("Dry run: docker compose was not executed")
                else:
                    result = self.runner.run(command, cwd=project_dir, env=COMPOSE_BUILD_ENV)
                    log_parts.append(result.output)
                    ok, message = self._check_health(manifest, environment, url_prefix)
                    log_parts.append(message)
                    if not ok:
                        raise RuntimeError(message)

                log = "\n".join(part for part in log_parts if part)
                self.state.finish_deployment(deployment_id, "success", log)
                return DeployResult(deployment_id, manifest.project_name, environment, "success", log, override_path)
            except (CommandError, RuntimeError) as exc:
                if isinstance(exc, CommandError):
                    log_parts.append(exc.output)
                else:
                    log_parts.append(str(exc))
                log = "\n".join(part for part in log_parts if part)
                self.state.finish_deployment(deployment_id, "failed", log)
                return DeployResult(deployment_id, manifest.project_name, environment, "failed", log, override_path)

    def deploy_project(
        self,
        spec: ProjectSpec,
        version: str | None = None,
        dry_run: bool = False,
        override_dir: Path | None = None,
        env_file: str | None = None,
    ) -> DeployResult:
        deployment_id = self.state.create_deployment(
            spec.name,
            spec.environment,
            "preview" if dry_run else "deploy",
            version,
        )
        log_parts: list[str] = []
        output_dir = override_dir or spec.source_dir / ".deployer"
        override_path = output_dir / f"{spec.environment}.override.yml"

        lock = _project_lock(spec.deployment_key)
        with lock:
            try:
                targets = project_health_targets(spec)
                override_path = write_project_override(spec, output_dir)
                log_parts.append(f"Generated override: {override_path}")
                command = project_compose_command(spec, override_path, env_file=env_file)
                log_parts.append(f"Command: {' '.join(command)}")
                if dry_run:
                    log_parts.append("Dry run: docker compose was not executed")
                else:
                    self._validate_project_config(spec, override_path, env_file or spec.env_file)
                    result = self.runner.run(command, cwd=spec.source_dir, env=COMPOSE_BUILD_ENV)
                    log_parts.append(result.output)
                    log_parts.append("Compose applied; checking HTTPS readiness")
                    ready, messages = self.project_health_checker(targets)
                    log_parts.extend(messages)
                    if not ready:
                        raise RuntimeError("Project started but HTTPS readiness failed")
                    for binding in spec.checkpoint_bindings:
                        log_parts.append(self._check_checkpoint_issuer(spec, override_path, binding.component, binding.issuer))
                log = "\n".join(part for part in log_parts if part)
                self.state.finish_deployment(deployment_id, "success", log)
                return DeployResult(deployment_id, spec.name, spec.environment, "success", log, override_path)
            except (CommandError, RuntimeError, ValueError) as exc:
                if isinstance(exc, CommandError):
                    log_parts.append(exc.output)
                else:
                    log_parts.append(str(exc))
                log = "\n".join(part for part in log_parts if part)
                self.state.finish_deployment(deployment_id, "failed", log)
                return DeployResult(deployment_id, spec.name, spec.environment, "failed", log, override_path)

    def _compose_services(self, spec: ProjectSpec, override_path: Path | None, env_file: str | None) -> dict:
        command = project_compose_command(spec, override_path, action="config", env_file=env_file)
        try:
            result = self.runner.run(command, cwd=spec.source_dir, env=COMPOSE_BUILD_ENV)
            return json.loads(result.output)["services"]
        except (CommandError, ValueError, KeyError):
            # Compose can include resolved values in config output and errors.
            raise RuntimeError("Unable to validate Compose configuration; check required variables and Compose files") from None

    def _validate_project_config(self, spec: ProjectSpec, override_path: Path, env_file: str | None) -> None:
        if spec.endpoints:
            source = self._compose_services(spec, None, env_file) if spec.compose_files else {}
            validate_project_routes(spec, source)
        scoped = [component for component in spec.components if component.shared_env_keys is not None]
        files = [(component.service, mount) for component in spec.components for mount in component.mounts
                 if mount.type in {"secret-file", "checkpoint-client"}]
        if not scoped and not files and not spec.endpoints:
            return
        services = self._compose_services(spec, override_path, env_file)
        self._validate_file_bindings(spec, services, files)
        for binding in spec.checkpoint_bindings:
            try:
                with binding.source.open("rb") as file:
                    raw = file.read(65537)
                config = json.loads(raw) if len(raw) <= 65536 else None
            except (OSError, ValueError):
                config = None
            if not isinstance(config, dict) or not (
                config.get("client") == binding.client_id
                and config.get("issuer") == binding.issuer
                and config.get("origin") == binding.redirect_uri.removesuffix("/callback/")
                and all(isinstance(config.get(key), str) and config[key].strip()
                        for key in ("secret", "audience", "editors", "service"))
            ):
                raise RuntimeError(f"Checkpoint client file for {binding.component} does not match the binding")
            service = next(item.service for item in spec.components if item.name == binding.component)
            if (services[service].get("environment") or {}).get("PROBE_CONFIG") != binding.target:
                raise RuntimeError(f"Checkpoint file for {binding.component} is not selected in merged Compose")
        for component in scoped:
            if component.service not in services:
                raise RuntimeError(f"Component {component.name} is missing from merged Compose")
            environment = services[component.service].get("environment") or {}
            selected = set(component.shared_env_keys or ())
            missing = {key for key in selected if environment.get(key) is None}
            if missing:
                raise RuntimeError(f"Component {component.name} is missing selected keys: {', '.join(sorted(missing))}")
            allowed = selected | set(component.env_vars)
            unexpected = (set(environment) & spec.managed_env_keys) - allowed
            if unexpected:
                raise RuntimeError(
                    f"Component {component.name} receives unassigned managed keys: {', '.join(sorted(unexpected))}"
                )

    def _validate_file_bindings(self, spec: ProjectSpec, services: dict, files: list[tuple[str, MountSpec]]) -> None:
        root = project_file_secret_root(spec.environment, spec.name)
        protected = root.parents[1]
        allowed: dict[tuple[str, str], Path] = {}
        for service, mount in files:
            source = Path(mount.source)
            if source.parent != root or source.resolve() != source or not source.is_file():
                raise RuntimeError(f"Component {service}: file secret is missing or unsafe at target {mount.target}")
            if (service, mount.target) in allowed:
                raise RuntimeError(f"Component {service}: multiple file secrets target {mount.target}")
            if source in allowed.values():
                raise RuntimeError("A file secret must be assigned to exactly one mount")
            allowed[service, mount.target] = source

        seen = set()
        for service, config in services.items():
            for mount in config.get("volumes") or ():
                if mount.get("type") != "bind":
                    continue
                source = Path(mount["source"]).resolve()
                target = mount["target"]
                assigned = allowed.get((service, target))
                if source == assigned and mount.get("read_only") is True:
                    seen.add((service, target))
                elif source == protected or source.is_relative_to(protected) or source in protected.parents:
                    raise RuntimeError(f"Compose service {service} has an unassigned file secret mount at {target}")
        if seen != set(allowed):
            raise RuntimeError("A file secret binding is missing or writable in merged Compose")

    def stop_project(
        self,
        spec: ProjectSpec,
        dry_run: bool = False,
        override_dir: Path | None = None,
        env_file: str | None = None,
    ) -> DeployResult:
        return self._project_deployment_action(
            "stop",
            spec,
            dry_run=dry_run,
            override_dir=override_dir,
            env_file=env_file,
        )

    def check_project(self, spec: ProjectSpec) -> tuple[bool, list[str]]:
        with _project_lock(spec.deployment_key):
            targets = project_health_targets(spec)
            if not targets:
                return False, ["No endpoint healthchecks configured"]
            return self.project_health_checker(targets)

    def check_checkpoint_issuer(self, spec: ProjectSpec, override_path: Path, component: str, issuer: str) -> str:
        with _project_lock(spec.deployment_key):
            return self._check_checkpoint_issuer(spec, override_path, component, issuer)

    def _check_checkpoint_issuer(self, spec: ProjectSpec, override_path: Path, component: str, issuer: str) -> str:
        oidc_probe.validate_issuer(issuer)
        service = next((item.service for item in spec.components if item.name == component), None)
        if service is None:
            raise ValueError(f"Unknown component: {component}")
        script = Path(oidc_probe.__file__).read_text(encoding="utf-8")
        command = project_compose_command(spec, override_path, action="exec")
        command.extend([service, "python", "-c", script, issuer])
        try:
            result = self.runner.run(command, cwd=spec.source_dir)
        except CommandError as exc:
            status = exc.output.strip()
            if not re.fullmatch(r"(?:discovery|jwks): (?:issuer-mismatch|untrusted-endpoint|no-usable-key|http-[1-5]\d\d|connection|tls|dns|timeout|invalid-response)", status):
                status = "unable to run the OIDC probe in the component"
            raise ValueError(f"{component}: {status}") from None
        if result.output.strip() != "OIDC discovery and JWKS verified":
            raise ValueError(f"{component}: unexpected OIDC probe response")
        return f"{component}: OIDC discovery and JWKS verified"

    def down_project(
        self,
        spec: ProjectSpec,
        dry_run: bool = False,
        override_dir: Path | None = None,
        env_file: str | None = None,
    ) -> DeployResult:
        return self._project_deployment_action(
            "down",
            spec,
            dry_run=dry_run,
            override_dir=override_dir,
            env_file=env_file,
        )

    def restart_project(
        self,
        spec: ProjectSpec,
        dry_run: bool = False,
        override_dir: Path | None = None,
        env_file: str | None = None,
    ) -> DeployResult:
        return self._project_deployment_action(
            "restart",
            spec,
            dry_run=dry_run,
            override_dir=override_dir,
            env_file=env_file,
        )

    def status_project(
        self,
        spec: ProjectSpec,
        override_dir: Path | None = None,
        env_file: str | None = None,
    ) -> CommandResult:
        output_dir = override_dir or spec.source_dir / ".deployer"
        override_path = write_project_override(spec, output_dir)
        command = project_compose_command(spec, override_path, action="ps", env_file=env_file)
        try:
            result = self.runner.run(command, cwd=spec.source_dir, env=COMPOSE_BUILD_ENV)
            return CommandResult(spec.name, spec.environment, "success", result.output, override_path)
        except CommandError as exc:
            return CommandResult(spec.name, spec.environment, "failed", exc.output, override_path)

    def logs_project(
        self,
        spec: ProjectSpec,
        override_dir: Path | None = None,
        env_file: str | None = None,
        tail: int = 200,
    ) -> CommandResult:
        output_dir = override_dir or spec.source_dir / ".deployer"
        override_path = write_project_override(spec, output_dir)
        command = project_compose_command(spec, override_path, action="logs", tail=tail, env_file=env_file)
        try:
            result = self.runner.run(command, cwd=spec.source_dir, env=COMPOSE_BUILD_ENV)
            return CommandResult(spec.name, spec.environment, "success", result.output, override_path)
        except CommandError as exc:
            return CommandResult(spec.name, spec.environment, "failed", exc.output, override_path)

    def stop(
        self,
        project_dir: Path,
        dry_run: bool = False,
        manifest_path: Path | None = None,
        environment: str = "prod",
        override_dir: Path | None = None,
        env_file: str | None = None,
        url_prefix: str | None = None,
        env_vars: dict[str, str] | None = None,
    ) -> DeployResult:
        project_dir = project_dir.resolve()
        manifest = load_manifest(project_dir, manifest_path=manifest_path)
        deployment_id = self.state.create_deployment(
            manifest.project_name,
            environment,
            "stop",
            None,
        )
        log_parts: list[str] = []
        override_path = (override_dir or project_dir / ".deployer") / f"{environment}.override.yml"

        lock = _project_lock(manifest.project_name)
        with lock:
            try:
                override_path = write_override(
                    project_dir,
                    manifest,
                    environment=environment,
                    output_dir=override_dir,
                    env_file=env_file,
                    url_prefix=url_prefix,
                    env_vars=env_vars,
                )
                log_parts.append(f"Generated override: {override_path}")
                command = compose_command(
                    manifest,
                    override_path,
                    environment=environment,
                    action="stop",
                    env_file=env_file,
                )
                log_parts.append(f"Command: {' '.join(command)}")
                if dry_run:
                    log_parts.append("Dry run: docker compose was not executed")
                else:
                    result = self.runner.run(command, cwd=project_dir, env=COMPOSE_BUILD_ENV)
                    log_parts.append(result.output)
                log = "\n".join(part for part in log_parts if part)
                self.state.finish_deployment(deployment_id, "success", log)
                return DeployResult(deployment_id, manifest.project_name, environment, "success", log, override_path)
            except CommandError as exc:
                log_parts.append(exc.output)
                log = "\n".join(part for part in log_parts if part)
                self.state.finish_deployment(deployment_id, "failed", log)
                return DeployResult(deployment_id, manifest.project_name, environment, "failed", log, override_path)

    def down(
        self,
        project_dir: Path,
        dry_run: bool = False,
        manifest_path: Path | None = None,
        environment: str = "prod",
        override_dir: Path | None = None,
        env_file: str | None = None,
        url_prefix: str | None = None,
        env_vars: dict[str, str] | None = None,
    ) -> DeployResult:
        return self._deployment_action(
            "down",
            project_dir,
            dry_run=dry_run,
            manifest_path=manifest_path,
            environment=environment,
            override_dir=override_dir,
            env_file=env_file,
            url_prefix=url_prefix,
            env_vars=env_vars,
        )

    def restart(
        self,
        project_dir: Path,
        dry_run: bool = False,
        manifest_path: Path | None = None,
        environment: str = "prod",
        override_dir: Path | None = None,
        env_file: str | None = None,
        url_prefix: str | None = None,
        env_vars: dict[str, str] | None = None,
    ) -> DeployResult:
        return self._deployment_action(
            "restart",
            project_dir,
            dry_run=dry_run,
            manifest_path=manifest_path,
            environment=environment,
            override_dir=override_dir,
            env_file=env_file,
            url_prefix=url_prefix,
            env_vars=env_vars,
        )

    def status(
        self,
        project_dir: Path,
        manifest_path: Path | None = None,
        environment: str = "prod",
        override_dir: Path | None = None,
        env_file: str | None = None,
        url_prefix: str | None = None,
        env_vars: dict[str, str] | None = None,
    ) -> CommandResult:
        project_dir = project_dir.resolve()
        manifest = load_manifest(project_dir, manifest_path=manifest_path)
        override_path = write_override(
            project_dir,
            manifest,
            environment=environment,
            output_dir=override_dir,
            env_file=env_file,
            url_prefix=url_prefix,
            env_vars=env_vars,
        )
        command = compose_command(manifest, override_path, environment=environment, action="ps", env_file=env_file)
        try:
            result = self.runner.run(command, cwd=project_dir, env=COMPOSE_BUILD_ENV)
            return CommandResult(manifest.project_name, environment, "success", result.output, override_path)
        except CommandError as exc:
            return CommandResult(manifest.project_name, environment, "failed", exc.output, override_path)

    def logs(
        self,
        project_dir: Path,
        manifest_path: Path | None = None,
        environment: str = "prod",
        override_dir: Path | None = None,
        env_file: str | None = None,
        tail: int = 200,
        url_prefix: str | None = None,
        env_vars: dict[str, str] | None = None,
    ) -> CommandResult:
        project_dir = project_dir.resolve()
        manifest = load_manifest(project_dir, manifest_path=manifest_path)
        override_path = write_override(
            project_dir,
            manifest,
            environment=environment,
            output_dir=override_dir,
            env_file=env_file,
            url_prefix=url_prefix,
            env_vars=env_vars,
        )
        command = compose_command(
            manifest,
            override_path,
            environment=environment,
            action="logs",
            tail=tail,
            env_file=env_file,
        )
        try:
            result = self.runner.run(command, cwd=project_dir, env=COMPOSE_BUILD_ENV)
            return CommandResult(manifest.project_name, environment, "success", result.output, override_path)
        except CommandError as exc:
            return CommandResult(manifest.project_name, environment, "failed", exc.output, override_path)

    def _deployment_action(
        self,
        action: str,
        project_dir: Path,
        dry_run: bool = False,
        manifest_path: Path | None = None,
        environment: str = "prod",
        override_dir: Path | None = None,
        env_file: str | None = None,
        url_prefix: str | None = None,
        env_vars: dict[str, str] | None = None,
    ) -> DeployResult:
        project_dir = project_dir.resolve()
        manifest = load_manifest(project_dir, manifest_path=manifest_path)
        deployment_id = self.state.create_deployment(
            manifest.project_name,
            environment,
            action,
            None,
        )
        log_parts: list[str] = []
        override_path = (override_dir or project_dir / ".deployer") / f"{environment}.override.yml"

        lock = _project_lock(manifest.project_name)
        with lock:
            try:
                override_path = write_override(
                    project_dir,
                    manifest,
                    environment=environment,
                    output_dir=override_dir,
                    env_file=env_file,
                    url_prefix=url_prefix,
                    env_vars=env_vars,
                )
                log_parts.append(f"Generated override: {override_path}")
                command = compose_command(
                    manifest,
                    override_path,
                    environment=environment,
                    action=action,
                    env_file=env_file,
                )
                log_parts.append(f"Command: {' '.join(command)}")
                if dry_run:
                    log_parts.append("Dry run: docker compose was not executed")
                else:
                    result = self.runner.run(command, cwd=project_dir, env=COMPOSE_BUILD_ENV)
                    log_parts.append(result.output)
                log = "\n".join(part for part in log_parts if part)
                self.state.finish_deployment(deployment_id, "success", log)
                return DeployResult(deployment_id, manifest.project_name, environment, "success", log, override_path)
            except CommandError as exc:
                log_parts.append(exc.output)
                log = "\n".join(part for part in log_parts if part)
                self.state.finish_deployment(deployment_id, "failed", log)
                return DeployResult(deployment_id, manifest.project_name, environment, "failed", log, override_path)

    def _project_deployment_action(
        self,
        action: str,
        spec: ProjectSpec,
        dry_run: bool = False,
        override_dir: Path | None = None,
        env_file: str | None = None,
    ) -> DeployResult:
        deployment_id = self.state.create_deployment(spec.name, spec.environment, action, None)
        log_parts: list[str] = []
        output_dir = override_dir or spec.source_dir / ".deployer"
        override_path = output_dir / f"{spec.environment}.override.yml"

        lock = _project_lock(spec.deployment_key)
        with lock:
            try:
                override_path = write_project_override(spec, output_dir)
                log_parts.append(f"Generated override: {override_path}")
                command = project_compose_command(spec, override_path, action=action, env_file=env_file)
                log_parts.append(f"Command: {' '.join(command)}")
                if dry_run:
                    log_parts.append("Dry run: docker compose was not executed")
                else:
                    result = self.runner.run(command, cwd=spec.source_dir, env=COMPOSE_BUILD_ENV)
                    log_parts.append(result.output)
                log = "\n".join(part for part in log_parts if part)
                self.state.finish_deployment(deployment_id, "success", log)
                return DeployResult(deployment_id, spec.name, spec.environment, "success", log, override_path)
            except (CommandError, ValueError) as exc:
                if isinstance(exc, CommandError):
                    log_parts.append(exc.output)
                else:
                    log_parts.append(str(exc))
                log = "\n".join(part for part in log_parts if part)
                self.state.finish_deployment(deployment_id, "failed", log)
                return DeployResult(deployment_id, spec.name, spec.environment, "failed", log, override_path)

    def _check_health(
        self,
        manifest: Manifest,
        environment: str,
        url_prefix: str | None,
    ) -> tuple[bool, str]:
        try:
            return self.health_checker(manifest, environment=environment, url_prefix=url_prefix)
        except TypeError:
            return self.health_checker(manifest, environment=environment)


def compose_command(
    manifest: Manifest,
    override_path: Path,
    environment: str = "prod",
    action: str = "up",
    tail: int = 200,
    env_file: str | None = None,
) -> list[str]:
    command = ["docker", "compose", "-p", manifest.project_name_for(environment)]
    if env_file:
        command.extend(["--env-file", env_file])
    for file in manifest.compose.files:
        command.extend(["-f", file])
    command.extend(["-f", str(override_path)])
    if action == "up":
        command.extend(["up", "-d", "--build", "--force-recreate"])
    elif action == "stop":
        command.append("stop")
    elif action == "down":
        command.append("down")
    elif action == "restart":
        command.append("restart")
    elif action == "ps":
        command.extend(["ps", "--format", "json"])
    elif action == "logs":
        command.extend(["logs", "--tail", str(tail)])
    else:
        raise ValueError(f"Unknown compose action: {action}")
    return command


def _project_lock(project: str) -> threading.Lock:
    with _locks_guard:
        if project not in _locks:
            _locks[project] = threading.Lock()
        return _locks[project]
