from ssl import SSLCertVerificationError
from urllib.error import HTTPError, URLError

from deployer.health import _NoRedirect, _probe_https, check_health, check_project_health, healthcheck_url
from deployer.manifest import parse_manifest


def _manifest():
    return parse_manifest(
        {
            "name": "myapp",
            "service": "app",
            "port": 8000,
            "routes": [{"subdomain": "myapp"}],
            "healthcheck": {"path": "/health"},
        }
    )


def test_healthcheck_url():
    assert healthcheck_url(_manifest()) == "http://myapp.busypage.ru/health"
    assert healthcheck_url(_manifest(), environment="dev") == "http://myapp.dev.busypage.ru/health"


def test_check_health_success(monkeypatch):
    class Response:
        status = 204

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr("deployer.health.urlopen", lambda url, timeout: Response())

    ok, message = check_health(_manifest())

    assert ok is True
    assert "healthcheck ok" in message


def test_check_health_failure(monkeypatch):
    def fail(url, timeout):
        raise URLError("no route")

    monkeypatch.setattr("deployer.health.urlopen", fail)
    monkeypatch.setattr("deployer.health.sleep", lambda seconds: None)

    ok, message = check_health(_manifest())

    assert ok is False
    assert "healthcheck failed" in message


def test_check_health_timeout_is_reported_as_failed_healthcheck(monkeypatch):
    def fail(url, timeout):
        raise TimeoutError("read operation timed out")

    monkeypatch.setattr("deployer.health.urlopen", fail)
    monkeypatch.setattr("deployer.health.sleep", lambda seconds: None)

    ok, message = check_health(_manifest())

    assert ok is False
    assert "healthcheck failed" in message
    assert "read operation timed out" in message


def test_project_readiness_requires_both_routes_and_retries_only_pending(monkeypatch):
    clock = [0]
    monkeypatch.setattr("deployer.health.monotonic", lambda: clock[0])
    monkeypatch.setattr("deployer.health.sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    targets = [
        ("app/web", "app.example", "https://app.example/health"),
        ("probe/web", "probe.example", "https://probe.example/health"),
    ]
    calls = []

    def probe(opener, url, timeout):
        calls.append(url)
        return "http-status-302" if url == targets[1][2] else None

    monkeypatch.setattr("deployer.health._probe_https", probe)
    ready, messages = check_project_health(targets, timeout_seconds=10, interval_seconds=5)
    assert not ready
    assert calls == [targets[0][2], targets[1][2], targets[1][2]]
    assert "ready: app/web" in messages[0]
    assert "attempts=2" in messages[1] and "error=http-status-302" in messages[1]

    def recovering_probe(opener, url, timeout):
        return "connection" if url == targets[1][2] and clock[0] == 10 else None

    monkeypatch.setattr("deployer.health._probe_https", recovering_probe)
    ready, messages = check_project_health(targets, timeout_seconds=10, interval_seconds=5)
    assert ready
    assert "attempts=2" in messages[1]


def test_https_probe_rejects_redirects_and_reports_tls_without_raw_error():
    class Opener:
        def __init__(self, error):
            self.error = error

        def open(self, request, timeout):
            raise self.error

    url = "https://app.example/health"
    assert _NoRedirect().redirect_request(None, None, 302, "", {}, "https://other.example/") is None
    assert _probe_https(Opener(HTTPError(url, 302, "", {}, None)), url, 5) == "http-status-302"
    assert _probe_https(Opener(URLError(SSLCertVerificationError("untrusted"))), url, 5) == "tls"
