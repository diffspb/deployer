# Home PaaS Deployer

Small control plane for a personal Docker Compose based PaaS.

The deployer intentionally does not replace the runtime stack. It formalizes the existing platform contract:

- Docker Compose runs applications.
- Traefik terminates TLS and routes traffic.
- oauth2-proxy protects private UIs.
- Dozzle and Netdata keep application logs and host metrics out of the deployer.

## Development

Use the local virtual environment directly. Do not rely on shell activation.

```bash
make install
make test
make coverage
make api
```

Useful local checks:

```bash
make validate-samples
make render-tasktrack
make render-cpucol
```

Reset local/test deployer state:

```bash
make reset-dev
make reset-test
```

`reset-dev` removes `DEV_STATE_DB` and `DEV_RUNTIME_DIR`, defaulting to `.deployer/state.db` and `.deployer/runtime`.
`reset-test` removes `/tmp/deployer-state.sqlite3` and `/tmp/deployer-runtime`.

## MVP Scope

Current implementation includes the deployer engine and the first catalog/UI iteration:

- `deployer.yml` manifest validation.
- Traefik override generation.
- SQLite deployment history.
- Per-project deployment lock.
- Command logging.
- Optional healthcheck.
- CLI suitable for later reuse by FastAPI UI.
- Environment-aware deployment with operator-defined environment profiles.
- Stop, down, restart, status, and logs commands.
- Service catalog with `git` and `local` sources.
- Managed runtime layout under `/var/lib/deployer/services/<name>/`.
- Environment variable storage and generated env files.
- FastAPI JSON API and Web UI.
- Global environment profiles with explicitly attached services.

This catalog model is now considered an intermediate implementation, not the target
architecture. The next refactor moves to:

```text
Environment -> Project -> Components -> Endpoints / Resource Bindings
```

In the target model, projects are added directly inside environments. There is no global
deployable service that later gets attached to `dev`, `stage`, or `prod`. If the same
repository should run in two environments, it is added twice, for example
`dev/tasktrack` and `prod/tasktrack`.

Implemented environment-project configuration commands:

```bash
deployer environments add dev --url-prefix dev
deployer projects add dev myapp --git-url <url>
deployer components add dev myapp backend --build-context backend --dockerfile Dockerfile --port 8000
deployer endpoints add dev myapp web backend --port 8000 --subdomain myapp --auth sso --health-path /health
deployer resources add dev postgres-main --type postgres --config host=postgres --config port=5432 --config container=postgres
deployer bindings add dev myapp app-db --resource postgres-main --component backend
deployer bindings plan dev myapp app-db
deployer bindings apply dev myapp app-db
deployer projects env-set dev myapp KEY=value
deployer projects show dev myapp
```

`deployer.yml` is not required for environment projects. Runtime configuration is stored in deployer state:
source, compose files, components, endpoints, resource binding outputs, and env variables. Existing compose-based
repositories use `--compose-file` or the default `docker-compose.yml`; Dockerfile/image-only projects can use
`--no-compose-file` and generated component definitions.

Implemented environment-project runtime commands:

```bash
deployer deploy dev myapp --ref dev
deployer status dev myapp
deployer stop dev myapp
deployer down dev myapp
deployer restart dev myapp
deployer logs dev myapp --tail 200
```

`stop` keeps containers stopped. Use `down` when containers should be removed.

Implemented environment-project API:

```text
GET/POST /api/environments/{environment}/projects
GET/DELETE /api/environments/{environment}/projects/{project}
POST /api/environments/{environment}/projects/{project}/components
PATCH/DELETE /api/environments/{environment}/projects/{project}/components/{component}
POST /api/environments/{environment}/projects/{project}/endpoints
PATCH/DELETE /api/environments/{environment}/projects/{project}/endpoints/{endpoint}
POST /api/environments/{environment}/projects/{project}/dependencies
PATCH/DELETE /api/environments/{environment}/projects/{project}/dependencies/{dependency}
POST /api/environments/{environment}/projects/{project}/deploy
GET  /api/environments/{environment}/projects/{project}/status
GET  /api/environments/{environment}/projects/{project}/logs
GET  /api/version
POST /api/webhooks/github
GET  /api/webhook-events
```

