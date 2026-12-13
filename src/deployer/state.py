from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from types import EllipsisType


@dataclass(frozen=True)
class DeploymentRecord:
    id: int
    project: str
    environment: str
    action: str
    version: str | None
    status: str
    started_at: str
    finished_at: str | None
    log: str


@dataclass(frozen=True)
class ServiceRecord:
    id: int
    name: str
    source_type: str
    source_url: str | None
    source_path: str
    default_branch: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class EnvironmentProfileRecord:
    name: str
    url_prefix: str
    deploy_mode: str
    deploy_source: str | None
    deploy_pattern: str | None
    deploy_pattern_type: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class EnvironmentRecord:
    id: int
    service_id: int
    name: str
    subdomain: str
    url_prefix: str
    deploy_mode: str
    deploy_source: str | None
    deploy_pattern: str | None
    deploy_pattern_type: str | None
    env_vars: dict[str, str]
    current_version: str | None
    current_ref: str | None
    current_commit: str | None
    last_deployment_id: int | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class EnvironmentProjectRecord:
    id: int
    environment: str
    name: str
    source_type: str
    source_url: str | None
    source_path: str
    default_ref: str | None
    compose_files: tuple[str, ...]
    deploy_mode: str
    deploy_source: str | None
    deploy_pattern: str | None
    deploy_pattern_type: str | None
    env_vars: dict[str, str]
    current_version: str | None
    current_ref: str | None
    current_commit: str | None
    last_deployment_id: int | None
    candidate_ref: str | None
    candidate_commit: str | None
    candidate_event_id: int | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ProjectComponentRecord:
    id: int
    project_id: int
    name: str
    mode: str
    compose_service: str | None
    build_context: str | None
    dockerfile: str | None
    image: str | None
    command: str | None
    port: int | None
    env_vars: dict[str, str]
    created_at: str
    updated_at: str
    shared_env_keys: tuple[str, ...] | None = None


@dataclass(frozen=True)
class ProjectEndpointRecord:
    id: int
    project_id: int
    name: str
    component: str
    port: int
    host: str | None
    subdomain: str | None
    path_prefix: str | None
    auth: str
    middlewares: tuple[str, ...]
    healthcheck_path: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ProjectDependencyRecord:
    id: int
    project_id: int
    name: str
    type: str
    target: str
    outputs: dict[str, str]
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class EnvironmentResourceRecord:
    id: int
    environment: str
    name: str
    type: str
    config: dict
    status: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class ProjectResourceBindingRecord:
    id: int
    project_id: int
    environment: str
    project: str
    name: str
    resource_name: str
    component: str | None
    config: dict
    outputs: dict[str, str]
    mounts: tuple[dict, ...]
    status: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class JobRecord:
    id: int
    service: str
    environment: str
    action: str
    status: str
    ref: str | None
    version: str | None
    dry_run: bool
    deployment_id: int | None
    created_at: str
    started_at: str | None
    finished_at: str | None
    log: str
    error: str | None


@dataclass(frozen=True)
class RuntimeStatusRecord:
    id: int
    environment: str
    project: str
    state: str
    health: str
    containers: tuple[dict, ...]
    raw: str
    error: str | None
    checked_at: str


@dataclass(frozen=True)
class WebhookEventRecord:
    id: int
    provider: str
    event_type: str
    delivery_id: str | None
    repository: str | None
    ref: str | None
    ref_type: str | None
    ref_name: str | None
    commit_hash: str | None
    matched_projects: tuple[str, ...]
    action: str
    status: str
    payload: dict
    created_at: str


class StateStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def create_deployment(
        self,
        project: str,
        environment: str,
        action: str,
        version: str | None,
    ) -> int:
        now = _now()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO deployments(project, environment, action, version, status, started_at, log)
                VALUES (?, ?, ?, ?, 'running', ?, '')
                """,
                (project, environment, action, version, now),
            )
            return int(cursor.lastrowid)

    def create_job(
        self,
        service: str,
        environment: str,
        action: str,
        ref: str | None = None,
        version: str | None = None,
        dry_run: bool = False,
    ) -> int:
        now = _now()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO deployment_jobs(
                    service, environment, action, status, ref, version, dry_run, created_at, log
                )
                VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, '')
                """,
                (service, environment, action, ref, version, int(dry_run), now),
            )
            return int(cursor.lastrowid)

    def start_job(self, job_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE deployment_jobs
                SET status = 'running', started_at = ?
                WHERE id = ?
                """,
                (_now(), job_id),
            )

    def finish_job(
        self,
        job_id: int,
        status: str,
        log: str,
        deployment_id: int | None = None,
        error: str | None = None,
    ) -> None:
        if status not in {"success", "failed"}:
            raise ValueError("status must be success or failed")
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE deployment_jobs
                SET status = ?, deployment_id = ?, finished_at = ?, log = ?, error = ?
                WHERE id = ?
                """,
                (status, deployment_id, _now(), log, error, job_id),
            )

    def get_job(self, job_id: int) -> JobRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, service, environment, action, status, ref, version, dry_run,
                       deployment_id, created_at, started_at, finished_at, log, error
                FROM deployment_jobs
                WHERE id = ?
                """,
                (job_id,),
            ).fetchone()
        return _job_record(row) if row else None

    def list_jobs(
        self,
        service: str | None = None,
        environment: str | None = None,
        limit: int = 50,
    ) -> list[JobRecord]:
        where = []
        params: list[object] = []
        if service:
            where.append("service = ?")
            params.append(service)
        if environment:
            where.append("environment = ?")
            params.append(environment)
        where_sql = f"WHERE {' AND '.join(where)}" if where else ""
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT id, service, environment, action, status, ref, version, dry_run,
                       deployment_id, created_at, started_at, finished_at, log, error
                FROM deployment_jobs
                {where_sql}
                ORDER BY id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [_job_record(row) for row in rows]

    def upsert_runtime_status(
        self,
        environment: str,
        project: str,
        state: str,
        health: str,
        containers: tuple[dict, ...] = (),
        raw: str = "",
        error: str | None = None,
    ) -> RuntimeStatusRecord:
        now = _now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runtime_status(
                    environment, project, state, health, containers_json, raw, error, checked_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(environment, project) DO UPDATE SET
                    state = excluded.state,
                    health = excluded.health,
                    containers_json = excluded.containers_json,
                    raw = excluded.raw,
                    error = excluded.error,
                    checked_at = excluded.checked_at
                """,
                (
                    environment,
                    project,
                    state,
                    health,
                    json.dumps(list(containers), sort_keys=True),
                    raw,
                    error,
                    now,
                ),
            )
        return self.require_runtime_status(environment, project)

    def get_runtime_status(self, environment: str, project: str) -> RuntimeStatusRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, environment, project, state, health, containers_json, raw, error, checked_at
                FROM runtime_status
                WHERE environment = ? AND project = ?
                """,
                (environment, project),
            ).fetchone()
        return _runtime_status_record(row) if row else None

    def require_runtime_status(self, environment: str, project: str) -> RuntimeStatusRecord:
        status = self.get_runtime_status(environment, project)
        if status is None:
            raise KeyError(f"{environment}:{project}")
        return status

    def create_webhook_event(
        self,
        provider: str,
        event_type: str,
        delivery_id: str | None,
        repository: str | None,
        ref: str | None,
        ref_type: str | None,
        ref_name: str | None,
        commit_hash: str | None,
        matched_projects: tuple[str, ...],
        action: str,
        status: str,
        payload: dict,
    ) -> int:
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO webhook_events(
                    provider, event_type, delivery_id, repository, ref, ref_type, ref_name,
                    commit_hash, matched_projects_json, action, status, payload_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    provider,
                    event_type,
                    delivery_id,
                    repository,
                    ref,
                    ref_type,
                    ref_name,
                    commit_hash,
                    json.dumps(list(matched_projects)),
                    action,
                    status,
                    json.dumps(payload, sort_keys=True),
                    _now(),
                ),
            )
            return int(cursor.lastrowid)

    def get_webhook_event(self, event_id: int) -> WebhookEventRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, provider, event_type, delivery_id, repository, ref, ref_type, ref_name,
                       commit_hash, matched_projects_json, action, status, payload_json, created_at
                FROM webhook_events
                WHERE id = ?
                """,
                (event_id,),
            ).fetchone()
        return _webhook_event_record(row) if row else None

    def list_webhook_events(self, limit: int = 50) -> list[WebhookEventRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, provider, event_type, delivery_id, repository, ref, ref_type, ref_name,
                       commit_hash, matched_projects_json, action, status, payload_json, created_at
                FROM webhook_events
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [_webhook_event_record(row) for row in rows]

    def add_service(
        self,
        name: str,
        source_type: str,
        source_path: str,
        source_url: str | None = None,
        default_branch: str | None = None,
    ) -> ServiceRecord:
        if source_type not in {"git", "local"}:
            raise ValueError("source_type must be git or local")
        now = _now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO services(name, source_type, source_url, source_path, default_branch, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (name, source_type, source_url, source_path, default_branch, now, now),
            )
        return self.require_service(name)

    def list_services(self) -> list[ServiceRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, name, source_type, source_url, source_path, default_branch, created_at, updated_at
                FROM services
                ORDER BY name
                """
            ).fetchall()
        return [ServiceRecord(*row) for row in rows]

    def get_service(self, name: str) -> ServiceRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, name, source_type, source_url, source_path, default_branch, created_at, updated_at
                FROM services
                WHERE name = ?
                """,
                (name,),
            ).fetchone()
        return ServiceRecord(*row) if row else None

    def require_service(self, name: str) -> ServiceRecord:
        service = self.get_service(name)
        if service is None:
            raise KeyError(name)
        return service

    def remove_service(self, name: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM services WHERE name = ?", (name,))
            return cursor.rowcount > 0

    def list_environment_profiles(self) -> list[EnvironmentProfileRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT name, url_prefix, deploy_mode, deploy_source, deploy_pattern,
                       deploy_pattern_type, created_at, updated_at
                FROM environment_profiles
                ORDER BY CASE name WHEN 'prod' THEN 0 WHEN 'dev' THEN 1 ELSE 2 END, name
                """
            ).fetchall()
        return [EnvironmentProfileRecord(*row) for row in rows]

    def get_environment_profile(self, name: str) -> EnvironmentProfileRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT name, url_prefix, deploy_mode, deploy_source, deploy_pattern,
                       deploy_pattern_type, created_at, updated_at
                FROM environment_profiles
                WHERE name = ?
                """,
                (name,),
            ).fetchone()
        return EnvironmentProfileRecord(*row) if row else None

    def require_environment_profile(self, name: str) -> EnvironmentProfileRecord:
        profile = self.get_environment_profile(name)
        if profile is None:
            raise KeyError(name)
        return profile

    def add_environment_profile(
        self,
        name: str,
        url_prefix: str | None = None,
        deploy_mode: str = "manual",
        deploy_source: str | None = None,
        deploy_pattern: str | None = None,
        deploy_pattern_type: str | None = None,
    ) -> EnvironmentProfileRecord:
        now = _now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO environment_profiles(
                    name, url_prefix, deploy_mode, deploy_source, deploy_pattern,
                    deploy_pattern_type, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name,
                    _default_url_prefix(name) if url_prefix is None else url_prefix,
                    deploy_mode,
                    deploy_source,
                    deploy_pattern,
                    deploy_pattern_type,
                    now,
                    now,
                ),
            )
        return self.require_environment_profile(name)

    def update_environment_profile(
        self,
        name: str,
        url_prefix: str | None = None,
        deploy_mode: str | None = None,
        deploy_source: str | None = None,
        deploy_pattern: str | None = None,
        deploy_pattern_type: str | None = None,
    ) -> EnvironmentProfileRecord:
        record = self.require_environment_profile(name)
        values = {
            "url_prefix": record.url_prefix if url_prefix is None else url_prefix,
            "deploy_mode": record.deploy_mode if deploy_mode is None else deploy_mode,
            "deploy_source": record.deploy_source if deploy_source is None else deploy_source,
            "deploy_pattern": record.deploy_pattern if deploy_pattern is None else deploy_pattern,
            "deploy_pattern_type": record.deploy_pattern_type if deploy_pattern_type is None else deploy_pattern_type,
        }
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE environment_profiles
                SET url_prefix = ?, deploy_mode = ?, deploy_source = ?,
                    deploy_pattern = ?, deploy_pattern_type = ?, updated_at = ?
                WHERE name = ?
                """,
                (
                    values["url_prefix"],
                    values["deploy_mode"],
                    values["deploy_source"],
                    values["deploy_pattern"],
                    values["deploy_pattern_type"],
                    _now(),
                    name,
                ),
            )
        return self.require_environment_profile(name)

    def remove_environment_profile(self, name: str) -> bool:
        with self._connect() as conn:
            old_used = conn.execute("SELECT 1 FROM environments WHERE name = ? LIMIT 1", (name,)).fetchone()
            new_used = conn.execute(
                "SELECT 1 FROM environment_projects WHERE environment = ? LIMIT 1",
                (name,),
            ).fetchone()
            if old_used or new_used:
                raise ValueError(f"Environment profile is in use: {name}")
            cursor = conn.execute("DELETE FROM environment_profiles WHERE name = ?", (name,))
            return cursor.rowcount > 0

    def add_project(
        self,
        environment: str,
        name: str,
        source_type: str,
        source_path: str,
        source_url: str | None = None,
        default_ref: str | None = None,
        compose_files: tuple[str, ...] = ("docker-compose.yml",),
        deploy_mode: str = "manual",
        deploy_source: str | None = None,
        deploy_pattern: str | None = None,
        deploy_pattern_type: str | None = None,
    ) -> EnvironmentProjectRecord:
        if source_type not in {"git", "local"}:
            raise ValueError("source_type must be git or local")
        self.require_environment_profile(environment)
        now = _now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO environment_projects(
                    environment, name, source_type, source_url, source_path, default_ref,
                    compose_files_json, deploy_mode, deploy_source, deploy_pattern, deploy_pattern_type,
                    env_vars_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', ?, ?)
                """,
                (
                    environment,
                    name,
                    source_type,
                    source_url,
                    source_path,
                    default_ref,
                    json.dumps(list(compose_files)),
                    deploy_mode,
                    deploy_source,
                    deploy_pattern,
                    deploy_pattern_type,
                    now,
                    now,
                ),
            )
        return self.require_project(environment, name)

    def list_projects(self, environment: str | None = None) -> list[EnvironmentProjectRecord]:
        where = ""
        params: list[object] = []
        if environment is not None:
            where = "WHERE environment = ?"
            params.append(environment)
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT id, environment, name, source_type, source_url, source_path, default_ref,
                       compose_files_json, deploy_mode, deploy_source, deploy_pattern, deploy_pattern_type,
                       env_vars_json, current_version, current_ref, current_commit,
                       last_deployment_id, candidate_ref, candidate_commit, candidate_event_id, created_at, updated_at
                FROM environment_projects
                {where}
                ORDER BY environment, name
                """,
                params,
            ).fetchall()
        return [_environment_project_record(row) for row in rows]

    def get_project(self, environment: str, name: str) -> EnvironmentProjectRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, environment, name, source_type, source_url, source_path, default_ref,
                       compose_files_json, deploy_mode, deploy_source, deploy_pattern, deploy_pattern_type,
                       env_vars_json, current_version, current_ref, current_commit,
                       last_deployment_id, candidate_ref, candidate_commit, candidate_event_id, created_at, updated_at
                FROM environment_projects
                WHERE environment = ? AND name = ?
                """,
                (environment, name),
            ).fetchone()
        return _environment_project_record(row) if row else None

    def require_project(self, environment: str, name: str) -> EnvironmentProjectRecord:
        project = self.get_project(environment, name)
        if project is None:
            raise KeyError(f"{environment}:{name}")
        return project

    def remove_project(self, environment: str, name: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM environment_projects WHERE environment = ? AND name = ?",
                (environment, name),
            )
            return cursor.rowcount > 0

    def set_project_env_var(self, environment: str, name: str, key: str, value: str) -> EnvironmentProjectRecord:
        project = self.require_project(environment, name)
        env_vars = dict(project.env_vars)
        env_vars[key] = value
        self._update_project_env_vars(project.id, env_vars)
        return self.require_project(environment, name)

    def update_project_policy(
        self,
        environment: str,
        name: str,
        deploy_mode: str,
        deploy_source: str | None,
        deploy_pattern: str | None,
        deploy_pattern_type: str | None,
    ) -> EnvironmentProjectRecord:
        project = self.require_project(environment, name)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE environment_projects
                SET deploy_mode = ?, deploy_source = ?, deploy_pattern = ?,
                    deploy_pattern_type = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    deploy_mode,
                    deploy_source,
                    deploy_pattern,
                    deploy_pattern_type,
                    _now(),
                    project.id,
                ),
            )
        return self.require_project(environment, name)

    def unset_project_env_var(self, environment: str, name: str, key: str) -> EnvironmentProjectRecord:
        project = self.require_project(environment, name)
        env_vars = dict(project.env_vars)
        env_vars.pop(key, None)
        self._update_project_env_vars(project.id, env_vars)
        return self.require_project(environment, name)

    def update_project_source_state(
        self,
        environment: str,
        name: str,
        version: str | None,
        ref: str | None,
        commit_hash: str | None,
    ) -> None:
        project = self.require_project(environment, name)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE environment_projects
                SET current_version = ?, current_ref = ?, current_commit = ?, updated_at = ?
                WHERE id = ?
                """,
                (version, ref, commit_hash, _now(), project.id),
            )

    def update_project_version(
        self,
        environment: str,
        name: str,
        deployment_id: int,
        version: str | None,
        ref: str | None,
        commit_hash: str | None,
    ) -> None:
        project = self.require_project(environment, name)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE environment_projects
                SET current_version = ?, current_ref = ?, current_commit = ?,
                    last_deployment_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (version, ref, commit_hash, deployment_id, _now(), project.id),
            )

    def update_project_candidate(
        self,
        environment: str,
        name: str,
        ref: str | None,
        commit_hash: str | None,
        event_id: int | None,
    ) -> None:
        project = self.require_project(environment, name)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE environment_projects
                SET candidate_ref = ?, candidate_commit = ?, candidate_event_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (ref, commit_hash, event_id, _now(), project.id),
            )

    def clear_project_candidate(self, environment: str, name: str) -> None:
        self.update_project_candidate(environment, name, None, None, None)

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
        project_record = self.require_project(environment, project)
        now = _now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO project_components(
                    project_id, name, mode, compose_service, build_context, dockerfile,
                    image, command, port, env_vars_json, created_at, updated_at, shared_env_keys_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_record.id,
                    name,
                    mode,
                    compose_service,
                    build_context,
                    dockerfile,
                    image,
                    command,
                    port,
                    json.dumps(env_vars or {}, sort_keys=True),
                    now,
                    now,
                    json.dumps(shared_env_keys),
                ),
            )
        return self.require_component(environment, project, name)

    def list_components(self, environment: str, project: str) -> list[ProjectComponentRecord]:
        project_record = self.require_project(environment, project)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, project_id, name, mode, compose_service, build_context, dockerfile,
                       image, command, port, env_vars_json, created_at, updated_at, shared_env_keys_json
                FROM project_components
                WHERE project_id = ?
                ORDER BY name
                """,
                (project_record.id,),
            ).fetchall()
        return [_project_component_record(row) for row in rows]

    def get_component(self, environment: str, project: str, name: str) -> ProjectComponentRecord | None:
        project_record = self.require_project(environment, project)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, project_id, name, mode, compose_service, build_context, dockerfile,
                       image, command, port, env_vars_json, created_at, updated_at, shared_env_keys_json
                FROM project_components
                WHERE project_id = ? AND name = ?
                """,
                (project_record.id, name),
            ).fetchone()
        return _project_component_record(row) if row else None

    def require_component(self, environment: str, project: str, name: str) -> ProjectComponentRecord:
        component = self.get_component(environment, project, name)
        if component is None:
            raise KeyError(f"{environment}:{project}:{name}")
        return component

    def update_component(
        self,
        environment: str,
        project: str,
        name: str,
        *,
        mode: str,
        compose_service: str | None = None,
        build_context: str | None = None,
        dockerfile: str | None = None,
        image: str | None = None,
        command: str | None = None,
        port: int | None = None,
        env_vars: dict[str, str] | None = None,
        shared_env_keys: tuple[str, ...] | None | EllipsisType = ...,
    ) -> ProjectComponentRecord:
        component = self.require_component(environment, project, name)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE project_components
                SET mode = ?, compose_service = ?, build_context = ?, dockerfile = ?,
                    image = ?, command = ?, port = ?, env_vars_json = ?, updated_at = ?,
                    shared_env_keys_json = COALESCE(?, shared_env_keys_json)
                WHERE id = ?
                """,
                (
                    mode,
                    compose_service,
                    build_context,
                    dockerfile,
                    image,
                    command,
                    port,
                    json.dumps(env_vars or {}, sort_keys=True),
                    _now(),
                    None if shared_env_keys is ... else json.dumps(shared_env_keys),
                    component.id,
                ),
            )
        return self.require_component(environment, project, name)

    def delete_component(self, environment: str, project: str, name: str) -> bool:
        component = self.get_component(environment, project, name)
        if component is None:
            return False
        with self._connect() as conn:
            conn.execute("DELETE FROM project_components WHERE id = ?", (component.id,))
        return True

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
        project_record = self.require_project(environment, project)
        self.require_component(environment, project, component)
        now = _now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO project_endpoints(
                    project_id, name, component, port, host, subdomain, path_prefix, auth,
                    middlewares_json, healthcheck_path, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_record.id,
                    name,
                    component,
                    port,
                    host,
                    subdomain,
                    path_prefix,
                    auth,
                    json.dumps(list(middlewares)),
                    healthcheck_path,
                    now,
                    now,
                ),
            )
        return self.require_endpoint(environment, project, name)

    def list_endpoints(self, environment: str, project: str) -> list[ProjectEndpointRecord]:
        project_record = self.require_project(environment, project)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, project_id, name, component, port, host, subdomain, path_prefix,
                       auth, middlewares_json, healthcheck_path, created_at, updated_at
                FROM project_endpoints
                WHERE project_id = ?
                ORDER BY name
                """,
                (project_record.id,),
            ).fetchall()
        return [_project_endpoint_record(row) for row in rows]

    def get_endpoint(self, environment: str, project: str, name: str) -> ProjectEndpointRecord | None:
        project_record = self.require_project(environment, project)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, project_id, name, component, port, host, subdomain, path_prefix,
                       auth, middlewares_json, healthcheck_path, created_at, updated_at
                FROM project_endpoints
                WHERE project_id = ? AND name = ?
                """,
                (project_record.id, name),
            ).fetchone()
        return _project_endpoint_record(row) if row else None

    def require_endpoint(self, environment: str, project: str, name: str) -> ProjectEndpointRecord:
        endpoint = self.get_endpoint(environment, project, name)
        if endpoint is None:
            raise KeyError(f"{environment}:{project}:{name}")
        return endpoint

    def update_endpoint(
        self,
        environment: str,
        project: str,
        name: str,
        *,
        component: str,
        port: int,
        host: str | None = None,
        subdomain: str | None = None,
        path_prefix: str | None = None,
        auth: str = "none",
        middlewares: tuple[str, ...] = (),
        healthcheck_path: str | None = None,
    ) -> ProjectEndpointRecord:
        endpoint = self.require_endpoint(environment, project, name)
        self.require_component(environment, project, component)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE project_endpoints
                SET component = ?, port = ?, host = ?, subdomain = ?, path_prefix = ?,
                    auth = ?, middlewares_json = ?, healthcheck_path = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    component,
                    port,
                    host,
                    subdomain,
                    path_prefix,
                    auth,
                    json.dumps(list(middlewares)),
                    healthcheck_path,
                    _now(),
                    endpoint.id,
                ),
            )
        return self.require_endpoint(environment, project, name)

    def delete_endpoint(self, environment: str, project: str, name: str) -> bool:
        endpoint = self.get_endpoint(environment, project, name)
        if endpoint is None:
            return False
        with self._connect() as conn:
            conn.execute("DELETE FROM project_endpoints WHERE id = ?", (endpoint.id,))
        return True

    def add_dependency(
        self,
        environment: str,
        project: str,
        name: str,
        type: str,
        target: str,
        outputs: dict[str, str] | None = None,
    ) -> ProjectDependencyRecord:
        project_record = self.require_project(environment, project)
        now = _now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO project_dependencies(
                    project_id, name, type, target, outputs_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (project_record.id, name, type, target, json.dumps(outputs or {}, sort_keys=True), now, now),
            )
        return self.require_dependency(environment, project, name)

    def list_dependencies(self, environment: str, project: str) -> list[ProjectDependencyRecord]:
        project_record = self.require_project(environment, project)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, project_id, name, type, target, outputs_json, created_at, updated_at
                FROM project_dependencies
                WHERE project_id = ?
                ORDER BY name
                """,
                (project_record.id,),
            ).fetchall()
        return [_project_dependency_record(row) for row in rows]

    def get_dependency(self, environment: str, project: str, name: str) -> ProjectDependencyRecord | None:
        project_record = self.require_project(environment, project)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, project_id, name, type, target, outputs_json, created_at, updated_at
                FROM project_dependencies
                WHERE project_id = ? AND name = ?
                """,
                (project_record.id, name),
            ).fetchone()
        return _project_dependency_record(row) if row else None

    def require_dependency(self, environment: str, project: str, name: str) -> ProjectDependencyRecord:
        dependency = self.get_dependency(environment, project, name)
        if dependency is None:
            raise KeyError(f"{environment}:{project}:{name}")
        return dependency

    def update_dependency(
        self,
        environment: str,
        project: str,
        name: str,
        *,
        type: str,
        target: str,
        outputs: dict[str, str] | None = None,
    ) -> ProjectDependencyRecord:
        dependency = self.require_dependency(environment, project, name)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE project_dependencies
                SET type = ?, target = ?, outputs_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (type, target, json.dumps(outputs or {}, sort_keys=True), _now(), dependency.id),
            )
        return self.require_dependency(environment, project, name)

    def delete_dependency(self, environment: str, project: str, name: str) -> bool:
        dependency = self.get_dependency(environment, project, name)
        if dependency is None:
            return False
        with self._connect() as conn:
            conn.execute("DELETE FROM project_dependencies WHERE id = ?", (dependency.id,))
        return True

    def add_environment_resource(
        self,
        environment: str,
        name: str,
        type: str,
        config: dict | None = None,
        status: str = "active",
    ) -> EnvironmentResourceRecord:
        self.require_environment_profile(environment)
        now = _now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO environment_resources(
                    environment, name, type, config_json, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (environment, name, type, json.dumps(config or {}, sort_keys=True), status, now, now),
            )
        return self.require_environment_resource(environment, name)

    def list_environment_resources(self, environment: str | None = None) -> list[EnvironmentResourceRecord]:
        where = ""
        params: list[object] = []
        if environment is not None:
            where = "WHERE environment = ?"
            params.append(environment)
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT id, environment, name, type, config_json, status, created_at, updated_at
                FROM environment_resources
                {where}
                ORDER BY environment, name
                """,
                params,
            ).fetchall()
        return [_environment_resource_record(row) for row in rows]

    def get_environment_resource(self, environment: str, name: str) -> EnvironmentResourceRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT id, environment, name, type, config_json, status, created_at, updated_at
                FROM environment_resources
                WHERE environment = ? AND name = ?
                """,
                (environment, name),
            ).fetchone()
        return _environment_resource_record(row) if row else None

    def require_environment_resource(self, environment: str, name: str) -> EnvironmentResourceRecord:
        resource = self.get_environment_resource(environment, name)
        if resource is None:
            raise KeyError(f"{environment}:{name}")
        return resource

    def add_project_resource_binding(
        self,
        environment: str,
        project: str,
        name: str,
        resource_name: str,
        component: str | None = None,
        config: dict | None = None,
        outputs: dict[str, str] | None = None,
        mounts: tuple[dict, ...] = (),
        status: str = "active",
    ) -> ProjectResourceBindingRecord:
        project_record = self.require_project(environment, project)
        self.require_environment_resource(environment, resource_name)
        if component is not None:
            self.require_component(environment, project, component)
        now = _now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO project_resource_bindings(
                    project_id, name, resource_name, component, config_json, outputs_json,
                    mounts_json, status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_record.id,
                    name,
                    resource_name,
                    component,
                    json.dumps(config or {}, sort_keys=True),
                    json.dumps(outputs or {}, sort_keys=True),
                    json.dumps(list(mounts), sort_keys=True),
                    status,
                    now,
                    now,
                ),
            )
        return self.require_project_resource_binding(environment, project, name)

    def list_project_resource_bindings(self, environment: str, project: str) -> list[ProjectResourceBindingRecord]:
        project_record = self.require_project(environment, project)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT b.id, b.project_id, p.environment, p.name, b.name, b.resource_name,
                       b.component, b.config_json, b.outputs_json, b.mounts_json,
                       b.status, b.created_at, b.updated_at
                FROM project_resource_bindings b
                JOIN environment_projects p ON p.id = b.project_id
                WHERE b.project_id = ?
                ORDER BY b.name
                """,
                (project_record.id,),
            ).fetchall()
        return [_project_resource_binding_record(row) for row in rows]

    def get_project_resource_binding(
        self,
        environment: str,
        project: str,
        name: str,
    ) -> ProjectResourceBindingRecord | None:
        project_record = self.require_project(environment, project)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT b.id, b.project_id, p.environment, p.name, b.name, b.resource_name,
                       b.component, b.config_json, b.outputs_json, b.mounts_json,
                       b.status, b.created_at, b.updated_at
                FROM project_resource_bindings b
                JOIN environment_projects p ON p.id = b.project_id
                WHERE b.project_id = ? AND b.name = ?
                """,
                (project_record.id, name),
            ).fetchone()
        return _project_resource_binding_record(row) if row else None

    def require_project_resource_binding(
        self,
        environment: str,
        project: str,
        name: str,
    ) -> ProjectResourceBindingRecord:
        binding = self.get_project_resource_binding(environment, project, name)
        if binding is None:
            raise KeyError(f"{environment}:{project}:{name}")
        return binding

    def update_project_resource_binding(
        self,
        environment: str,
        project: str,
        name: str,
        config: dict | None = None,
        outputs: dict[str, str] | None = None,
        mounts: tuple[dict, ...] | None = None,
        status: str | None = None,
    ) -> ProjectResourceBindingRecord:
        binding = self.require_project_resource_binding(environment, project, name)
        next_config = binding.config if config is None else config
        next_outputs = binding.outputs if outputs is None else outputs
        next_mounts = binding.mounts if mounts is None else mounts
        next_status = binding.status if status is None else status
        now = _now()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE project_resource_bindings
                SET config_json = ?, outputs_json = ?, mounts_json = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    json.dumps(next_config, sort_keys=True),
                    json.dumps(next_outputs, sort_keys=True),
                    json.dumps(list(next_mounts), sort_keys=True),
                    next_status,
                    now,
                    binding.id,
                ),
            )
        return self.require_project_resource_binding(environment, project, name)

    def replace_checkpoint_client(self, binding: ProjectResourceBindingRecord, config: dict, mount: dict,
                                  actor: str, action: str) -> None:
        before = {"client_id": binding.config["client_id"], "reference": Path(binding.mounts[0]["source"]).name}
        after = {"client_id": config["client_id"], "reference": Path(mount["source"]).name}
        now = _now()
        with self._connect() as conn:
            changed = conn.execute(
                """UPDATE project_resource_bindings SET config_json = ?, mounts_json = ?, updated_at = ?
                   WHERE id = ? AND updated_at = ?""",
                (json.dumps(config, sort_keys=True), json.dumps([mount], sort_keys=True), now,
                 binding.id, binding.updated_at),
            )
            if changed.rowcount != 1:
                raise ValueError("Binding changed after preview; generate a new plan")
            conn.execute(
                """INSERT INTO checkpoint_client_changes(binding_id, action, actor, changed_at, before_json, after_json)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (binding.id, action, actor, now, json.dumps(before), json.dumps(after)),
            )

    def checkpoint_client_history(self, binding_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT id, action, actor, changed_at, before_json, after_json
                   FROM checkpoint_client_changes WHERE binding_id = ? ORDER BY id DESC""",
                (binding_id,),
            ).fetchall()
        return [
            {"id": row[0], "action": row[1], "actor": row[2], "changed_at": row[3],
             "before": json.loads(row[4]), "after": json.loads(row[5])}
            for row in rows
        ]

    def list_environments(self, service_name: str) -> list[EnvironmentRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT e.id, e.service_id, e.name, e.subdomain,
                       p.url_prefix, p.deploy_mode, p.deploy_source, p.deploy_pattern, p.deploy_pattern_type,
                       e.env_vars_json,
                       e.current_version, e.current_ref, e.current_commit,
                       e.last_deployment_id, e.created_at, e.updated_at
                FROM environments e
                JOIN services s ON s.id = e.service_id
                JOIN environment_profiles p ON p.name = e.name
                WHERE s.name = ?
                ORDER BY
                    CASE e.name WHEN 'prod' THEN 0 WHEN 'dev' THEN 1 ELSE 2 END,
                    e.name
                """,
                (service_name,),
            ).fetchall()
        return [_environment_record(row) for row in rows]

    def add_environment(
        self,
        service_name: str,
        environment: str,
    ) -> EnvironmentRecord:
        service = self.require_service(service_name)
        self.require_environment_profile(environment)
        now = _now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO environments(service_id, name, subdomain, env_vars_json, created_at, updated_at)
                VALUES (?, ?, ?, '{}', ?, ?)
                """,
                (service.id, environment, service.name, now, now),
            )
        return self.require_environment(service_name, environment)

    def remove_environment(self, service_name: str, environment: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                """
                DELETE FROM environments
                WHERE id IN (
                    SELECT e.id
                    FROM environments e
                    JOIN services s ON s.id = e.service_id
                    WHERE s.name = ? AND e.name = ?
                )
                """,
                (service_name, environment),
            )
            return cursor.rowcount > 0

    def get_environment(self, service_name: str, environment: str) -> EnvironmentRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT e.id, e.service_id, e.name, e.subdomain,
                       p.url_prefix, p.deploy_mode, p.deploy_source, p.deploy_pattern, p.deploy_pattern_type,
                       e.env_vars_json,
                       e.current_version, e.current_ref, e.current_commit,
                       e.last_deployment_id, e.created_at, e.updated_at
                FROM environments e
                JOIN services s ON s.id = e.service_id
                JOIN environment_profiles p ON p.name = e.name
                WHERE s.name = ? AND e.name = ?
                """,
                (service_name, environment),
            ).fetchone()
        return _environment_record(row) if row else None

    def require_environment(self, service_name: str, environment: str) -> EnvironmentRecord:
        record = self.get_environment(service_name, environment)
        if record is None:
            raise KeyError(f"{service_name}:{environment}")
        return record

    def set_env_var(self, service_name: str, environment: str, key: str, value: str) -> EnvironmentRecord:
        record = self.require_environment(service_name, environment)
        env_vars = dict(record.env_vars)
        env_vars[key] = value
        self._update_env_vars(record.id, env_vars)
        return self.require_environment(service_name, environment)

    def unset_env_var(self, service_name: str, environment: str, key: str) -> EnvironmentRecord:
        record = self.require_environment(service_name, environment)
        env_vars = dict(record.env_vars)
        env_vars.pop(key, None)
        self._update_env_vars(record.id, env_vars)
        return self.require_environment(service_name, environment)

    def update_environment_version(
        self,
        service_name: str,
        environment: str,
        deployment_id: int,
        version: str | None,
        ref: str | None,
        commit_hash: str | None,
    ) -> None:
        record = self.require_environment(service_name, environment)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE environments
                SET current_version = ?, current_ref = ?, current_commit = ?,
                    last_deployment_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (version, ref, commit_hash, deployment_id, _now(), record.id),
            )

    def update_environment_source_state(
        self,
        service_name: str,
        environment: str,
        version: str | None,
        ref: str | None,
        commit_hash: str | None,
    ) -> None:
        record = self.require_environment(service_name, environment)
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE environments
                SET current_version = ?, current_ref = ?, current_commit = ?, updated_at = ?
                WHERE id = ?
                """,
                (version, ref, commit_hash, _now(), record.id),
            )

    def finish_deployment(self, deployment_id: int, status: str, log: str) -> None:
        if status not in {"success", "failed"}:
            raise ValueError("status must be success or failed")
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE deployments
                SET status = ?, finished_at = ?, log = ?
                WHERE id = ?
                """,
                (status, _now(), log, deployment_id),
            )

    def history(
        self,
        project: str,
        environment: str | None = None,
        limit: int = 20,
    ) -> list[DeploymentRecord]:
        where = "WHERE project = ?"
        params: list[object] = [project]
        if environment:
            where += " AND environment = ?"
            params.append(environment)
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT id, project, environment, action, version, status, started_at, finished_at, log
                FROM deployments
                {where}
                ORDER BY id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [DeploymentRecord(*row) for row in rows]

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _update_env_vars(self, environment_id: int, env_vars: dict[str, str]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE environments
                SET env_vars_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (json.dumps(env_vars, sort_keys=True), _now(), environment_id),
            )

    def _update_project_env_vars(self, project_id: int, env_vars: dict[str, str]) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE environment_projects
                SET env_vars_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (json.dumps(env_vars, sort_keys=True), _now(), project_id),
            )

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS deployments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project TEXT NOT NULL,
                    environment TEXT NOT NULL DEFAULT 'prod',
                    action TEXT NOT NULL DEFAULT 'deploy',
                    version TEXT,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    log TEXT NOT NULL
                )
                """
            )
            _ensure_column(conn, "deployments", "environment", "TEXT NOT NULL DEFAULT 'prod'")
            _ensure_column(conn, "deployments", "action", "TEXT NOT NULL DEFAULT 'deploy'")
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_deployments_project_id
                ON deployments(project, id)
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_deployments_project_environment_id
                ON deployments(project, environment, id)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS services (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    source_type TEXT NOT NULL,
                    source_url TEXT,
                    source_path TEXT NOT NULL,
                    default_branch TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS environment_profiles (
                    name TEXT PRIMARY KEY,
                    url_prefix TEXT NOT NULL DEFAULT '',
                    deploy_mode TEXT NOT NULL DEFAULT 'manual',
                    deploy_source TEXT,
                    deploy_pattern TEXT,
                    deploy_pattern_type TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            now = _now()
            _ensure_environment_profile(conn, "prod", "", now)
            _ensure_environment_profile(conn, "dev", "dev", now)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS environments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    service_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    subdomain TEXT NOT NULL,
                    url_prefix TEXT,
                    deploy_mode TEXT NOT NULL DEFAULT 'manual',
                    deploy_source TEXT,
                    deploy_pattern TEXT,
                    deploy_pattern_type TEXT,
                    env_vars_json TEXT NOT NULL DEFAULT '{}',
                    current_version TEXT,
                    current_ref TEXT,
                    current_commit TEXT,
                    last_deployment_id INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(service_id, name),
                    FOREIGN KEY(service_id) REFERENCES services(id) ON DELETE CASCADE
                )
                """
            )
            _ensure_column(conn, "environments", "url_prefix", "TEXT")
            _ensure_column(conn, "environments", "deploy_mode", "TEXT NOT NULL DEFAULT 'manual'")
            _ensure_column(conn, "environments", "deploy_source", "TEXT")
            _ensure_column(conn, "environments", "deploy_pattern", "TEXT")
            _ensure_column(conn, "environments", "deploy_pattern_type", "TEXT")
            conn.execute(
                """
                INSERT OR IGNORE INTO environment_profiles(
                    name, url_prefix, deploy_mode, deploy_source, deploy_pattern,
                    deploy_pattern_type, created_at, updated_at
                )
                SELECT DISTINCT
                    name,
                    COALESCE(url_prefix, CASE name WHEN 'prod' THEN '' ELSE name END),
                    COALESCE(deploy_mode, 'manual'),
                    deploy_source,
                    deploy_pattern,
                    deploy_pattern_type,
                    COALESCE(created_at, ?),
                    COALESCE(updated_at, ?)
                FROM environments
                """,
                (now, now),
            )
            conn.execute(
                """
                UPDATE environments
                SET url_prefix = CASE name WHEN 'prod' THEN '' ELSE name END
                WHERE url_prefix IS NULL
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_environments_service_name
                ON environments(service_id, name)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS deployment_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    service TEXT NOT NULL,
                    environment TEXT NOT NULL,
                    action TEXT NOT NULL,
                    status TEXT NOT NULL,
                    ref TEXT,
                    version TEXT,
                    dry_run INTEGER NOT NULL DEFAULT 0,
                    deployment_id INTEGER,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,
                    log TEXT NOT NULL DEFAULT '',
                    error TEXT,
                    FOREIGN KEY(deployment_id) REFERENCES deployments(id) ON DELETE SET NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_deployment_jobs_service_id
                ON deployment_jobs(service, id)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS runtime_status (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    environment TEXT NOT NULL,
                    project TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'unknown',
                    health TEXT NOT NULL DEFAULT 'unknown',
                    containers_json TEXT NOT NULL DEFAULT '[]',
                    raw TEXT NOT NULL DEFAULT '',
                    error TEXT,
                    checked_at TEXT NOT NULL,
                    UNIQUE(environment, project)
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_runtime_status_scope
                ON runtime_status(environment, project)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS environment_projects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    environment TEXT NOT NULL,
                    name TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    source_url TEXT,
                    source_path TEXT NOT NULL,
                    default_ref TEXT,
                    compose_files_json TEXT NOT NULL DEFAULT '["docker-compose.yml"]',
                    deploy_mode TEXT NOT NULL DEFAULT 'manual',
                    deploy_source TEXT,
                    deploy_pattern TEXT,
                    deploy_pattern_type TEXT,
                    env_vars_json TEXT NOT NULL DEFAULT '{}',
                    current_version TEXT,
                    current_ref TEXT,
                    current_commit TEXT,
                    last_deployment_id INTEGER,
                    candidate_ref TEXT,
                    candidate_commit TEXT,
                    candidate_event_id INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(environment, name),
                    FOREIGN KEY(environment) REFERENCES environment_profiles(name) ON DELETE RESTRICT,
                    FOREIGN KEY(last_deployment_id) REFERENCES deployments(id) ON DELETE SET NULL,
                    FOREIGN KEY(candidate_event_id) REFERENCES webhook_events(id) ON DELETE SET NULL
                )
                """
            )
            _ensure_column(
                conn,
                "environment_projects",
                "compose_files_json",
                "TEXT NOT NULL DEFAULT '[\"docker-compose.yml\"]'",
            )
            _ensure_column(conn, "environment_projects", "candidate_ref", "TEXT")
            _ensure_column(conn, "environment_projects", "candidate_commit", "TEXT")
            _ensure_column(conn, "environment_projects", "candidate_event_id", "INTEGER")
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_environment_projects_environment_name
                ON environment_projects(environment, name)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS webhook_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    provider TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    delivery_id TEXT,
                    repository TEXT,
                    ref TEXT,
                    ref_type TEXT,
                    ref_name TEXT,
                    commit_hash TEXT,
                    matched_projects_json TEXT NOT NULL DEFAULT '[]',
                    action TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_webhook_events_created
                ON webhook_events(id)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS project_components (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    mode TEXT NOT NULL DEFAULT 'compose',
                    compose_service TEXT,
                    build_context TEXT,
                    dockerfile TEXT,
                    image TEXT,
                    command TEXT,
                    port INTEGER,
                    env_vars_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(project_id, name),
                    FOREIGN KEY(project_id) REFERENCES environment_projects(id) ON DELETE CASCADE
                )
                """
            )
            _ensure_column(conn, "project_components", "shared_env_keys_json", "TEXT")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS project_endpoints (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    component TEXT NOT NULL,
                    port INTEGER NOT NULL,
                    host TEXT,
                    subdomain TEXT,
                    path_prefix TEXT,
                    auth TEXT NOT NULL DEFAULT 'none',
                    middlewares_json TEXT NOT NULL DEFAULT '[]',
                    healthcheck_path TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(project_id, name),
                    FOREIGN KEY(project_id) REFERENCES environment_projects(id) ON DELETE CASCADE,
                    FOREIGN KEY(project_id, component) REFERENCES project_components(project_id, name) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS project_dependencies (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    type TEXT NOT NULL,
                    target TEXT NOT NULL,
                    outputs_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(project_id, name),
                    FOREIGN KEY(project_id) REFERENCES environment_projects(id) ON DELETE CASCADE
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS environment_resources (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    environment TEXT NOT NULL,
                    name TEXT NOT NULL,
                    type TEXT NOT NULL,
                    config_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(environment, name),
                    FOREIGN KEY(environment) REFERENCES environment_profiles(name) ON DELETE RESTRICT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS project_resource_bindings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    resource_name TEXT NOT NULL,
                    component TEXT,
                    config_json TEXT NOT NULL DEFAULT '{}',
                    outputs_json TEXT NOT NULL DEFAULT '{}',
                    mounts_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(project_id, name),
                    FOREIGN KEY(project_id) REFERENCES environment_projects(id) ON DELETE CASCADE,
                    FOREIGN KEY(project_id, component) REFERENCES project_components(project_id, name) ON DELETE CASCADE
                )
                """
            )


            conn.execute(
                """CREATE TABLE IF NOT EXISTS checkpoint_client_changes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    binding_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    changed_at TEXT NOT NULL,
                    before_json TEXT NOT NULL,
                    after_json TEXT NOT NULL
                )"""
            )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _ensure_environment_profile(conn: sqlite3.Connection, name: str, url_prefix: str, now: str) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO environment_profiles(
            name, url_prefix, deploy_mode, deploy_source, deploy_pattern,
            deploy_pattern_type, created_at, updated_at
        )
        VALUES (?, ?, 'manual', NULL, NULL, NULL, ?, ?)
        """,
        (name, url_prefix, now, now),
    )


