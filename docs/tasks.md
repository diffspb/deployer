# Tasks

## Phase 1: Contract and Engine

- [x] Write platform contract.
- [x] Write deployer architecture.
- [x] Replace `scripts/new-app.sh` direction with a project template and agent prompt.
- [x] Scaffold Python project with venv-compatible Makefile.
- [x] Implement `deployer.yml` parser and validator.
- [x] Implement Traefik override generator.
- [x] Implement SQLite deployment history.
- [x] Implement deployment engine with per-project lock.
- [x] Implement CLI commands.
- [x] Add unit tests for parser, override generator, state, and engine dry-run behavior.
- [x] Validate local sample projects: `tasktrack_project` and `test_proj`.
- [x] Review test coverage and architecture after MVP.

## Phase 1 Follow-Up

- [ ] Add DB-level project lock before running deployer as a long-lived service.
- [ ] Add rollback command based on previous successful deployment record.
- [x] Add git source support with `git ls-remote`, clone, fetch, checkout.
- [ ] Add real Docker Compose integration test gated by an explicit make target.
- [ ] Decide whether manifests live inside each project or in deployer-managed catalog.

## Core v2

- [x] Use environment-specific override files: `.deployer/prod.override.yml`, `.deployer/dev.override.yml`
- [x] Track deployment history by project and environment
- [x] Add `stop` command
- [x] Add `status` command
- [x] Add `logs` command
- [ ] Move default state DB to `/var/lib/deployer/state.db` in packaged service usage
- [x] Run CLI from inside the deployer container through Docker socket proxy

## Service Catalog v1

- [x] Document target service/source/environment model in `docs/service-catalog-plan.md`
- [x] Add `services` table
- [x] Add `environments` table
- [x] Add managed runtime layout under `/var/lib/deployer/services/<name>/`
- [x] Add git source support: clone, fetch, refs, checkout
- [x] Add local source support as debug/admin mode
- [x] Add environment variable storage
- [x] Render env files to managed workspace
- [x] Change primary CLI workflow to service names for deploy/stop/status
- [x] Keep path-based commands for development/debug use
- [x] Add `restart` command
- [x] Add `logs` command
- [x] Split `stop` and `down` command semantics
- [x] Add service-based history output enriched with current ref/commit
- [x] Add conflict-safe duplicate service handling with clearer errors
- [x] Add integration tests for git source using a real local bare repository
- [x] Add Makefile reset targets for local/test state

## Environment Projects Refactor

- [x] Replace the future plan with an environment-first model: `Environment -> Project -> Components`.
- [x] Document that source repositories should not require deployer-specific files.
- [x] Document multi-container project support: frontend, backend, workers, and internal components.
- [x] Document dependency/resource binding direction.
- [ ] Replace current SQLite schema without compatibility migrations.
- [ ] Remove global services as deployable/operator objects.
- [x] Add environment-scoped `projects` table.
- [x] Add `components` table for compose services, generated builds, and image-based containers.
- [x] Add `endpoints` table for Traefik-exposed component routes.
- [x] Add initial `dependencies` table for resource bindings.
- [x] Support jobs and deployments for environment-project runtime actions.
- [x] Add environment project catalog operations alongside the old service catalog.
- [x] Add CLI commands for environment-scoped projects, components, endpoints, dependencies, and project env.
- [ ] Replace service catalog layer with environment project catalog operations in CLI/API/UI.
- [x] Add API routes for environment-project CRUD, config, preview, and runtime actions.
- [x] Refactor engine to deploy a resolved project spec instead of requiring repository-local `deployer.yml`.
- [x] Support compose overlay mode for existing compose files.
- [x] Support generated compose mode from component definitions.
- [x] Generate Traefik labels for multiple public endpoints.
- [x] Add `environment + project` runtime command form.
- [ ] Replace old runtime CLI commands with `environment + project` commands everywhere.
- [ ] Remove `runtime-targets` CLI commands.
- [x] Fix CLI defaults so packaged service commands do not require `--state-db` or `--runtime-dir`.
- [x] Add `/api/environments/{environment}/projects/{project}` routes.
- [ ] Remove old service/runtime-target API routes after UI migration.
- [x] Rebuild UI around environment pages and environment project pages.
- [ ] Remove attach/detach flows from API after compatibility window.
- [x] Add GitHub webhook ingestion for environment project deploy policies.
- [x] Implement `webhook_auto` for one configured environment project.
- [x] Implement `webhook_gated` candidate storage and deploy.
- [x] Add extensible environment resource and project resource binding foundation.
- [x] Implement initial Postgres binding env generation using one server with separate databases/users.
- [x] Render resource binding volume mounts into generated compose overrides.
- [x] Replace compatibility dependency UI with resource-first UI flows.
- [x] Add real Postgres provider provisioning for database/user/password creation.
- [ ] Add Docker volume provider lifecycle management.
- [x] Add resource binding preview that clearly shows generated env vars and mounts before deploy.

## Resource Providers

- [x] Define environment resources as environment-owned objects.
- [x] Define project resource bindings as project/component attachments.
- [x] Support binding outputs as managed env vars.
- [x] Support binding mounts as generated compose volumes.
- [x] Add initial Postgres `DATABASE_URL` generation from resource and binding config.
- [ ] Tech debt: move resource secrets out of plain JSON config; postponed intentionally until provider/resource model is stable.
- [x] Add Postgres provider plan/apply flow: create database, create user, grant privileges, store generated output.
- [x] Add Postgres idempotency checks for existing database/user.
- [ ] Add Postgres rotation story for generated passwords.
- [x] Add Docker volume provider plan/apply flow: create named volume, bind to component, protect from deletion.
- [ ] Add explicit destructive confirmation model for resource deletion.
- [x] Add provider-level tests with fake adapters before touching real services.

