"""In-process checks of the private coordinator's origin and Host policy."""

import asyncio
from pathlib import Path
import subprocess
import sys

from fastapi import Request
from fastapi.testclient import TestClient
import pytest

import app
from ingress_policy import ingress_settings, permits_request

HOST = b"pilot.example"
ORIGIN = b"https://pilot.example"
HEADERS = [(b"host", HOST), (b"origin", ORIGIN)]


def configured(value):
    return ingress_settings({"MATHMESH_STRICT_ORIGIN": "1", "MATHMESH_URL": value})


@pytest.fixture
def strict(monkeypatch):
    base, authority = configured("HTTPS://Pilot.Example:443/")
    monkeypatch.setattr(app, "STRICT_AUTHORITY", authority)
    monkeypatch.setattr(app, "BASE", base)


def scope(headers, **fields):
    return {
        "type": "http",
        "http_version": "1.1",
        "client": ("192.0.2.2", 1000),
        "method": "GET",
        "path": "/",
        "headers": headers,
        **fields,
    }


def test_loopback_default_and_only_explicit_flags():
    assert ingress_settings({}) == ("http://localhost:8080", None)
    assert ingress_settings(
        {"MATHMESH_STRICT_ORIGIN": "0", "MATHMESH_URL": "http://127.0.0.1:8080/"}
    ) == ("http://127.0.0.1:8080", None)
    assert permits_request(scope([]), None)
    for flag in ("", "yes", "true", "off", " 1", "01", "2", "1\n"):
        with pytest.raises(RuntimeError):
            ingress_settings({"MATHMESH_STRICT_ORIGIN": flag})
    with pytest.raises(RuntimeError):
        ingress_settings({"MATHMESH_STRICT_ORIGIN": "1"})


def test_config_rejected_before_coordinator_initialization(tmp_path):
    path = tmp_path / "not-created.db"
    result = subprocess.run(
        [sys.executable, "-c", "import app"],
        env={
            "MATHMESH_STRICT_ORIGIN": "1",
            "MATHMESH_DB": str(path),
            "MATHMESH_URL": "https://private-config@pilot.example",
        },
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        timeout=20,
    )
    assert result.returncode != 0 and b"Strict ingress" in result.stderr
    assert b"private-config" not in result.stderr + result.stdout
    assert not path.exists()


def test_only_unambiguous_root_https_endpoints():
    for value in (
        "",
        "https://",
        "https:///pilot.example",
        "http://pilot.example",
        "https://pilot.example/something",
        "https://pilot.example//",
        "https://pilot.example?",
        "https://pilot.example#",
        "https://pilot.example@other.example",
        "https://*.pilot.example",
        "https://-test.example",
        "https://test-.example",
        "https://pilot.example.",
        "https://test..example",
        "https://user_name.example",
        "https://é.example",
        "https://pilot.example\n",
        " https://pilot.example",
        "https://a b.example",
        "https://pilot.example:",
        "https://pilot.example:0443",
        "https://pilot.example:0",
        "https://pilot.example:65536",
        "https://pilot.example:-44",
        "https://pilot.example:4:4",
        "https://127.0.0.1:8080",
        "https://127.1",
        "https://010.0.0.1",
        "https://0x7f000001",
        "https://[::1",
        "https://[::1]x",
        "https://[fe80::1%zone]",
        "https://::1",
        "https://[127.0.0.1]",
        "https://" + "a" * 64 + ".example",
        "https://" + "a." * 128 + "b",
    ):
        with pytest.raises(RuntimeError, match="explicit HTTPS origin"):
            configured(value)


@pytest.mark.parametrize(
    "url,authority,host,origin",
    [
        (
            "HTTPS://Pilot.Example:443/",
            "pilot.example",
            b"pilot.example",
            b"https://PILOT.example:443",
        ),
        ("https://pilot.example", "pilot.example", b"Pilot.EXAMPLE:443", b"https://pilot.example"),
        (
            "https://pilot.example:8443",
            "pilot.example:8443",
            b"pilot.example:8443",
            b"https://PILOT.example:8443",
        ),
        ("https://192.0.2.15/", "192.0.2.15", b"192.0.2.15:443", b"https://192.0.2.15"),
        (
            "https://[2001:db8::1]:443",
            "[2001:db8::1]",
            b"[2001:0db8:0:0::1]",
            b"https://[2001:DB8::1]",
        ),
    ],
)
def test_exact_authorities(url, authority, host, origin):
    assert configured(url) == ("https://" + authority, authority)
    assert permits_request(scope([(b"host", host), (b"origin", origin)]), authority)
    assert permits_request(scope([(b"host", host)]), authority)
    assert not permits_request(
        scope([(b"host", host), (b"origin", b"https://other.example")]), authority
    )
    if authority.endswith(":8443"):
        assert not permits_request(scope(HEADERS), authority)
        assert not permits_request(scope([(b"host", host), (b"origin", ORIGIN)]), authority)


