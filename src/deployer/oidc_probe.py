"""Metadata-only Checkpoint OIDC probe, runnable inside an application container."""

import base64
import json
import re
import socket
import ssl
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_issuer(issuer):
    parsed = urlsplit(issuer)
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?(?:/[A-Za-z0-9_-]+)*", issuer):
        raise ValueError("issuer must be an HTTPS URL without credentials, query, or trailing slash")
    if not parsed.hostname or parsed.port == 0:
        raise ValueError("invalid issuer authority")


def fetch_json(opener, url):
    with opener.open(url, timeout=5) as response:
        if response.status != 200:
            raise ValueError("unexpected status")
        raw = response.read(262145)
        if len(raw) > 262144:
            raise ValueError("response too large")
        return json.loads(raw)


def _b64_integer(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        return 0
    try:
        return int.from_bytes(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)), "big")
    except ValueError:
        return 0


def check(issuer, opener=None):
    validate_issuer(issuer)
    opener = opener or build_opener(ProxyHandler({}), NoRedirect())
    paths = {
        "authorization_endpoint": "/authorize/",
        "token_endpoint": "/token/",
        "jwks_uri": "/.well-known/jwks.json",
    }
    stage = "discovery"
    try:
        meta = fetch_json(opener, issuer + "/.well-known/openid-configuration")
        if not isinstance(meta, dict) or meta.get("issuer") != issuer:
            return "discovery: issuer-mismatch"
        if any(meta.get(key) != issuer + path for key, path in paths.items()):
            return "discovery: untrusted-endpoint"
        stage = "jwks"
        jwks = fetch_json(opener, issuer + paths["jwks_uri"])
        keys = jwks.get("keys") if isinstance(jwks, dict) else None
        if not isinstance(keys, list) or not any(
            isinstance(key, dict) and key.get("kty") == "RSA"
            and key.get("use", "sig") == "sig" and key.get("alg", "RS256") == "RS256"
            and isinstance(key.get("kid"), str) and key["kid"]
            and _b64_integer(key.get("n")).bit_length() >= 2048
            and _b64_integer(key.get("e")) >= 3 and _b64_integer(key.get("e")) % 2 == 1
            for key in keys
        ):
            return "jwks: no-usable-key"
    except HTTPError as exc:
        exc.close()
        return f"{stage}: http-{exc.code}"
    except (URLError, OSError) as exc:
        reason = exc.reason if isinstance(exc, URLError) else exc
        category = "connection"
        for error, label in ((ssl.SSLError, "tls"), (socket.gaierror, "dns"), (TimeoutError, "timeout")):
            if isinstance(reason, error):
                category = label
                break
        return f"{stage}: {category}"
    except ValueError:
        return f"{stage}: invalid-response"
    return None


if __name__ == "__main__":
    error = check(sys.argv[1])
    print(error or "OIDC discovery and JWKS verified")
    sys.exit(1 if error else 0)