## Phase 2: Runtime Hardening

- [ ] Add Docker socket proxy compose service for deployer.
- [ ] Package deployer as a Docker service behind Traefik and oauth2-proxy.
- [ ] Add deployment log streaming endpoint.
- [x] Add webhook endpoint with HMAC validation.
- [ ] Tech debt: add encrypted secret storage or secret refs for generated provider passwords and operator-provided credentials.

## Phase 3: UI

- [x] Add minimal FastAPI API around the engine.
- [x] Document API contract in `docs/api.md`.
- [x] Add API job model for deploy/stop/down/restart polling.
- [x] Add project list screen.
- [x] Add deployment history screen.
- [x] Add deploy action and log viewer.
- [x] Redesign UI around explicit runtime targets.
- [x] Replace service cards with an environment-first service table/list.
- [x] Add `RuntimeCard(service, environment)` with scoped Deploy/Restart/Stop/Down/Logs/Env/History actions.
- [x] Remove mixed service-level runtime actions from the UI.
- [x] Replace deploy prompt with runtime-scoped deploy modal.
- [x] Make env editor scoped to one runtime target and remove the global env selector.
- [x] Add global Jobs page with service/environment filters.
- [x] Add override preview and validation errors.
- [x] Add persistent UI filters/search and better empty/error states.
- [x] Stop auto-creating `prod/dev` runtime targets for every new service.
- [x] Add environment-first UI navigation and attach flow.
- [x] Add endpoint `health_path` field to the Web UI endpoint form.
- [x] Add edit/delete actions for project endpoints in the Web UI.
- [x] Add edit/delete actions for project components in the Web UI.
- [x] Add edit/delete actions for project dependencies in the Web UI.
- [x] Add deployer build/version metadata for backend and frontend.
- [x] Expose backend and frontend versions through the API.
- [x] Show backend/frontend versions in the Web UI header or system panel.
- [x] Add frontend asset cache-busting so updated UI is visible after deploy.
- [x] Add cached runtime status snapshots updated by explicit status checks and successful runtime actions.
- [x] Remove red failure styling from never-checked/unknown runtime status.
- [x] Show resource bindings on the project configuration page.
- [x] Add environment resource management UI.
- [x] Add resource binding preview that clearly shows generated env vars and mounts before deploy.
- [x] Hide legacy dependency creation from the main UI and mark dependencies as compatibility-only.
- [ ] Replace prompt/basic forms for resource bindings with a guided resource binding wizard.
- [ ] Replace manual status refresh with an event-driven status mechanism.
- [ ] Add mobile navigation for small screens.

## Near-Term Plan

1. Verify resource bindings on the server with `paas-test-app`.
2. Verify managed Postgres provider on the server with a disposable project database.
3. Verify Docker volume provider on the server with a disposable mounted volume.
4. Replace prompt/basic forms for resource bindings with a guided wizard.
5. Remove compatibility `dependencies` API/CLI after resource bindings fully cover existing workflows.
6. Return to secret storage before using provider-generated credentials for production data.

## Runtime Targets v2

- [x] Superseded by `Environment Projects Refactor`; see `docs/runtime-targets-v2-roadmap.md`.
- [x] Replace fixed `prod/dev` environment model with dynamic runtime targets loaded from state.
- [x] Add CRUD operations for runtime targets: create, delete, and list per service.
- [x] Add global environment profile CRUD for reusable environment definitions.
- [x] Add per-profile `url_prefix` instead of hardcoded `prod/dev` host logic.
- [x] Add per-profile deploy policy fields: `deploy_mode`, `deploy_source`, `deploy_pattern`, `deploy_pattern_type`.
- [x] Add per-project candidate fields for gated webhook deployments.
- [x] Generalize CLI, API, catalog, state, tests, and UI to support any number of arbitrary runtime target names.
- [x] Add GitHub webhook ingestion with HMAC validation and event audit log.
- [x] Implement webhook rule matching for branch-based deployments.
- [x] Implement webhook rule matching for tag-based deployments.
- [x] Implement `webhook_auto` mode: matching event deploys immediately.
- [x] Implement `webhook_gated` mode: matching event updates candidate without deploying.
- [x] Add UI for project deploy mode and trigger configuration.
- [x] Add UI for candidate inspection and `Deploy Candidate`.
- [ ] Add sample target setup as an example, not as a fixed environment set:
  - `dev` auto by branch push
  - `stage` auto by tag regex
  - `prod` gated by release tag regex

## Architecture Review Checklist

- [ ] UI does not duplicate deployment logic.
- [ ] Engine does not depend on FastAPI.
- [ ] Generated files are isolated under `.deployer/` for path mode and `/var/lib/deployer/services/<name>/` for catalog mode.
- [ ] Source compose files are not modified.
- [ ] Docker commands are not user-editable free text.
- [ ] Tests cover failure paths, not only happy paths.
- [ ] API runtime operations do not block UI requests.
- [x] UI does not use global status polling that resets active forms.
- [x] API exposes normalized runtime state instead of forcing the UI to parse raw compose JSON.
