# UI API Contract

This document freezes the backend API surface used by the rebuilt Web UI. New UI
code should use environment/project endpoints only and must not use legacy
service/runtime-target routes.

## Global

- `GET /api/version`
- `GET /api/environments`
- `GET /api/jobs?limit=100`
- `GET /api/jobs/{job_id}`
- `GET /api/webhook-events?limit=50`

## Environment Pages

- `GET /api/environments/{environment}/projects`
- `GET /api/environments/{environment}/resources`
- `POST /api/environments`
- `PATCH /api/environments/{environment}`
- `DELETE /api/environments/{environment}`
- `POST /api/environments/{environment}/resources`

The UI treats environments as top-level containers. Projects are listed only
inside their owning environment.

## Project Pages

- `GET /api/environments/{environment}/projects/{project}`
- `PATCH /api/environments/{environment}/projects/{project}`
- `POST /api/environments/{environment}/projects`
- `DELETE /api/environments/{environment}/projects/{project}`
- `GET /api/environments/{environment}/projects/{project}/preview`

Project detail payload is the canonical source for components, endpoints,
environment variables, resource bindings, deployment policy, candidate ref, and
runtime status snapshots.

## Project Configuration

- `POST /api/environments/{environment}/projects/{project}/components`
- `PATCH /api/environments/{environment}/projects/{project}/components/{component}`
- `DELETE /api/environments/{environment}/projects/{project}/components/{component}`
- `POST /api/environments/{environment}/projects/{project}/endpoints`
- `PATCH /api/environments/{environment}/projects/{project}/endpoints/{endpoint}`
- `DELETE /api/environments/{environment}/projects/{project}/endpoints/{endpoint}`
- `GET /api/environments/{environment}/projects/{project}/env`
- `POST /api/environments/{environment}/projects/{project}/env`
- `DELETE /api/environments/{environment}/projects/{project}/env/{key}`
- `POST /api/environments/{environment}/projects/{project}/resource-bindings`
- `GET /api/environments/{environment}/projects/{project}/resource-bindings/{binding}/plan`
- `POST /api/environments/{environment}/projects/{project}/resource-bindings/{binding}/apply`

Configuration create/edit flows must be rendered as modals, drawers, or
wizards. Primary pages must not contain inline add forms.

## Runtime Actions

- `POST /api/environments/{environment}/projects/{project}/deploy`
- `POST /api/environments/{environment}/projects/{project}/deploy-candidate`
- `POST /api/environments/{environment}/projects/{project}/restart`
- `POST /api/environments/{environment}/projects/{project}/stop`
- `POST /api/environments/{environment}/projects/{project}/down`
- `GET /api/environments/{environment}/projects/{project}/status`
- `GET /api/environments/{environment}/projects/{project}/logs`

Runtime actions create jobs and return job payloads. The UI should navigate to
the job output page after scheduling a runtime action.

## Missing For Full Wizard

The add-project wizard needs repository inspection support before it can become
fully automatic:

- fetch or prepare the source before final project creation;
- inspect compose files, Dockerfiles, `.env` examples, package manifests, common
  component directories, exposed ports, and healthcheck hints;
- return suggestions that the operator can accept, edit, or ignore.

Until this endpoint exists, the new UI shows the intended wizard shell but does
not guess project structure in frontend code.
