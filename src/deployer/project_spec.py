from __future__ import annotations

import json

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from deployer.platform import DEFAULT_PLATFORM, Platform
from deployer.oidc_probe import validate_issuer
from deployer.state import (
    EnvironmentProfileRecord,
    EnvironmentProjectRecord,
    ProjectComponentRecord,
    ProjectDependencyRecord,
    ProjectEndpointRecord,
    ProjectResourceBindingRecord,
)


@dataclass(frozen=True)
class ProjectSpec:
    environment: str
    name: str
    source_dir: Path
    compose_files: tuple[str, ...]
    components: tuple["ComponentSpec", ...]
    endpoints: tuple["EndpointSpec", ...]
    env_file: str | None
    url_prefix: str
    managed_env_keys: frozenset[str] = frozenset()
    checkpoint_bindings: tuple["CheckpointBinding", ...] = ()

    @property
    def deployment_key(self) -> str:
        return f"{self.environment}/{self.name}"

    @property
    def compose_project(self) -> str:
        return _sanitize(f"{self.environment}-{self.name}")


@dataclass(frozen=True)
class ComponentSpec:
    name: str
    service: str
    mode: str
    build_context: str | None
    dockerfile: str | None
    image: str | None
    command: str | None
    port: int | None
    env_vars: dict[str, str]
    mounts: tuple["MountSpec", ...] = ()
    shared_env_keys: tuple[str, ...] | None = None


@dataclass(frozen=True)
class EndpointSpec:
    name: str
    component: str
    port: int
    host: str | None
    subdomain: str | None
    path_prefix: str | None
    auth: str
    middlewares: tuple[str, ...]
    healthcheck_path: str | None


@dataclass(frozen=True)
class MountSpec:
    source: str
    target: str
    type: str = "volume"
    read_only: bool = False
    external: bool = False


@dataclass(frozen=True)
class CheckpointBinding:
    component: str
    endpoint: str
    issuer: str
    client_id: str
    redirect_uri: str
    target: str
    source: Path


def project_file_secret_root(environment: str, project: str) -> Path:
    return Path("/etc/deployer/file-secrets") / environment / project


def validate_checkpoint_file(binding: CheckpointBinding, root: Path) -> None:
    config = None
    try:
        source = binding.source
        if source.parent == root and source.resolve() == source and source.is_file():
            with source.open("rb") as file:
                raw = file.read(65537)
            if len(raw) <= 65536:
                config = json.loads(raw)
    except (OSError, ValueError, RuntimeError):
        pass
    if not isinstance(config, dict) or not (
        config.get("client") == binding.client_id
        and config.get("issuer") == binding.issuer
        and config.get("origin") == binding.redirect_uri.removesuffix("/callback/")
        and all(isinstance(config.get(key), str) and config[key].strip()
                for key in ("secret", "audience", "editors", "service"))
    ):
        raise ValueError(f"Checkpoint client file for {binding.component} does not match the binding")


