"""Synthetic signed results over the actual private gateway; no Lean/proof execution."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import socket
import threading
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
import pytest
import uvicorn

import app as coordinator
from tests.synthetic_evidence import DIAGNOSTICS
from tests.test_security import pending
from verifier import scheduler
from verifier.gateway import create_app, read_private, strict_json
from verifier.worker_client import WorkerClient

IMAGE = "sha256:" + "a" * 64
INSTANT = 100000
BEARER = "synthetic-private-worker-capability"
HEADERS = {"Authorization": "Bearer " + BEARER}


@pytest.fixture
def setup_gateway(client):
    _, _, submission = pending(client)
    dispatcher = Ed25519PrivateKey.generate()
    worker = Ed25519PrivateKey.generate()
    with closing(scheduler.connect(coordinator.DB)) as c:
        scheduler.initialize(c)
        scheduler.register_worker(c, "worker", worker.public_key().public_bytes_raw())
    app = create_app(
        coordinator.DB,
        dispatcher,
        IMAGE,
        {"worker": hashlib.sha256(BEARER.encode()).hexdigest()},
        clock=lambda: INSTANT,
    )
    return app, dispatcher, worker, submission["submission_id"]


def signed(packet, dispatcher, worker, outcome="accepted", diagnostics=DIAGNOSTICS):
    return {
        "envelope": scheduler.sign_result(
            packet["job"],
            dispatcher.public_key(),
            worker,
            packet["statement"],
            packet["proof"],
            outcome,
            diagnostics,
            INSTANT,
        ),
        "diagnostics": diagnostics,
    }


def test_gateway_scopes_credentials_frames_and_ingress(setup_gateway):
    app, _, _, _ = setup_gateway
    with TestClient(app) as c:
        assert c.get("/docs").status_code == 404
        assert c.post("/v1/workers/worker/job", json={}).status_code == 401
        assert c.post("/v1/workers/other/job", json={}, headers=HEADERS).status_code == 401
        assert (
            c.post("/v1/workers/worker/job", content=b"x" * 49153, headers=HEADERS).status_code
            == 413
        )
        assert (
            c.post("/v1/workers/worker/job", content='{"x":1,"x":2}', headers=HEADERS).status_code
            == 422
        )
        assert (
            c.post("/v1/workers/worker/job", json={"extra": True}, headers=HEADERS).status_code
            == 422
        )
    with TestClient(app, client=("198.51.100.2", 10000)) as c:
        assert c.post("/v1/workers/worker/job", json={}, headers=HEADERS).status_code == 403
    with pytest.raises(ValueError):
        strict_json(b'{"v":NaN}')


def test_live_gateway_atomic_lease_exact_result_replay_and_archive(setup_gateway):
    app, dispatcher, worker, sid = setup_gateway
    with TestClient(app) as c:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda _: c.post("/v1/workers/worker/job", json={}, headers=HEADERS), range(2)
                )
            )
        assert sorted(r.status_code for r in results) == [200, 200]
        assert results[0].json() == results[1].json()
        packet = next(r.json() for r in results if r.status_code == 200)
        payload = signed(packet, dispatcher, worker)
        assert c.post("/v1/workers/other/result", json=payload, headers=HEADERS).status_code == 401
        assert c.post("/v1/workers/worker/result", json=payload, headers=HEADERS).status_code == 200
        assert c.post("/v1/workers/worker/result", json=payload, headers=HEADERS).status_code == 409
    with coordinator.db(read_only=True) as db:
        assert db.execute("SELECT count(*) FROM ledger").fetchone()[0] == 1
        assert db.execute("SELECT submission FROM compiler_archives").fetchone()[0] == sid


def test_gateway_quota_survives_new_app_instance_and_revocation(setup_gateway):
    app, dispatcher, _, _ = setup_gateway
    with TestClient(app) as c:
        for _ in range(30):
            assert c.post("/v1/workers/worker/job", json={}, headers=HEADERS).status_code in (
                200,
                409,
            )
        assert c.post("/v1/workers/worker/job", json={}, headers=HEADERS).status_code == 429
    fresh = create_app(
        coordinator.DB,
        dispatcher,
        IMAGE,
        {"worker": hashlib.sha256(BEARER.encode()).hexdigest()},
        clock=lambda: INSTANT,
    )
    with TestClient(fresh) as c:
        assert c.post("/v1/workers/worker/job", json={}, headers=HEADERS).status_code == 429
    with closing(scheduler.connect(coordinator.DB)) as db:
        scheduler.register_worker(
            db, "worker", Ed25519PrivateKey.generate().public_key().public_bytes_raw(), False
        )
    with TestClient(app) as c:
        assert c.post("/v1/workers/worker/job", json={}, headers=HEADERS).status_code == 401


def test_gateway_missing_evidence_is_refused_without_consuming_lease(setup_gateway):
    app, dispatcher, worker, _ = setup_gateway
    with TestClient(app) as c:
        packet = c.post("/v1/workers/worker/job", json={}, headers=HEADERS).json()
        payload = signed(
            packet, dispatcher, worker, diagnostics="'mesh_target' does not depend on any axioms"
        )
        assert c.post("/v1/workers/worker/result", json=payload, headers=HEADERS).status_code == 409
        assert (
            c.post(
                "/v1/workers/worker/result",
                json=signed(packet, dispatcher, worker),
                headers=HEADERS,
            ).status_code
            == 200
        )


@pytest.mark.parametrize("outcome", ["accepted", "rejected", "infrastructure_error"])
def test_worker_client_actual_loopback_http_lifecycle(setup_gateway, outcome):
    app, dispatcher, worker, sid = setup_gateway
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(16)
    server = uvicorn.Server(
        uvicorn.Config(app, log_level="critical", access_log=False, proxy_headers=False)
    )
    thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline
            time.sleep(0.01)
        client = WorkerClient(
            "http://127.0.0.1:" + str(listener.getsockname()[1]),
            "worker",
            BEARER,
            dispatcher.public_key(),
            worker,
            IMAGE,
        )
        packet = client.receive(INSTANT)
        assert client.receive(INSTANT) == packet
        result = client.complete(
            packet,
            outcome,
            DIAGNOSTICS if outcome == "accepted" else "Synthetic runtime result",
            INSTANT,
        )
        assert result == {"outcome": outcome, "submission_id": sid}
        receipt = client.receipt(packet)
        assert receipt["state"] == outcome and len(receipt["result_sha256"]) == 64
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        listener.close()
        assert not thread.is_alive()
    with coordinator.db(read_only=True) as db:
        assert db.execute("SELECT count(*) FROM ledger").fetchone()[0] == (
            1 if outcome == "accepted" else 0
        )
        assert (
            db.execute("SELECT status FROM submissions").fetchone()[0]
            == {"accepted": "verified", "rejected": "rejected", "infrastructure_error": "pending"}[
                outcome
            ]
        )


def test_private_configuration_permissions_and_separate_keys(setup_gateway, tmp_path):
    _, dispatcher, _, _ = setup_gateway
    secret = tmp_path / "dispatcher"
    secret.write_bytes(b"x" * 32)
    secret.chmod(0o644)
    with pytest.raises(ValueError):
        read_private(secret, 32)
    secret.chmod(0o600)
    assert read_private(secret, 32) == b"x" * 32
    link = tmp_path / "link"
    link.symlink_to(secret)
    with pytest.raises(ValueError):
        read_private(link, 32)
    with pytest.raises(ValueError):
        read_private(secret, 16)
    with closing(scheduler.connect(coordinator.DB)) as db:
        scheduler.register_worker(db, "same", dispatcher.public_key().public_bytes_raw())
    with pytest.raises(ValueError, match="Separate"):
        create_app(coordinator.DB, dispatcher, IMAGE, {"same": "a" * 64})
