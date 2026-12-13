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
- [x] Replace prompt/basic forms for resource bindings with a guided resource binding wizard.
- [ ] Replace manual status refresh with an event-driven status mechanism.
- [ ] Add mobile navigation for small screens.

## UI Rebuild From Prototype

Goal: replace the current accumulated Web UI with a new UI built from the
`design/prototype` direction. The rewrite is intentionally a replacement, not a
cosmetic refactor. The UI must keep the current backend API as the contract and
must not duplicate deployment logic in frontend code.

Design source:

- `design/prototype/Deployer.html` is the primary hi-fi reference.
- `design/prototype/app/*` contains the intended shell, project pages, job page,
  add-project wizard, fake data shape, and visual language.
- `design/prototype/Deployer Wireframes.html` is reference only; approach A
  (environment tree + detail panel) is the chosen direction.

Target information architecture:

- Global shell: top bar, breadcrumbs, version/build indicator, theme toggle,
  command/search entry point.
- Left rail: environments as primary groups; projects are children of exactly
  one environment.
- Environment page: environment settings, resources, projects, recent jobs, and
  health/status summary.
- Project page: overview plus tabs for components, endpoints, env vars, resource
  bindings, deploy policy/webhooks, deploy history/jobs, and render preview.
- Job page: pipeline steps, command/output stream, selected commit/ref, timings,
  and final status.
- Add project wizard: source fetch, repository inspection/autodetect, deploy
  mode, components, endpoints, resources/env, and preview before saving or
  deploying.

Interaction rules:

- Main pages must not contain inline create/edit forms with fields and an
  immediate `add` button. Lists and tables should show data and provide clear
  actions only.
- Create/edit flows must open a focused modal, drawer, or full wizard depending
  on complexity. Small edits can use a modal/drawer; multi-step setup must use a
  wizard.
- Forms must be cancellable without changing state and must not be reset by job
  updates or status refreshes.
- Destructive actions must use explicit confirmation dialogs.
- Add-project is always a wizard, not a single form.
- The wizard must be designed around future automatic project analysis: after
  source selection the deployer should fetch/prepare the repository, inspect
  key files, and use findings as suggestions that the operator can accept or
  override.
- Initial autodetect targets: compose files, Dockerfiles, common component
  directories, `.env`/`.env.example` files, exposed ports, package manifests,
  and obvious healthcheck hints.

Implementation phases:

1. [x] Freeze the current API contract used by the UI and list missing endpoints
   before changing frontend code.
2. [x] Replace frontend structure with a small modular vanilla JS application:
   shell/router, API client, state helpers, components, pages, and styles.
3. [x] Port the prototype visual system into production CSS: warm paper theme,
   same-color sidebar/page background, dark theme, dense tables, badges, job log,
   and responsive behavior.
4. [x] Implement read-only navigation first: environment list, environment detail,
   project overview, project tabs, job detail, and version panel.
5. [x] Implement safe runtime actions: deploy, deploy candidate, restart, stop,
   down, logs/job output, and explicit status refresh without background polling
   that resets forms.
6. [ ] Implement CRUD forms as guided drawers/modals instead of prompts: project,
   component, endpoint, env var, environment resource, resource binding, deploy
   policy, webhook settings.
   - [x] Component add/edit modal.
   - [x] Endpoint add/edit modal.
   - [x] Env var add/edit/delete modal.
   - [x] Project deploy policy modal.
   - [x] Environment resource create modal.
   - [x] Resource binding create/plan/apply wizard.
   - [x] Project create wizard, manual mode.
   - [ ] Environment resource edit/delete with destructive confirmations.
   - [ ] Resource binding edit/delete with destructive confirmations.
   - [ ] Webhook settings refinements.
7. [ ] Implement add-project wizard using the prototype flow: source, fetch,
   repository inspection suggestions, deploy policy, components, endpoints,
   resources/env, and render preview before final save/deploy.
   - [x] Manual source, deploy policy, components, endpoints, env, and create.
   - [ ] Source fetch and repository inspection suggestions.
   - [ ] Render preview before final save/deploy.
8. [ ] Remove or hide legacy compatibility UI paths: global services,
   runtime-targets, attach/detach, and dependency creation.
9. [ ] Add repository inspection API support if current endpoints cannot support
   the wizard without frontend-only guessing.
10. [ ] Add frontend tests for routing/state rendering and API client behavior;
   keep backend/API tests green.
11. [ ] Run an architecture review: UI only calls API, no Docker logic in UI,
    no hidden fixed `dev/prod` assumptions, no global polling, destructive
    actions require confirmation, and forms survive job/status updates.

Acceptance criteria:

- A project exists only under one environment in the UI; no Cartesian product of
  projects and environments is shown.
- All current tested backend features remain reachable from the new UI.
- New UI can manually deploy `paas-test-app`, show commit/ref/job output, and
  show endpoint/resource/env configuration.
- Webhook auto/gated configuration is visible and editable.
- Resource bindings use a guided flow with plan/apply/preview instead of raw
  prompt-style JSON entry.
- No primary page uses inline add/edit forms; create/edit operations happen in
  focused modals, drawers, or wizards.
- Add-project fetches or prepares the source before component configuration and
  shows repository-derived suggestions when inspection data is available.
- Frontend build/version metadata is visible after deploy, so stale UI is easy
  to detect.
- Manual verification checklist is documented before server rollout.

## UI Completion Roadmap

### Stage 1: Finish Manual UI Flows

Goal: make the UI comfortable for fully manual project setup without repository
autodetect.

