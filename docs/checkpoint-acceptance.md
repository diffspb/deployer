# Checkpoint acceptance

Source: [Checkpoint specification, revision 1](https://atlas.dev.busypage.ru/checkpoint/141/?revision=363e40aa-8db5-407c-a5b8-bf29d84e0132).

## Prepare an independent copy

1. Use a separate catalog project and a matching Compose project name. Choose
   distinct HTTPS hosts for the issuer and probe. Replace the original hosts in
   `CP_ORIGIN`, `CP_PROBE_ORIGIN`, health probes, and the OIDC callback. Verify
   DNS, TLS, and the exact callback path including its trailing slash.
2. Allocate isolated `pgdata`, `state`, `ipc`, and `probe-config` volumes.
   Create a test registration for the copy, then keep it throughout the trial.
   Keep the existing writer of `probe-config` and the read-only mount on probe.
3. Keep the private DB network and disconnected worker from source Compose.
   Register `app` and `probe` as components. Scope `app` to the required
   values and leave the shared env list empty on `probe`. Remove the source
   probe router and its matching Traefik service labels in the same change.
   Add the probe endpoint in the catalog with port 8000, auth `none`,
   `secure-headers@file`, and health path `/health`.

## Record Part A

| Test | Procedure | Evidence |
|---|---|---|
| AT-01 | Inspect both services and their networks after adding a new unassigned marker. | Record key names, network names and mount destinations. The marker and DB password must be absent from probe. Probe must not mount state or join the private DB network. |
| AT-02 | Try a missing required value, ambiguous key and unassigned managed key. | Failed preflight, unchanged running container IDs, and no marker value in output. Validate file references with a synthetic file. |
| AT-03 | Start with legacy inheritance, switch to selected keys and revert. | Compare the name-only env plan and record successful rollback. |
| AT-04 | First keep the manual probe router, then remove it and repeat. | Initial deployment rejected before recreation. Both intended hosts and the existing narrow health route work after removing the duplicate. |
| AT-05 | On the copy, delay probe health, then simulate a redirect, certificate failure and persistent unavailability. | A short delay recovers. Sustained errors fail the deploy and preserve the previous successful deployment ID. The separate readiness check leaves container IDs unchanged. |
| AT-09 | Use test accounts to complete login, try an action before and after role assignment, then remove the final grant and initiate a fresh login. | Record status codes, test identities using aliases, and verification of denial after revocation. Keep credentials and session material out of the report. |

Record the source and Deployer commits, environment, date, job IDs and any
deviations. Preserve the copy's registration and volumes between attempts.
Do not run fault injection against the working Checkpoint deployment.

## Current evidence

Automated tests cover preflight route collisions and read-only file references.
A local Docker Compose config smoke test confirms that the collision fails
and that the generated file binding passes. The live independent copy and
browser-based acceptance remain to be run.
