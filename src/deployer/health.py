from __future__ import annotations

from socket import timeout as SocketTimeout
from ssl import SSLError
from socket import gaierror
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen
from time import monotonic, sleep

from deployer.manifest import Healthcheck, Manifest
from deployer.override import route_host
from deployer.platform import DEFAULT_PLATFORM, Platform
from deployer.project_spec import ProjectSpec, project_route_host


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def project_health_targets(spec: ProjectSpec) -> list[tuple[str, str, str]]:
    targets = []
    for endpoint in spec.endpoints:
        if endpoint.healthcheck_path is None:
            continue
        host = project_route_host(spec, endpoint)
        path = endpoint.healthcheck_path
        try:
            parsed = urlsplit(f"https://{host}{path}")
            valid = (
                parsed.hostname and parsed.netloc == host and parsed.username is None
                and parsed.port is None and not parsed.fragment and not parsed.query
                and path.startswith("/") and not any(
                    ch.isspace() or ord(ch) < 32 or ch in "?#\\" for ch in host + path
                )
            )
        except ValueError:
            valid = False
        if not valid:
            raise ValueError(f"Invalid HTTPS healthcheck target for endpoint {endpoint.name}")
        targets.append((f"{endpoint.component}/{endpoint.name}", host, parsed.geturl()))
    return targets


def _probe_https(opener, url: str, timeout: float) -> str | None:
    try:
        with opener.open(Request(url, method="GET"), timeout=timeout) as response:
            return None if response.status == 200 else f"http-status-{response.status}"
    except HTTPError as exc:
        exc.close()
        return f"http-status-{exc.code}"
    except (URLError, OSError) as exc:
        reason = exc.reason if isinstance(exc, URLError) else exc
        if isinstance(reason, SSLError):
            return "tls"
        if isinstance(reason, gaierror):
            return "dns"
        if isinstance(reason, TimeoutError):
            return "timeout"
        return "connection"


def check_project_health(
    targets: list[tuple[str, str, str]],
    timeout_seconds: float = 90,
    interval_seconds: float = 5,
) -> tuple[bool, list[str]]:
    if not targets:
        return True, ["HTTPS readiness skipped: no endpoint healthchecks configured"]
    opener = build_opener(_NoRedirect())
    started = monotonic()
    deadline = started + timeout_seconds
    pending = list(targets)
    failures: dict[str, str] = {}
    attempts: dict[str, int] = {}
    log = []
    while pending and monotonic() < deadline:
        for target in list(pending):
            name, host, url = target
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            attempts[name] = attempts.get(name, 0) + 1
            error = _probe_https(opener, url, min(5, remaining))
            if error is None:
                pending.remove(target)
                log.append(f"HTTPS readiness ready: {name} ({host}), attempts={attempts[name]}, elapsed={monotonic()-started:.1f}s")
            else:
                failures[name] = error
        remaining = deadline - monotonic()
        if pending and remaining > 0:
            sleep(min(interval_seconds, remaining))
    for name, host, _ in pending:
        log.append(
            f"HTTPS readiness failed: {name} ({host}), attempts={attempts.get(name, 0)}, "
            f"elapsed={monotonic()-started:.1f}s, error={failures.get(name, 'deadline')}"
        )
    return not pending, log


def healthcheck_url(
    manifest: Manifest,
    platform: Platform = DEFAULT_PLATFORM,
    environment: str = "prod",
    url_prefix: str | None = None,
) -> str | None:
    if manifest.healthcheck is None or not manifest.routes:
        return None
    route = manifest.routes[0]
    health = manifest.healthcheck
    return f"{health.scheme}://{route_host(route, platform, environment, url_prefix)}{health.path}"


def check_health(manifest: Manifest, environment: str = "prod", url_prefix: str | None = None) -> tuple[bool, str]:
    url = healthcheck_url(manifest, environment=environment, url_prefix=url_prefix)
    if url is None:
        return True, "healthcheck skipped"

    health = manifest.healthcheck
    timeout = health.timeout_seconds if health else 10.0
    retries = health.retries if health else 1
    interval = health.interval_seconds if health else 1.0
    last_error = "unknown error"
    for attempt in range(1, retries + 1):
        try:
            with urlopen(url, timeout=timeout) as response:
                status = getattr(response, "status", 200)
                if 200 <= status < 300:
                    return True, f"healthcheck ok: {url} after {attempt} attempt(s)"
                last_error = f"status {status}"
        except (TimeoutError, SocketTimeout, URLError, OSError) as exc:
            last_error = str(exc)
        if attempt < retries:
            sleep(interval)
    return False, f"healthcheck failed: {url}: {last_error}"