- [x] New prototype-based shell and environment-first navigation.
- [x] Project component add/edit modal.
- [x] Project endpoint add/edit modal.
- [x] Project env var add/edit/delete modal.
- [x] Project deploy policy modal.
- [x] Environment resource create modal.
- [x] Resource binding create/plan/apply wizard.
- [x] Manual add-project wizard that creates project, components, endpoints, and env vars.
- [ ] Add real backend preview step to the add-project wizard before final save.
- [x] Replace project wizard CSV and env textareas with editable fields and defaults.
- [ ] Add UI smoke checklist for manual project creation, deploy, logs, preview, and resource binding plan/apply.

### Stage 2: Repository Inspection

Goal: add source preparation and suggestions without coupling the UI to repository
structure guessing.

- [ ] Add repository inspection API: prepare/fetch source into a temporary or managed inspection workspace.
- [ ] Detect compose files, Dockerfiles, common component directories, `.env`/`.env.example`, package manifests, exposed ports, and healthcheck hints.
- [ ] Return structured suggestions for components, endpoints, env vars, compose files, and deploy ref.
- [ ] Add tests for inspection against sample repositories: compose-only, Dockerfile-only, frontend/backend split, and env-example.
- [ ] Wire inspection results into add-project wizard as suggestions that can be accepted, edited, or ignored.
- [ ] Keep manual entry available when inspection fails or is skipped.

### Stage 3: Resource Lifecycle

Goal: make managed resources safer before they are used for important data.

- [ ] Add backend update/delete operations for environment resources.
- [ ] Add backend update/delete operations for project resource bindings.
- [ ] Define destructive confirmation model for resources, bindings, Docker volumes, databases, and generated users.
- [ ] Add UI edit/delete flows for environment resources and bindings using explicit confirmations.
- [ ] Add provider-specific warning copy: Postgres database/user deletion and Docker volume preservation are not the same operation.
- [ ] Return to secret refs/storage before treating generated Postgres credentials as production-safe.

### Stage 4: Webhook Operations

Goal: make webhook-driven deployment understandable and debuggable from UI.

- [ ] Add webhook diagnostics panel per project: last matching event, last ignored event, candidate, and why a rule matched or did not match.
- [ ] Show GitHub delivery id, ref, commit, action, and status in a project-scoped event table.
- [ ] Add copyable webhook URL and secret setup instructions without exposing the secret value.
- [ ] Add clearer UI for `manual`, `webhook_auto`, and `webhook_gated` policies.

### Stage 5: Legacy Cleanup And Quality

Goal: remove old concepts after the environment-first UI covers the workflows.

- [ ] Remove or hide legacy compatibility UI paths: global services, runtime-targets, attach/detach, and dependency creation.
- [ ] Remove old service/runtime-target API routes after CLI/API compatibility window.
- [ ] Remove compatibility `dependencies` API/CLI after resource bindings fully cover existing workflows.
- [ ] Add frontend tests for routing, API client behavior, modal submit payloads, and wizard state transitions.
- [ ] Add architecture review: UI only calls API, no Docker logic in UI, no fixed `dev/prod` assumptions, no global polling, destructive actions require confirmation, and forms survive job/status updates.
- [ ] Add mobile navigation for small screens.
- [ ] Replace manual status refresh with an event-driven status mechanism.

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

## Agent Deployment

- [x] Add a single-project dev token for deploy and job inspection, with API scope tests.
- [x] Support independent dev tokens for multiple projects with per-token revocation.
- [ ] Move Atlas from local deployment to a Git source after confirming repository and ref. Register the remaining projects in dev and prod.
- [ ] Define a safe provisioning API for agents on an isolated dev runtime.
- [ ] Support production release approval tied to an immutable commit.

## Checkpoint Integration

Source: [Checkpoint specification, revision 1](https://atlas.dev.busypage.ru/checkpoint/141/?revision=363e40aa-8db5-407c-a5b8-bf29d84e0132).

- [x] DP-06 baseline: require HTTP 200 with TLS validation and no redirects for every configured health path.
- [x] DP-07 baseline: record per-route results, preserve the last successful deployment ID, and recheck without recreation.
- [ ] Complete DP-06/07: configurable deadline/status/body, explicit source/applied/verified revisions, and diagnostics with those revisions.
- [x] DP-01/04: keep legacy inheritance on migration, default new components to explicit inputs, show key differences, and allow rollback.
- [x] DP-02 baseline: reject unassigned managed key names on scoped components in merged Compose before applying.
- [x] DP-03/05 baseline: component-scoped read-only file references and duplicate simple Host/PathPrefix checks within a project.
- [ ] Complete DP-02/03/05: redaction of legacy previews, plan sources for all inputs, and route ownership across projects.
- [ ] Run AT-01 through AT-05 and AT-09 on a copy of Checkpoint dev using [the acceptance procedure](checkpoint-acceptance.md). Preserve the copy's registration and volumes between attempts.
- [x] Базовая привязка DP-08/09: существующий клиент, компонент, маршрут и файловая ссылка. Проверка callback и файла до запуска.
- [x] Базовая проверка DP-10: команда CLI для Discovery и JWKS из контейнера; проверена на копии Checkpoint.
- [x] Подключить проверку DP-10 из контейнера к готовности деплоя с привязкой.
- [ ] DP-09/11: предпросмотр замены пары «Client ID и версия файла», применение, аудит и возврат к прежней регистрации.
- [ ] Провести приёмку поставки Б с заменой и возвратом регистрации на копии (AT-06–09).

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
