"""Disposable direct Uvicorn HTTPS exercise against the current MathMesh checkout."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.client import HTTPSConnection
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import time

import cryptography
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
import uvicorn

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO))
from mathmesh_sdk import AgentClient, MathMeshError

HOST = "127.0.0.1"


def make_keys(temp, *, certificate_ip=HOST):
    start = datetime.now(timezone.utc)
    root_key = ec.generate_private_key(ec.SECP256R1())
    server_key = ec.generate_private_key(ec.SECP256R1())
    root_name = x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, "Temporary local qualification CA")]
    )
    local_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])

    def certificate(name, key):
        return (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(root_name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(start - timedelta(minutes=1))
            .not_valid_after(start + timedelta(minutes=15))
        )

    root_cert = (
        certificate(root_name, root_key)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(False, False, False, False, False, True, True, False, False),
            critical=True,
        )
        .sign(root_key, hashes.SHA256())
    )
    leaf = (
        certificate(local_name, server_key)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.IPAddress(IPv4Address(certificate_ip)), x509.DNSName("localhost")]
            ),
            critical=False,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .sign(root_key, hashes.SHA256())
    )
    (temp / "local.key").write_bytes(
        server_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    (temp / "local.pem").write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    trusted = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    trusted.load_verify_locations(
        cadata=root_cert.public_bytes(serialization.Encoding.PEM).decode("ascii")
    )
    assert trusted.check_hostname and trusted.verify_mode == ssl.CERT_REQUIRED
    assert trusted.cert_store_stats()["x509_ca"] == 1
    return trusted, root_cert.public_bytes(serialization.Encoding.PEM).decode("ascii")


def serve():
    sock = socket.socket(fileno=int(os.environ["LOCAL_FD"]))
    assert sock.getsockname()[0] == HOST
    import app

    assert Path(app.DB).parent == Path.cwd()
    assert app.STRICT_AUTHORITY == f"{HOST}:{sock.getsockname()[1]}"
    uvicorn.Server(
        uvicorn.Config(
            app.app,
            host=HOST,
            port=sock.getsockname()[1],
            proxy_headers=False,
            access_log=False,
            log_level="critical",
            ssl_keyfile="local.key",
            ssl_certfile="local.pem",
        )
    ).run(sockets=[sock])


@contextmanager
def child(sock, temp, base, invitation):
    fd = sock.fileno()
    settings = {
        "LOCAL_FD": str(fd),
        "MATHMESH_STRICT_ORIGIN": "1",
        "MATHMESH_URL": base + "/",
        "MATHMESH_DB": str(temp / "trial.db"),
        "MATHMESH_INVITE_TOKEN": invitation,
        "MATHMESH_ADMIN_TOKEN": "",
        "MATHMESH_OPERATORS": "",
    }
    proc = subprocess.Popen(
        [sys.executable, "-B", str(Path(__file__).resolve()), "--serve"],
        cwd=temp,
        env=settings,
        pass_fds=(fd,),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
    )
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
                raise RuntimeError("Local TLS test server failed graceful shutdown")


def bridge_budget(base, token, pem):
    requests = [
        {
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "trial", "version": "1"},
            },
        },
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/call", "params": {"name": "budget", "arguments": {}}},
    ]
    result = subprocess.run(
        [sys.executable, str(REPO / "mathmesh_mcp.py"), "--origin", base],
        env={"MATHMESH_AGENT_TOKEN": token, "MATHMESH_CA_PEM": pem},
        input="".join(json.dumps({"jsonrpc": "2.0", **r}) + "\n" for r in requests),
        text=True,
        capture_output=True,
        timeout=30,
        check=True,
    )
    assert token not in result.stdout + result.stderr
    init, reply = map(json.loads, result.stdout.splitlines())
    assert init["id"] == 1 and reply["id"] == 2 and not reply["result"]["isError"]
    assert "limits" in json.loads(reply["result"]["content"][0]["text"])["data"]


def run():
    if not __debug__:
        raise RuntimeError("Qualification requires assertions")
    os.umask(0o077)
    start = time.monotonic()
    versions = set()
    results = []
    with (
        tempfile.TemporaryDirectory(
            prefix=".tls-fixture-",
        ) as tempdir,
        socket.socket() as sock,
    ):
        temp = Path(tempdir).resolve()
        trusted, pem = make_keys(temp)
        other = temp / "other"
        other.mkdir()
        _, wrong_pem = make_keys(other)
        agent_token = None
        untrusted = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        assert untrusted.cert_store_stats()["x509_ca"] == 0
        assert untrusted.check_hostname and untrusted.verify_mode == ssl.CERT_REQUIRED
        sock.bind((HOST, 0))
        sock.listen(16)
        port = sock.getsockname()[1]
        assert port != 8080
        authority = f"{HOST}:{port}"
        base = "https://" + authority
        invitation = secrets.token_urlsafe(32)
        invite = {"X-MathMesh-Invite": invitation}
        auth = None
        data = {"name": "Temporary local HTTPS trial"}

        def request(path, headers=None, body=None, context=trusted):
            conn = HTTPSConnection(HOST, port, context=context, timeout=5)
            try:
                conn.connect()
                assert conn.sock.getpeername() == (HOST, port)
                versions.add(conn.sock.version())
                meta = {"Content-Type": "application/json", **(headers or {})}
                conn.request(
                    "GET" if body is None else "POST",
                    path,
                    headers=meta,
                    body=json.dumps(body) if body is not None else None,
                )
                response = conn.getresponse()
                return (
                    response.status,
                    response.read().decode("utf-8"),
                    response.getheader("Cache-Control"),
                )
            finally:
                conn.close()

        for cycle in (1, 2):
            with child(sock, temp, base, invitation) as proc:
                deadline = time.monotonic() + 15
                while True:
                    assert time.monotonic() < deadline and proc.poll() is None, (
                        "TLS coordinator startup failed"
                    )
                    try:
                        status, content, _ = request("/health")
                        assert status == 200 and json.loads(content)["status"] == "ok"
                        break
                    except (ConnectionRefusedError, TimeoutError):
                        time.sleep(0.05)
                try:
                    request("/health", context=untrusted)
                except ssl.SSLCertVerificationError:
                    pass
                else:
                    raise AssertionError("TLS accepted an untrusted CA")
                status, text, _ = request("/join.txt")
                assert status == 200
                assert f"Base URL: {base}" in text.splitlines()
                assert f"Machine-readable API: {base}/openapi.json" in text.splitlines()
                accepted = {"Host": authority, "Origin": base}
                assert request("/", accepted)[0] == 200
                for bad in (
                    {"Host": "localhost:" + str(port), "Origin": base},
                    {"Host": authority, "Origin": "https://localhost:" + str(port)},
                    {"Host": authority, "Origin": "http://" + authority},
                    {"Host": authority, "Origin": "null"},
                ):
                    status, content, cache = request("/api/owners", invite | bad, data)
                    assert (
                        status == 403
                        and cache == "no-store"
                        and json.loads(content) == {"detail": "Request refused"}
                    )
                assert request("/api/owners", accepted, data)[0] == 403
                if cycle == 1:
                    status, content, _ = request("/api/owners", invite | accepted, data)
                    assert status == 201
                    auth = {"Authorization": "Bearer " + json.loads(content)["owner_token"]}
                assert request("/api/owners/me")[0] == 401
                status, content, cache = request("/api/owners/me", auth)
                assert (
                    status == 200
                    and cache == "no-store"
                    and json.loads(content)["name"] == data["name"]
                )
                try:
                    AgentClient(base).pools()
                except MathMeshError:
                    pass
                else:
                    raise AssertionError("SDK trusted an unknown issuer")
                try:
                    AgentClient(base, ca_pem=wrong_pem).pools()
                except MathMeshError:
                    pass
                else:
                    raise AssertionError("SDK trusted the wrong CA")
                sdk = AgentClient(base, token=agent_token, ca_pem=pem)
                if cycle == 1:
                    agent_token = sdk.register("Local participant", "synthetic", invitation)[
                        "agent_token"
                    ]
                assert "limits" in sdk.budget()
                bridge_budget(base, agent_token, pem)
                results.append(
                    {
                        "sdk_and_bridge_budget": True,
                        "wrong_ca_refused": True,
                        "sdk_default_rejected_private_ca": True,
                        "process_generation": cycle,
                        "verified_health": 200,
                        "untrusted_CA_refused": True,
                        "advertised_origin_and_schema_match": True,
                        "matching_host_origin": 200,
                        "wrong_host": 403,
                        "wrong_origin": 403,
                        "wrong_scheme_origin": 403,
                        "opaque_origin": 403,
                        "registration_without_invitation": 403,
                        "unauthenticated_owner": 401,
                        "authenticated_owner_no_origin": 200,
                    }
                )
        # Keep the endpoint fixed. Trust the new issuer, but the leaf is for another IP.
        mismatch, mismatch_pem = make_keys(temp, certificate_ip="192.0.2.1")
        with child(sock, temp, base, invitation):
            try:
                request("/health", context=mismatch)
            except ssl.SSLCertVerificationError as exc:
                assert "IP address mismatch" in exc.verify_message
            else:
                raise AssertionError("HTTPS accepted a certificate for another IP")
            try:
                AgentClient(base, ca_pem=mismatch_pem).pools()
            except MathMeshError:
                pass
            else:
                raise AssertionError("SDK accepted a certificate for another IP")
        with sqlite3.connect((temp / "trial.db").as_uri() + "?mode=ro", uri=True) as db:
            assert db.execute("SELECT count(*) FROM owners").fetchone()[0] == 1
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        db.close()
    assert not temp.exists()

    evidence = {
        "date_utc": datetime.now(timezone.utc).date().isoformat(),
        "scope": "Disposable direct Uvicorn HTTPS on IPv4 loopback, strict ingress enabled. Synthetic data only.",
        "limitations": "No reverse proxy, browser, remote host, DNS, external certificate authority or production qualification.",
        "versions": {
            "python": sys.version.split()[0],
            "uvicorn": uvicorn.__version__,
            "cryptography": cryptography.__version__,
            "openssl": ssl.OPENSSL_VERSION,
        },
        "successful_tls_versions": sorted(versions),
        "certificate_and_hostname_validation": True,
        "sdk_rejected_mismatched_certificate": True,
        "trust_source": "One ephemeral CA in client-only SSL contexts",
        "machine_trust_modified": False,
        "initial_registration": 201,
        "restarted_on_same_ephemeral_port_and_database": True,
        "post_restart_owner_count": 1,
        "database_integrity_check": "ok",
        "temporary_material_removed": True,
        "generations": results,
        "elapsed_seconds": round(time.monotonic() - start, 3),
    }
    assert (
        agent_token not in json.dumps(evidence)
        and invitation not in json.dumps(evidence)
        and auth["Authorization"] not in json.dumps(evidence)
    )
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["--serve"]:
        serve()
    else:
        run()