GitHub webhooks support `push` events. If `DEPLOYER_WEBHOOK_SECRET` is set, requests must include a valid
`X-Hub-Signature-256` HMAC signature. `webhook_auto` projects schedule a deploy; `webhook_gated` projects store
the matching ref/commit as a deploy candidate.

Web UI:

```bash
make api
```

Open `http://127.0.0.1:8000/`. The UI uses the environment-project API: open an environment, add projects to
it, configure components, endpoints, dependencies, env variables, deploy policy, jobs, logs, webhook events,
and gated deploy candidates in that environment context.

Endpoint configuration in the UI includes an optional health path, for example `/health`. Job output is opened
from the Jobs page or project Recent Jobs table and shows source checkout metadata, generated override path,
the Docker Compose command, and captured command output.
The UI also shows backend/frontend version metadata, Docker image build commit/date, and serves frontend assets
with a version query string. Use `make docker-build` instead of a raw `docker build` if you want build metadata
to include the current git commit and UTC build time.

## Project HTTPS Readiness

Set `Healthcheck path` on each required endpoint. After Compose starts a project,
Deployer checks all configured paths over HTTPS. Each must return HTTP 200 without
a redirect or login. The shared wait budget is 90 seconds, with a five-second
retry interval. Endpoints without a health path are skipped. A failed check
marks the job failed and leaves the previous successful deployment ID intact.
Containers remain available for diagnosis.

Use **Check readiness** on the project page or run
`deployer check-readiness dev checkpoint` to repeat these checks without
recreating containers. A dry run does not update the project's deployed version.

### Проверка издателя Checkpoint из приложения

Запустите `deployer check-checkpoint-issuer dev checkpoint probe https://checkpoint.dev.busypage.ru/o`.
Укажите доверенный issuer из конфигурации оператора. Команда выполняет
проверку Discovery и JWKS в уже запущенном компоненте с Python. Она проверяет
TLS, точное совпадение issuer, адреса профиля Checkpoint и наличие ключа RS256.
Данные регистрации клиента не используются. Редиректы не выполняются.
Проверка не пересоздаёт контейнер, не проверяет вход и не обновляет статус
поставки.

## Component Environment

The project env file remains available for Compose interpolation. New catalog
components receive no shared keys by default. In **Components → Edit**, select
the keys needed by that component. Existing components keep legacy inheritance
after migration. Use **Preview** to compare key names and switch explicitly.

`deployer components env-scope dev checkpoint probe --inherit-env CP_ORIGIN`
replaces the allowlist. Omit the option for an empty list. Use
`--inherit-all-env` to restore legacy behavior.

Before deploying an explicitly scoped component, Deployer checks the merged
Compose environment for unassigned managed key names. An arbitrary Compose
repository can still use other names, files and mounts. The allowlist is not a
security sandbox or a replacement for reviewing the source Compose.

### File Secret References

Create an environment resource of type `file-secret` with config
`{"reference":"probe-client.json"}`. Bind it to one component with config
`{"target":"/run/secrets/client.json"}`. Leave outputs and mounts empty.
Provision the file separately at
`/etc/deployer/file-secrets/<environment>/<project>/probe-client.json`.
The deployment host and the Deployer runtime must see the same absolute path.
On a containerized Deployer, mount `/etc/deployer/file-secrets` read-only there.
Grant the consuming container user read access to the individual file.

The generated bind is read-only and refuses to create a missing source. The
plan exposes the reference and destination. Treat repository Compose files as
trusted deployment inputs. The checks do not isolate arbitrary container code.

During deploy, Deployer rejects equivalent simple `Host` and optional
`PathPrefix` rules in the source Compose and catalog. It also rejects reuse
of a generated router name. A host-wide route and a narrower path can coexist.

### Привязка клиента Checkpoint

Создайте ресурс `checkpoint-client` с конфигурацией
`{"reference":"client-v1.json"}`. Файл готовит оператор из существующей
регистрации в формате Checkpoint Probe. Вместе с секретом нужны поля
`client`, `issuer`, `origin`, `audience`, `editors` и `service`.
Путь и права файла задаются так же, как для `file-secret`.

В привязке укажите компонент и конфигурацию ниже. Поля `outputs` и
`mounts` оставьте пустыми.