def build_project_spec(
    project: EnvironmentProjectRecord,
    profile: EnvironmentProfileRecord,
    components: tuple[ProjectComponentRecord, ...],
    endpoints: tuple[ProjectEndpointRecord, ...],
    dependencies: tuple[ProjectDependencyRecord, ...],
    resource_bindings: tuple[ProjectResourceBindingRecord, ...] = (),
    env_file: str | None = None,
) -> ProjectSpec:
    mounts_by_component = _mounts_by_component(resource_bindings)
    shared_sources: dict[str, list[tuple[str, str | None]]] = {}
    for key in project.env_vars:
        shared_sources.setdefault(key, []).append(("project", None))
    for dependency in dependencies:
        for key in dependency.outputs:
            shared_sources.setdefault(key, []).append((f"dependency {dependency.name}", None))
    for binding in resource_bindings:
        for key in binding.outputs:
            shared_sources.setdefault(key, []).append((f"resource binding {binding.name}", binding.component))
    seen = set()
    scoped = any(component.shared_env_keys is not None for component in components)
    for component in components:
        service = component.compose_service or component.name
        if service in seen and scoped:
            raise ValueError(f"Multiple components target Compose service {service}")
        seen.add(service)
        for key in component.shared_env_keys or ():
            sources = shared_sources.get(key, [])
            if not sources:
                raise ValueError(f"Component {component.name}: unknown shared key {key}")
            if len(sources) != 1 or key in component.env_vars:
                raise ValueError(f"Component {component.name}: ambiguous source for shared key {key}")
            source, recipient = sources[0]
            if recipient is not None and recipient != component.name:
                raise ValueError(f"Component {component.name}: key {key} belongs to {source} for {recipient}")
    component_specs = tuple(_component_spec(component, mounts_by_component.get(component.name, ())) for component in components)
    endpoint_specs = tuple(_endpoint_spec(endpoint) for endpoint in endpoints)
    spec = ProjectSpec(
        environment=project.environment,
        name=project.name,
        source_dir=Path(project.source_path),
        compose_files=tuple(project.compose_files),
        components=component_specs,
        endpoints=endpoint_specs,
        env_file=env_file,
        url_prefix=profile.url_prefix,
        managed_env_keys=frozenset(shared_sources),
        checkpoint_bindings=tuple(
            CheckpointBinding(binding.component, binding.config["endpoint"], binding.config["issuer"],
                              binding.config["client_id"], binding.config["redirect_uri"],
                              binding.mounts[0]["target"], Path(binding.mounts[0]["source"]))
            for binding in resource_bindings if binding.mounts and binding.mounts[0].get("type") == "checkpoint-client"
        ),
    )
    for binding in spec.checkpoint_bindings:
        endpoint = next((item for item in spec.endpoints if item.name == binding.endpoint), None)
        if endpoint is None or endpoint.component != binding.component or endpoint.auth != "none":
            raise ValueError(f"Checkpoint binding for {binding.component} requires its own non-SSO endpoint")
        if endpoint.path_prefix not in (None, "/"):
            raise ValueError(f"Checkpoint binding for {binding.component} requires a host-wide endpoint")
        expected = f"https://{project_route_host(spec, endpoint)}/callback/"
        if binding.redirect_uri != expected:
            raise ValueError(f"Checkpoint callback for {binding.component} does not match endpoint {binding.endpoint}")
        validate_issuer(expected.removesuffix("/callback/"))
    if len({binding.component for binding in spec.checkpoint_bindings}) != len(spec.checkpoint_bindings):
        raise ValueError("A component can have only one Checkpoint client binding")
    return spec


def build_project_override(spec: ProjectSpec, platform: Platform = DEFAULT_PLATFORM) -> dict:
    services: dict[str, dict] = {}
    volumes: dict[str, dict] = {}
    components_by_name = {component.name: component for component in spec.components}
    endpoints_by_component: dict[str, list[EndpointSpec]] = {}
    for endpoint in spec.endpoints:
        endpoints_by_component.setdefault(endpoint.component, []).append(endpoint)

    for component in spec.components:
        service_config = _base_service_config(component, spec, platform)
        labels = ["traefik.enable=true"]
        for endpoint in endpoints_by_component.get(component.name, []):
            labels.extend(_endpoint_labels(spec, endpoint, platform))
        if labels:
            service_config["labels"] = labels
        services[component.service] = service_config
        for mount in component.mounts:
            if mount.type == "volume":
                volumes[mount.source] = {"external": True} if mount.external else {}

    for endpoint in spec.endpoints:
        if endpoint.component not in components_by_name:
            raise ValueError(f"Endpoint references unknown component: {endpoint.component}")

    override = {
        "services": services,
        "networks": {
            platform.network: {
                "external": True,
            },
        },
    }
    if volumes:
        override["volumes"] = volumes
    return override


def render_project_override(spec: ProjectSpec, platform: Platform = DEFAULT_PLATFORM) -> str:
    return yaml.safe_dump(build_project_override(spec, platform), sort_keys=False)