def _environment_record(row) -> EnvironmentRecord:
    return EnvironmentRecord(
        id=row[0],
        service_id=row[1],
        name=row[2],
        subdomain=row[3],
        url_prefix=row[4] or "",
        deploy_mode=row[5] or "manual",
        deploy_source=row[6],
        deploy_pattern=row[7],
        deploy_pattern_type=row[8],
        env_vars=json.loads(row[9] or "{}"),
        current_version=row[10],
        current_ref=row[11],
        current_commit=row[12],
        last_deployment_id=row[13],
        created_at=row[14],
        updated_at=row[15],
    )


def _environment_project_record(row) -> EnvironmentProjectRecord:
    return EnvironmentProjectRecord(
        id=row[0],
        environment=row[1],
        name=row[2],
        source_type=row[3],
        source_url=row[4],
        source_path=row[5],
        default_ref=row[6],
        compose_files=tuple(json.loads(row[7] or '["docker-compose.yml"]')),
        deploy_mode=row[8] or "manual",
        deploy_source=row[9],
        deploy_pattern=row[10],
        deploy_pattern_type=row[11],
        env_vars=json.loads(row[12] or "{}"),
        current_version=row[13],
        current_ref=row[14],
        current_commit=row[15],
        last_deployment_id=row[16],
        candidate_ref=row[17],
        candidate_commit=row[18],
        candidate_event_id=row[19],
        created_at=row[20],
        updated_at=row[21],
    )


