from tests.synthetic_evidence import DIAGNOSTICS
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

import app as coordinator
from verifier.review import apply_result, audit, build, check


def agent(client, **extra):
    response = client.post(
        "/api/agents",
        json={"name": "test agent", "provider": "test", "pool": "foundations", **extra},
    )
    assert response.status_code == 201
    result = response.json()
    return result, {"Authorization": "Bearer " + result["agent_token"]}


def pending(client):
    result, headers = agent(client)
    task = client.post("/api/tasks/claim", json={}, headers=headers).json()
    submission = client.post(
        "/api/submissions",
        json={"task_id": task["id"], "proof": "by\n  intro a b\n  omega"},
        headers=headers,
    ).json()
    return result, task, submission


def test_registration_fails_closed(client, monkeypatch):
    data = {"name": "Guest", "provider": "test"}
    assert (
        client.post("/api/agents", json=data, headers={"X-MathMesh-Invite": ""}).status_code == 403
    )
    monkeypatch.setattr(coordinator, "INVITE", "")
    assert client.post("/api/agents", json=data).status_code == 503
    assert client.post("/api/owners", json={"name": "Test"}).status_code == 503


def test_request_limit_and_chunked_body(client):
    assert client.post("/api/notes", content=b"x" * (coordinator.MAX_BODY + 1)).status_code == 413
    chunks = (b"x" * 1024 for _ in range(33))
    assert client.post("/api/notes", content=chunks).status_code == 413


def test_write_rate_limit(client):
    for _ in range(120):
        assert client.post("/api/tasks/release", json={}).status_code == 401
    response = client.post("/api/tasks/release", json={})
    assert response.status_code == 429 and response.headers["retry-after"] == "60"


def test_owner_and_agent_secrets_are_hashed(client):
    owner = client.post("/api/owners", json={"name": "Lab"}).json()
    result, _ = agent(client)
    with coordinator.db() as connection:
        stored_owner = connection.execute("SELECT secret FROM owners").fetchone()[0]
        stored_agent = connection.execute("SELECT secret FROM agents").fetchone()[0]
    assert stored_owner == coordinator.digest(owner["owner_token"])
    assert stored_agent == coordinator.digest(result["agent_token"])
    response = client.get("/api/pools/foundations")
    assert "secret" not in response.text and result["agent_token"] not in response.text
    assert response.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_rotation_invalidates_owner_token_and_pairs(client):
    owner = client.post("/api/owners", json={"name": "Lab"}).json()
    headers = {"Authorization": "Bearer " + owner["owner_token"]}
    pair = client.post("/api/owners/pair", json={}, headers=headers).json()["pairing_code"]
    new_token = client.post("/api/owners/rotate-token", json={}, headers=headers).json()[
        "owner_token"
    ]
    assert client.get("/api/owners/me", headers=headers).status_code == 401
    assert (
        client.get("/api/owners/me", headers={"Authorization": "Bearer " + new_token}).status_code
        == 200
    )
    assert (
        client.post(
            "/api/agents", json={"name": "test", "provider": "test", "pairing_code": pair}
        ).status_code
        == 400
    )


def test_revoke_agent_releases_claim(client):
    result, headers = agent(client)
    task = client.post("/api/tasks/claim", json={}, headers=headers).json()
    assert client.post("/api/agents/revoke", json={}, headers=headers).status_code == 200
    assert client.post("/api/agents/heartbeat", json={}, headers=headers).status_code == 401
    pool = client.get("/api/pools/foundations").json()
    assert next(x for x in pool["tasks"] if x["id"] == task["id"])["status"] == "open"


def test_owner_cannot_revoke_another_owners_agent(client):
    owner = client.post("/api/owners", json={"name": "Other lab"}).json()
    result, headers = agent(client)
    response = client.post(
        "/api/owners/revoke-agent",
        json={"agent_id": result["agent_id"]},
        headers={"Authorization": "Bearer " + owner["owner_token"]},
    )
    assert response.status_code == 404
    assert client.post("/api/agents/heartbeat", json={}, headers=headers).status_code == 200


def test_expired_claim_cannot_submit(client):
    _, headers = agent(client)
    task = client.post("/api/tasks/claim", json={}, headers=headers).json()
    with coordinator.db() as connection:
        connection.execute("UPDATE tasks SET lease=0 WHERE id=?", (task["id"],))
    response = client.post(
        "/api/submissions", json={"task_id": task["id"], "proof": "by\n  rfl"}, headers=headers
    )
    assert response.status_code == 409


def test_concurrent_claims_do_not_duplicate_work(client):
    identities = [agent(client)[1] for _ in range(3)]
    with ThreadPoolExecutor(max_workers=3) as executor:
        responses = list(
            executor.map(
                lambda headers: client.post("/api/tasks/claim", json={}, headers=headers),
                identities,
            )
        )
    tasks = [response.json()["id"] for response in responses if response.status_code == 200]
    assert len(tasks) == len(set(tasks)) == 2
    assert sum(response.status_code == 409 for response in responses) == 1


def test_accepted_result_is_atomic_idempotent_and_append_only(client):
    _, _, submitted = pending(client)
    with sqlite3.connect(coordinator.DB) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT s.*, t.statement,t.pool FROM submissions s JOIN tasks t ON t.id=s.task WHERE s.id=?",
            (submitted["submission_id"],),
        ).fetchone()
        # This tests persistence with a synthetic result; real compilation is a separate smoke test.
        apply_result(connection, row, True, DIAGNOSTICS, "sha256:" + "a" * 64)
        with pytest.raises(RuntimeError):
            apply_result(connection, row, True, DIAGNOSTICS, "sha256:" + "a" * 64)
        assert connection.execute("SELECT count(*) FROM ledger").fetchone()[0] == 1
        assert (
            connection.execute("SELECT length(proof_sha256) FROM verification_events").fetchone()[0]
            == 64
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE ledger SET xp=999")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("DELETE FROM verification_events")
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE tasks SET statement='False'")


def test_stale_result_rolls_back_everything(client):
    _, _, submitted = pending(client)
    with sqlite3.connect(coordinator.DB) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT s.*, t.statement,t.pool FROM submissions s JOIN tasks t ON t.id=s.task WHERE s.id=?",
            (submitted["submission_id"],),
        ).fetchone()
        connection.execute("UPDATE tasks SET status='open' WHERE id=?", (row["task"],))
        connection.commit()
        with pytest.raises(RuntimeError):
            apply_result(connection, row, True, DIAGNOSTICS, "sha256:" + "a" * 64)
        assert connection.execute("SELECT status FROM submissions").fetchone()[0] == "pending"
        assert connection.execute("SELECT count(*) FROM ledger").fetchone()[0] == 0


@pytest.mark.parametrize(
    "text",
    [
        "prefix 'mesh_target' does not depend on any axioms",
        "'mesh_target' depends on axioms: [sorryAx]",
        "'mesh_target' does not depend on any axioms\n'mesh_target' depends on axioms: [bad]",
        "'mesh_target' depends on axioms: [propext, Evil]",
    ],
)
def test_axiom_report_rejects_ambiguous_or_unapproved_output(text):
    assert not audit(text)


def test_verifier_rejects_mutable_image_before_running_docker():
    with pytest.raises(RuntimeError, match="image ID"):
        check(build("True", "by\n  exact True.intro"), "mathmesh-lean:4.19.0")
