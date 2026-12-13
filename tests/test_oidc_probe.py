import base64
import json
import socket
import ssl
from urllib.error import URLError

import pytest

from deployer.oidc_probe import check, validate_issuer


ISSUER = "https://checkpoint.example/o"
DISCOVERY = {
    "issuer": ISSUER,
    "authorization_endpoint": ISSUER + "/authorize/",
    "token_endpoint": ISSUER + "/token/",
    "jwks_uri": ISSUER + "/.well-known/jwks.json",
}


class Response:
    status = 200

    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit):
        return json.dumps(self.value).encode()


class Opener:
    def __init__(self, *values):
        self.values = iter(values)
        self.requests = []

    def open(self, url, timeout):
        self.requests.append(url)
        value = next(self.values)
        if isinstance(value, Exception):
            raise value
        return Response(value)


def test_usable_key():
    modulus = base64.urlsafe_b64encode(bytes([255]) * 256).decode().rstrip("=")
    opener = Opener(DISCOVERY, {"keys": [{"kty": "RSA", "kid": "key", "n": modulus, "e": "AQAB"}]})
    assert check(ISSUER, opener) is None


def test_untrusted_jwks_is_never_requested():
    opener = Opener({**DISCOVERY, "jwks_uri": "https://other.example/jwks"})
    assert check(ISSUER, opener) == "discovery: untrusted-endpoint"
    assert opener.requests == [ISSUER + "/.well-known/openid-configuration"]


def test_issuer_mismatch_and_empty_jwks():
    assert check(ISSUER, Opener({**DISCOVERY, "issuer": ISSUER + "/v2"})) == "discovery: issuer-mismatch"
    assert check(ISSUER, Opener(DISCOVERY, {"keys": []})) == "jwks: no-usable-key"


@pytest.mark.parametrize(("error", "category"), [(socket.gaierror(), "dns"), (ssl.SSLError(), "tls"), (TimeoutError(), "timeout")])
def test_transport_diagnostics(error, category):
    assert check(ISSUER, Opener(URLError(error))) == f"discovery: {category}"


@pytest.mark.parametrize("issuer", ["http://localhost", "https://user@host/o", "https://host/o?token=x", "https://host/o/"])
def test_invalid_issuer(issuer):
    with pytest.raises(ValueError):
        validate_issuer(issuer)