def write_project_override(
    spec: ProjectSpec,
    output_dir: Path,
    platform: Platform = DEFAULT_PLATFORM,
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"{spec.environment}.override.yml"
    path.write_text(render_project_override(spec, platform))
    return path


def project_compose_command(
    spec: ProjectSpec,
    override_path: Path | None,
    action: str = "up",
    tail: int = 200,
    env_file: str | None = None,
) -> list[str]:
    command = ["docker", "compose", "-p", spec.compose_project]
    effective_env_file = env_file or spec.env_file
    if effective_env_file:
        command.extend(["--env-file", effective_env_file])
    for file in spec.compose_files:
        command.extend(["-f", file])
    if override_path is not None:
        command.extend(["-f", str(override_path)])
    if action == "config":
        command.extend(["config", "--format", "json"])
        if override_path is None:
            command.append("--no-consistency")
    elif action == "exec":
        command.extend(["exec", "-T"])
    elif action == "up":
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


def project_route_host(
    spec: ProjectSpec,
    endpoint: EndpointSpec,
    platform: Platform = DEFAULT_PLATFORM,
) -> str:
    if endpoint.host:
        return endpoint.host
    if not endpoint.subdomain:
        raise ValueError(f"Endpoint {endpoint.name} must define host or subdomain")
    prefix = endpoint.subdomain
    if spec.url_prefix:
        prefix = f"{prefix}.{spec.url_prefix}"
    return f"{prefix}.{platform.domain}"


def _component_spec(component: ProjectComponentRecord, mounts: tuple[MountSpec, ...] = ()) -> ComponentSpec:
    return ComponentSpec(
        name=component.name,
        service=component.compose_service or component.name,
        mode=component.mode,
        build_context=component.build_context,
        dockerfile=component.dockerfile,
        image=component.image,
        command=component.command,
        port=component.port,
        env_vars=dict(component.env_vars),
        mounts=mounts,
        shared_env_keys=component.shared_env_keys,
    )


def _endpoint_spec(endpoint: ProjectEndpointRecord) -> EndpointSpec:
    return EndpointSpec(
        name=endpoint.name,
        component=endpoint.component,
        port=endpoint.port,
        host=endpoint.host,
        subdomain=endpoint.subdomain,
        path_prefix=endpoint.path_prefix,
        auth=endpoint.auth,
        middlewares=tuple(endpoint.middlewares),
        healthcheck_path=endpoint.healthcheck_path,
    )


def _base_service_config(component: ComponentSpec, spec: ProjectSpec, platform: Platform) -> dict:
    service_config: dict = {
        "networks": [platform.network],
    }
    if spec.env_file and component.shared_env_keys is None:
        service_config["env_file"] = spec.env_file
    environment = {key: f"${{{key}?Missing shared key {key}}}" for key in component.shared_env_keys or ()}
    environment.update(component.env_vars)
    for binding in spec.checkpoint_bindings:
        if binding.component == component.name:
            if "PROBE_CONFIG" in environment:
                raise ValueError(f"Checkpoint binding for {component.name} owns PROBE_CONFIG")
            environment["PROBE_CONFIG"] = binding.target
    if environment:
        service_config["environment"] = dict(sorted(environment.items()))
    if component.mode == "build":
        build_config: dict = {"context": component.build_context or "."}
        if component.dockerfile:
            build_config["dockerfile"] = component.dockerfile
        service_config["build"] = build_config
    if component.mode == "image" and component.image:
        service_config["image"] = component.image
    if component.command:
        service_config["command"] = component.command
    if component.mounts:
        service_config["volumes"] = [
            {"type": "bind", "source": mount.source, "target": mount.target,
             "read_only": True, "bind": {"create_host_path": False}}
            if mount.type in {"secret-file", "checkpoint-client"} else _mount_value(mount)
            for mount in component.mounts
        ]
    return service_config


def _mounts_by_component(bindings: tuple[ProjectResourceBindingRecord, ...]) -> dict[str, tuple[MountSpec, ...]]:
    grouped: dict[str, list[MountSpec]] = {}
    for binding in bindings:
        if not binding.component:
            continue
        for mount in binding.mounts:
            spec = _mount_spec(mount)
            grouped.setdefault(binding.component, []).append(spec)
    return {component: tuple(mounts) for component, mounts in grouped.items()}


def _mount_spec(raw: dict) -> MountSpec:
    return MountSpec(
        source=str(raw["source"]),
        target=str(raw["target"]),
        type=str(raw.get("type") or "volume"),
        read_only=bool(raw.get("read_only") or raw.get("readonly")),
        external=bool(raw.get("external")),
    )


def _mount_value(mount: MountSpec) -> str:
    suffix = ":ro" if mount.read_only else ""
    return f"{mount.source}:{mount.target}{suffix}"


def _endpoint_labels(spec: ProjectSpec, endpoint: EndpointSpec, platform: Platform) -> list[str]:
    router = _sanitize(f"{spec.environment}-{spec.name}-{endpoint.name}")
    service = router
    labels = [
        f"traefik.http.routers.{router}.rule={_rule(spec, endpoint, platform)}",
        f"traefik.http.routers.{router}.entrypoints={platform.entrypoint}",
        f"traefik.http.routers.{router}.tls.certresolver={platform.certresolver}",
        f"traefik.http.routers.{router}.service={service}",
        f"traefik.http.services.{service}.loadbalancer.server.port={endpoint.port}",
    ]
    middlewares = list(endpoint.middlewares)
    if endpoint.auth == "sso":
        middlewares = list(platform.sso_middlewares) + middlewares
    if middlewares:
        labels.append(f"traefik.http.routers.{router}.middlewares={','.join(middlewares)}")
    return labels


def _rule(spec: ProjectSpec, endpoint: EndpointSpec, platform: Platform) -> str:
    parts = [f"Host(`{project_route_host(spec, endpoint, platform)}`)"]
    if endpoint.path_prefix:
        parts.append(f"PathPrefix(`{endpoint.path_prefix}`)")
    return " && ".join(parts)


_ROUTE_PART = re.compile(r'(Host|PathPrefix)\s*\(\s*(?:`([^`]+)`|"([^"]+)")\s*\)')


def _route_key(rule: str) -> tuple[str, str] | None:
    parts = {}
    for part in rule.split("&&"):
        match = _ROUTE_PART.fullmatch(part.strip())
        if not match or match[1] in parts:
            return None
        parts[match[1]] = match[2] or match[3]
    if "Host" not in parts:
        return None
    return parts["Host"].rstrip(".").lower(), parts.get("PathPrefix", "/")


def validate_project_routes(spec: ProjectSpec, source_services: dict) -> None:
    expected = {}
    for endpoint in spec.endpoints:
        router = _sanitize(f"{spec.environment}-{spec.name}-{endpoint.name}")
        rule = _route_key(_rule(spec, endpoint, DEFAULT_PLATFORM))
        if rule is None:
            raise ValueError(f"Invalid managed route: {endpoint.name}")
        if rule in expected:
            raise ValueError(f"Catalog endpoints {expected[rule]} and {endpoint.name} own the same route")
        expected[rule] = endpoint.name
    managed_names = {_sanitize(f"{spec.environment}-{spec.name}-{e.name}") for e in spec.endpoints}
    for service, config in source_services.items():
        labels = config.get("labels") or {}
        for label, value in labels.items():
            match = re.fullmatch(r"traefik\.http\.routers\.([^.]+)\.(.+)", label)
            if not match:
                continue
            router, field = match.groups()
            rule = _route_key(value) if field == "rule" else None
            if router.lower() in managed_names or rule in expected:
                raise ValueError(f"Compose service {service} declares router {router} which conflicts with a catalog endpoint")


def _sanitize(value: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", value.lower()).strip("-")