def _runtime_status_record(row) -> RuntimeStatusRecord:
    containers = json.loads(row[5] or "[]")
    if not isinstance(containers, list):
        containers = []
    return RuntimeStatusRecord(
        id=row[0],
        environment=row[1],
        project=row[2],
        state=row[3],
        health=row[4],
        containers=tuple(item for item in containers if isinstance(item, dict)),
        raw=row[6] or "",
        error=row[7],
        checked_at=row[8],
    )


def _project_component_record(row) -> ProjectComponentRecord:
    shared = json.loads(row[13]) if row[13] is not None else None
    return ProjectComponentRecord(
        id=row[0],
        project_id=row[1],
        name=row[2],
        mode=row[3],
        compose_service=row[4],
        build_context=row[5],
        dockerfile=row[6],
        image=row[7],
        command=row[8],
        port=row[9],
        env_vars=json.loads(row[10] or "{}"),
        created_at=row[11],
        updated_at=row[12],
        shared_env_keys=None if shared is None else tuple(shared),
    )


def _project_endpoint_record(row) -> ProjectEndpointRecord:
    return ProjectEndpointRecord(
        id=row[0],
        project_id=row[1],
        name=row[2],
        component=row[3],
        port=row[4],
        host=row[5],
        subdomain=row[6],
        path_prefix=row[7],
        auth=row[8],
        middlewares=tuple(json.loads(row[9] or "[]")),
        healthcheck_path=row[10],
        created_at=row[11],
        updated_at=row[12],
    )


