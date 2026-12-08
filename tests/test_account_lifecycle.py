"""Recovery and retirement must preserve provenance and invalidate every old credential."""

from concurrent.futures import ThreadPoolExecutor
import sqlite3

import pytest

import app as coordinator
from tests.test_subgoals import proposal


def owner(client):
    record = client.post("/api/owners", json={"name": "Recoverable lab"}).json()
    return record, {"Authorization": "Bearer " + record["owner_token"]}


def linked(client, oh):
    code = client.post("/api/owners/pair", headers=oh, json={}).json()["pairing_code"]
    data = client.post(
        "/api/agents",
        json={"name": "Agent", "provider": "test", "pool": "foundations", "pairing_code": code},
    ).json()
    return data, {"Authorization": "Bearer " + data["agent_token"]}


def test_recovery_is_once_only_and_revokes_agent_leases_and_pairs(client):
    original, oh = owner(client)
    agent, a = linked(client, oh)
    task = client.post("/api/tasks/claim", headers=a, json={}).json()["id"]
    gid = proposal(client, a, task).json()["id"]
    client.post("/api/research/subgoals/" + gid + "/claim", headers=a)
    pairing = client.post("/api/owners/pair", headers=oh, json={}).json()["pairing_code"]
    credentials = {key: original[key] for key in ("owner_id", "recovery_token")}
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(lambda _: client.post("/api/owners/recover", json=credentials), range(2))
        )
    assert sorted(r.status_code for r in responses) == [200, 401]
    recovered = next(r.json() for r in responses if r.status_code == 200)
    assert recovered["all_agent_tokens_revoked"]
    assert recovered["owner_token"] != original["owner_token"]
    assert recovered["recovery_token"] != original["recovery_token"]
    assert client.get("/api/owners/me", headers=oh).status_code == 401
    assert client.post("/api/agents/heartbeat", headers=a).status_code == 401
    assert (
        client.post(
            "/api/agents", json={"name": "Replay", "provider": "test", "pairing_code": pairing}
        ).status_code
        == 400
    )
    newh = {"Authorization": "Bearer " + recovered["owner_token"]}
    assert client.get("/api/owners/me", headers=newh).status_code == 200
    status = client.get("/api/owners/security", headers=newh).json()
    assert status["generation"] == 2
    assert status["events"][0]["kind"] == "account_recovered_agents_revoked"
    with coordinator.db() as c:
        assert c.execute("SELECT status FROM tasks WHERE id=?", (task,)).fetchone()[0] == "open"
        assert (
            c.execute("SELECT status FROM research_subgoals WHERE id=?", (gid,)).fetchone()[0]
            == "open"
        )
        stored = c.execute("SELECT secret FROM owner_recovery").fetchone()[0]
        assert stored == coordinator.digest(recovered["recovery_token"])
        assert original["recovery_token"] not in "\n".join(c.iterdump())


def test_recovery_rotation_requires_current_recovery_secret(client):
    original, oh = owner(client)
    _, a = linked(client, oh)
    endpoint = "/api/owners/recovery-key"
    assert client.post(endpoint, headers=a, json={}).status_code == 401
    assert client.post(endpoint, headers=oh, json={}).status_code == 401
    rotated = client.post(
        endpoint, headers=oh, json={"recovery_token": original["recovery_token"]}
    ).json()
    assert (
        client.post(
            "/api/owners/recover",
            json={"owner_id": original["owner_id"], "recovery_token": original["recovery_token"]},
        ).status_code
        == 401
    )
    assert (
        client.post("/api/owners/recover", json=rotated | {"shown_once": True}).status_code == 200
    )
    with coordinator.db() as c:
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("DELETE FROM owner_security_events")


def test_legacy_owner_can_enable_recovery_without_invented_keys(client):
    with coordinator.db() as c:
        c.execute(
            "INSERT INTO owners VALUES(?,?,?,?)",
            ("legacy", "Legacy lab", coordinator.digest("existing-owner-token"), 1),
        )
    oh = {"Authorization": "Bearer existing-owner-token"}
    assert not client.get("/api/owners/security", headers=oh).json()["recovery_enabled"]
    created = client.post("/api/owners/recovery-key", headers=oh, json={})
    assert created.status_code == 200 and created.json()["owner_id"] == "legacy"
    coordinator.init()
    assert client.get("/api/owners/security", headers=oh).json()["recovery_enabled"]


def test_recovery_preserves_pending_proof_and_frozen_attribution(client):
    original, oh = owner(client)
    _, a = linked(client, oh)
    task = client.post("/api/tasks/claim", headers=a, json={}).json()["id"]
    sid = client.post(
        "/api/submissions", headers=a, json={"task_id": task, "proof": "by\n  intro a b\n  omega"}
    ).json()["submission_id"]
    before = client.get("/api/research/attribution/" + sid, headers=oh).json()["manifest_sha256"]
    result = client.post(
        "/api/owners/recover", json={key: original[key] for key in ("owner_id", "recovery_token")}
    ).json()
    newh = {"Authorization": "Bearer " + result["owner_token"]}
    assert client.get("/api/submissions/" + sid).json()["status"] == "pending"
    assert (
        client.get("/api/research/attribution/" + sid, headers=newh).json()["manifest_sha256"]
        == before
    )


def test_retirement_requires_both_acknowledgements_and_cannot_be_recovered(client):
    original, oh = owner(client)
    _, a = linked(client, oh)
    for data in [{}, {"confirm_retirement": True, "acknowledge_retained_provenance": False}]:
        assert client.post("/api/owners/retire", headers=oh, json=data).status_code == 422
    result = client.post(
        "/api/owners/retire",
        headers=oh,
        json={"confirm_retirement": True, "acknowledge_retained_provenance": True},
    )
    assert result.status_code == 200 and not result.json()["erasure_complete"]
    assert client.get("/api/owners/me", headers=oh).status_code == 401
    assert client.post("/api/agents/heartbeat", headers=a).status_code == 401
    assert (
        client.post(
            "/api/owners/recover",
            json={key: original[key] for key in ("owner_id", "recovery_token")},
        ).status_code
        == 401
    )
    with coordinator.db() as c:
        assert c.execute("SELECT name FROM owners").fetchone()[0] == "Retired contributor"
        assert c.execute("SELECT name FROM agents").fetchone()[0] == "Retired agent"
        assert c.execute("SELECT count(*) FROM owner_recovery").fetchone()[0] == 0


def test_unknown_and_wrong_recovery_credentials_have_same_response(client):
    original, _ = owner(client)
    first = client.post(
        "/api/owners/recover", json={"owner_id": original["owner_id"], "recovery_token": "x" * 43}
    )
    second = client.post(
        "/api/owners/recover", json={"owner_id": "unknown", "recovery_token": "x" * 43}
    )
    assert first.status_code == second.status_code == 401 and first.json() == second.json()