def test_invalid_or_duplicate_headers_fail_before_any_body_or_authorization(strict):
    async def unexpected(*args):
        pytest.fail("Refused traffic cannot reach a body reader or handler")

    invalid = [
        [],
        [(b"origin", ORIGIN)],
        HEADERS + [(b"Host", HOST)],
        HEADERS + [(b"Origin", ORIGIN)],
        [(b"host", HOST + b", " + HOST)],
        [(b"host", b"")],
        [(b"host", HOST + b":")],
        [(b"host", b"sub.pilot.example")],
        [(b"host", b"pilot.example.other.example")],
        [(b"host", HOST + b".")],
        [(b"host", HOST + b":8443")],
        [(b"host", HOST + b"\xff")],
        [
            (b"host", b"other.example"),
            (b"x-forwarded-host", HOST),
            (b"forwarded", b"host=pilot.example;proto=https"),
        ],
    ]
    for origin in (
        b"",
        b"null",
        ORIGIN + b"/",
        ORIGIN + b"?",
        ORIGIN + b"#",
        ORIGIN + b":8443",
        b"http://pilot.example",
        ORIGIN + b"\r",
        ORIGIN + b" ",
        b"https://other.example",
        b"https://pilot.example.other.example",
        ORIGIN + b" " + ORIGIN,
        ORIGIN + b", " + ORIGIN,
        b"https://private-config@pilot.example",
        b"https://\xff.pilot.example",
    ):
        invalid.append([(b"host", HOST), (b"origin", origin)])
    for headers in invalid:
        request = Request(scope(headers, method="POST", path="/api/owners"), receive=unexpected)
        response = asyncio.run(app.private_alpha_boundary(request, unexpected))
        assert response.status_code == 403 and response.body == b'{"detail":"Request refused"}'
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["connection"] == "close"


def test_sdk_browser_static_and_discovery_routes(strict):
    # An authenticated TLS proxy may connect to Uvicorn over private HTTP.
    with TestClient(app.app, base_url="http://pilot.example") as client:
        protocol = client.get("/join.txt")
        assert protocol.status_code == 200
        assert protocol.text.splitlines()[1:3] == [
            "Base URL: https://pilot.example",
            "Machine-readable API: https://pilot.example/openapi.json",
        ]
        assert client.get("/", headers={"Origin": "https://pilot.example"}).status_code == 200
        assert client.get("/static/style.css", headers={"Host": "other.example"}).status_code == 403
        assert client.get("/health", headers={"Origin": "null"}).status_code == 403
        assert client.get("/api/owners/me").status_code == 401
        data = {"name": "Private lab"}
        assert client.post("/api/owners", json=data).status_code == 403
        auth = {"X-MathMesh-Invite": app.INVITE}
        assert client.post("/api/owners", headers=auth, json=data).status_code == 201
        assert (
            client.post(
                "/api/owners", headers=auth | {"Origin": "https://PILOT.example:443"}, json=data
            ).status_code
            == 201
        )
        assert (
            client.post(
                "/api/owners", headers=auth | {"Origin": "https://other.example"}, json=data
            ).status_code
            == 403
        )
        with app.db(read_only=True) as db:
            assert db.execute("SELECT count(*) FROM owners").fetchone()[0] == 2


def test_health_exception_is_direct_ipv4_loopback_only(strict):
    local = "http://127.0.0.1:8080"
    with TestClient(app.app, base_url=local, client=("127.0.0.1", 41567)) as client:
        assert client.get("/health").json()["status"] == "ok"
        for path in (
            "/",
            "/health/",
            "/health?detail=true",
            "/he%61lth",
            "/join.txt",
            "/api/pools",
        ):
            assert client.get(path, follow_redirects=False).status_code == 403
        assert client.head("/health").status_code == 403
        assert client.post("/health").status_code == 403
        assert client.get("/health", headers={"Origin": "https://pilot.example"}).status_code == 403
        assert client.get("/health", headers={"Host": "localhost:8080"}).status_code == 403
    with TestClient(app.app, base_url=local, client=("192.0.2.4", 41567)) as client:
        assert client.get("/health", headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 403
    assert not permits_request(
        scope([(b"host", b"127.0.0.1:8080")], path="/health", client=None), app.STRICT_AUTHORITY
    )