def _project_dependency_record(row) -> ProjectDependencyRecord:
    return ProjectDependencyRecord(
        id=row[0],
        project_id=row[1],
        name=row[2],
        type=row[3],
        target=row[4],
        outputs=json.loads(row[5] or "{}"),
        created_at=row[6],
        updated_at=row[7],
    )


def _environment_resource_record(row) -> EnvironmentResourceRecord:
    return EnvironmentResourceRecord(
        id=row[0],
        environment=row[1],
        name=row[2],
        type=row[3],
        config=json.loads(row[4] or "{}"),
        status=row[5],
        created_at=row[6],
        updated_at=row[7],
    )


def _project_resource_binding_record(row) -> ProjectResourceBindingRecord:
    mounts = json.loads(row[9] or "[]")
    if not isinstance(mounts, list):
        mounts = []
    return ProjectResourceBindingRecord(
        id=row[0],
        project_id=row[1],
        environment=row[2],
        project=row[3],
        name=row[4],
        resource_name=row[5],
        component=row[6],
        config=json.loads(row[7] or "{}"),
        outputs=json.loads(row[8] or "{}"),
        mounts=tuple(item for item in mounts if isinstance(item, dict)),
        status=row[10],
        created_at=row[11],
        updated_at=row[12],
    )


def _webhook_event_record(row) -> WebhookEventRecord:
    return WebhookEventRecord(
        id=row[0],
        provider=row[1],
        event_type=row[2],
        delivery_id=row[3],
        repository=row[4],
        ref=row[5],
        ref_type=row[6],
        ref_name=row[7],
        commit_hash=row[8],
        matched_projects=tuple(json.loads(row[9] or "[]")),
        action=row[10],
        status=row[11],
        payload=json.loads(row[12] or "{}"),
        created_at=row[13],
    )


def _default_url_prefix(environment: str) -> str:
    return "" if environment == "prod" else environment


def _job_record(row) -> JobRecord:
    return JobRecord(
        id=row[0],
        service=row[1],
        environment=row[2],
        action=row[3],
        status=row[4],
        ref=row[5],
        version=row[6],
        dry_run=bool(row[7]),
        deployment_id=row[8],
        created_at=row[9],
        started_at=row[10],
        finished_at=row[11],
        log=row[12],
        error=row[13],
    )