```json
{
  "target": "/run/secrets/client.json",
  "endpoint": "probe",
  "client_id": "checkpoint-test-web",
  "issuer": "https://checkpoint.dev.busypage.ru/o",
  "redirect_uri": "https://checkpoint-test.dev.busypage.ru/callback/"
}
```

Маршрут должен принадлежать этому компоненту, обслуживать весь хост и иметь
`auth: none`. Deployer сверяет адрес возврата и содержимое подготовленного
файла до пересоздания контейнеров, монтирует файл только на чтение и выставляет
`PROBE_CONFIG`. Затем проверяет Discovery и JWKS из запущенного компонента.
Фактический вход проверяется отдельно.

Для смены регистрации подготовьте вторую регистрацию в Checkpoint и отдельный
версионированный файл, сохранив предыдущую пару. Команда
`deployer bindings checkpoint-rotate dev checkpoint probe-oidc CLIENT_ID client-v2.json`
показывает план. Повторите её с `--apply-version` и значением `version` из
плана, затем отдельно запустите деплой и проверьте вход.

`deployer bindings checkpoint-history dev checkpoint probe-oidc` показывает
журнал с пользователем ОС, идентификаторами клиентов и именами файлов.
Для возврата используйте `deployer bindings checkpoint-rollback dev checkpoint probe-oidc CHANGE_ID`
с ID последнего изменения. Просмотрите план, примените его с `--apply-version`
и повторите деплой. Регистрации создаются и отключаются в Checkpoint.

## Agent Deployments

Each agent token allows deploying the configured ref of one existing project in
`dev` and reading its job history. Operators register projects, configure their
components, endpoints and resources, and approve production releases. Use this
workflow with trusted repositories and developers. Dev and prod share the Docker daemon.

On the server, keep `agent-tokens.json` next to the Deployer SQLite database
(`/var/lib/deployer/agent-tokens.json` in the standard setup). The JSON object
maps lowercase SHA-256 token digests to dev project names. Generate a separate
random token with 32 bytes of entropy per service and give it to the agent as
`DEPLOYER_AGENT_TOKEN` through its runtime secret store. Keep the registry
operator-managed and update it by atomic replacement. Deployer reads it on each
request, so removing an entry revokes access without a restart. The legacy
single-project environment variables still grant access until removed and Deployer
is recreated.

Register each service separately in the existing `dev` and `prod` environments.
Use a Git source for automatic delivery of changes. Atlas currently uses a local
source on the VPS and needs a Git URL and dev ref for this workflow. Configure
separate credentials, callback URLs and persistent data for each environment.
For apps with their own sign-in, set endpoint auth to `none`.

Give the agent the Deployer base URL and the expected public health URL, along
with these steps:

1. Push the change to the project's configured ref. If a webhook already starts
   the deploy, use its job and skip submitting a second one.
2. Send `POST /api/agent/v1/deploy` with `Authorization: Bearer <token>` and
   record the returned job ID. Use the same header on all agent API requests.
3. Use `GET /api/agent/v1/jobs` to find webhook jobs. Poll
   `GET /api/agent/v1/jobs/{id}` until `success` or `failed`. Use the job log
   to check the fetched commit and diagnose any failure.
4. Verify the public health endpoint and the relevant app behavior. Report the
   job ID and commit. Keep credentials and complete job logs out of the report.
5. For production, submit the verified commit SHA for approval. The operator
   deploys that SHA in the prod project and verifies its live version and health.

## Server Runbook

Deployer is built from this repository on the server and started from the infrastructure repository.

Stop deployer:

```bash
cd ~/simple_infra
make deployer-down
```

Start deployer:

```bash
cd ~/simple_infra
make deployer-up
```

Rebuild deployer after `git pull` in `~/paas_deployer`:

```bash
cd ~/paas_deployer
make docker-build
cd ~/simple_infra
make deployer-down
make deployer-up
```

If compose/env configuration changed, re-render deployer config before start:

```bash
cd ~/simple_infra
make deployer-config
make deployer-down
make deployer-up
```

Typical full update sequence on the server:

```bash
cd ~/paas_deployer
git pull
make docker-build
cd ~/simple_infra
make deployer-config
make deployer-down
make deployer-up
```

See:

- [Platform Contract](docs/platform-contract.md)
- [Architecture](docs/architecture.md)
- [API](docs/api.md)
- [Tasks](docs/tasks.md)
- [Project Template](docs/project-template.md)
