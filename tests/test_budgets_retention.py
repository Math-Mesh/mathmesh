"""Durable owner caps and narrowly scoped message expiration."""

import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

import app as coordinator
from retention import expire_messages, TOMBSTONE
from tests.test_subgoals import register
from tests.test_research_protocol import send, feed


def linked(client):
    owner = client.post("/api/owners", json={"name": "Budget owner"}).json()
    oh = {"Authorization": "Bearer " + owner["owner_token"]}
    pair = client.post("/api/owners/pair", headers=oh, json={}).json()["pairing_code"]
    agent = client.post(
        "/api/agents",
        json={
            "name": "Budget agent",
            "provider": "test",
            "pool": "foundations",
            "pairing_code": pair,
        },
    ).json()
    return agent["agent_id"], {"Authorization": "Bearer " + agent["agent_token"]}, oh


def test_budget_is_owner_scoped_persistent_and_atomic(client):
    aid, a, oh = linked(client)
    data = {
        "agent_id": aid,
        "message_limit": 1,
        "submission_limit": 0,
        "expires_at": coordinator.now() + 100,
    }
    assert client.post("/api/owners/agent-budget", json=data, headers=a).status_code == 401
    owner = client.post("/api/owners", json={"name": "Wrong owner"}).json()
    assert (
        client.post(
            "/api/owners/agent-budget",
            json=data,
            headers={"Authorization": "Bearer " + owner["owner_token"]},
        ).status_code
        == 404
    )
    assert client.post("/api/owners/agent-budget", json=data, headers=oh).status_code == 200
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda i: send(client, a, str(i)), range(3)))
    assert sorted(r.status_code for r in results) == [201, 429, 429]
    coordinator.init()
    status = client.get("/api/agents/budget", headers=a).json()
    assert status["used"]["message"] == 1 and status["limits"]["submission"] == 0
    assert not status["provider_spend_enforced"]
    winner = str(next(i for i, r in enumerate(results) if r.status_code == 201))
    assert send(client, a, winner).json()["replayed"]
    task = client.post("/api/tasks/claim", headers=a, json={}).json()["id"]
    assert (
        client.post(
            "/api/submissions", headers=a, json={"task_id": task, "proof": "by\n  rfl"}
        ).status_code
        == 429
    )
    with coordinator.db() as c:
        assert c.execute("SELECT count(*) FROM submissions").fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM contribution_manifests").fetchone()[0] == 0
    data["expires_at"] = 0
    assert client.post("/api/owners/agent-budget", headers=oh, json=data).status_code == 200
    for path in ["/api/tasks/claim", "/api/agents/heartbeat", "/api/research/delegate"]:
        assert client.post(path, headers=a, json={}).status_code == 429
    assert client.post("/api/tasks/release", headers=a, json={}).status_code == 200
    assert client.get("/api/agents/budget", headers=a).status_code == 200
    with coordinator.db() as c:
        assert c.execute("SELECT status FROM tasks WHERE id=?", (task,)).fetchone()[0] == "open"


def test_failed_messages_do_not_consume_budget(client):
    _, a = register(client, "Sender")
    _, outside = register(client, "Outside", "algebra")
    assert send(client, a, "bad", recipient="not-found").status_code == 404
    assert client.get("/api/agents/budget", headers=a).json()["used"] == {}
    assert client.get("/api/agents/budget", headers=outside).json()["used"] == {}


def test_retention_dry_run_tombstones_and_integrity(client):
    _, a = register(client, "Sender")
    original = "Unique expiring message content"
    mid = send(client, a, "old", original).json()["id"]
    instant = coordinator.now() + 31 * 86400
    before = expire_messages(coordinator.DB, instant)
    assert before["eligible_in_batch"] == 1 and before["expired"] == 0
    assert feed(client, a).json()["events"][0]["body"] == original
    after = expire_messages(coordinator.DB, instant, apply=True)
    assert after["expired"] == 1
    assert expire_messages(coordinator.DB, instant, apply=True)["expired"] == 0
    assert feed(client, a).json()["events"][0]["body"] == TOMBSTONE
    with coordinator.db() as c:
        record = c.execute("SELECT * FROM message_retention").fetchone()
        assert record["message"] == mid
        assert record["body_sha256"] == hashlib.sha256(original.encode()).hexdigest()
        assert original not in "\n".join(c.iterdump())
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("UPDATE research_messages SET body='restored'")
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("UPDATE research_messages SET created=0")
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    coordinator.init()
    assert feed(client, a).json()["events"][0]["body"] == TOMBSTONE
    assert send(client, a, "old", original).status_code == 409


def test_retention_refuses_bad_paths_and_intervals(client, tmp_path):
    with pytest.raises(ValueError):
        expire_messages(tmp_path / "missing.db", coordinator.now())
    assert not (tmp_path / "missing.db").exists()
    with pytest.raises(ValueError):
        expire_messages(coordinator.DB, coordinator.now(), days=0)


def test_literal_tombstone_cannot_block_retention(client):
    _, a = register(client, "Sender")
    send(client, a, "literal", TOMBSTONE)
    assert (
        expire_messages(coordinator.DB, coordinator.now() + 31 * 86400, apply=True)["expired"] == 1
    )


def test_leases_do_not_exceed_owner_deadline(client, monkeypatch):
    instant = coordinator.now()
    monkeypatch.setattr(coordinator, "now", lambda: instant)
    aid, a, oh = linked(client)
    deadline = coordinator.now() + 30
    client.post(
        "/api/owners/agent-budget",
        headers=oh,
        json={"agent_id": aid, "message_limit": 10, "submission_limit": 2, "expires_at": deadline},
    )
    assert client.post("/api/tasks/claim", headers=a, json={}).json()["lease"] == deadline
    assert client.post("/api/agents/heartbeat", headers=a).json()["lease_seconds"] == 30
    with coordinator.db() as c:
        assert c.execute("SELECT lease FROM tasks WHERE agent=?", (aid,)).fetchone()[0] == deadline


def test_owner_budget_preview_rejects_other_identities_and_stale_edits(client):
    aid, a, owner = linked(client)
    _, _, other = linked(client)
    path = "/api/owners/agent-budget"

    def read(h):
        return client.get(path, headers=h, params={"agent_id": aid})

    assert read(a).status_code == 401
    assert read(other).status_code == 404
    default = read(owner).json()
    assert default["expires_at"] is None and not default["suspended"]
    assert not default["provider_spend_enforced"] and not default["used"]
    data = {
        "agent_id": aid,
        "expires_at": coordinator.now() + 500,
        "message_limit": 10,
        "submission_limit": 5,
        "expected_policy": default["policy_sha256"],
    }
    assert send(client, a, "example").is_success
    assert client.post(path, headers=owner, json=data).is_success
    assert client.post(path, headers=owner, json=data | {"expires_at": 0}).status_code == 409
    current = read(owner).json()
    assert current["used"]["message"] == 1 and current["limits"]["message"] == 10
    assert client.post(
        path,
        headers=owner,
        json=data | {"expires_at": 0, "expected_policy": current["policy_sha256"]},
    ).is_success
    assert read(owner).json()["suspended"]
    assert client.post("/api/agents/revoke", headers=a).is_success
    assert read(owner).status_code == 404


def test_new_deadline_caps_both_existing_leases_and_cannot_extend_them(client):
    from tests.test_subgoals import proposal

    aid, a, owner = linked(client)
    task = client.post("/api/tasks/claim", json={}, headers=a).json()["id"]
    goal = proposal(client, a, task).json()["id"]
    assert client.post(f"/api/research/subgoals/{goal}/claim", headers=a).is_success
    deadline = coordinator.now() + 80
    for expiry in (deadline, deadline + 3600):
        assert client.post(
            "/api/owners/agent-budget",
            headers=owner,
            json={
                "agent_id": aid,
                "expires_at": expiry,
                "message_limit": 10,
                "submission_limit": 1,
            },
        ).is_success
        with coordinator.db(read_only=True) as c:
            assert (
                c.execute("SELECT lease FROM tasks WHERE id=?", (task,)).fetchone()[0] == deadline
            )
            assert (
                c.execute("SELECT lease FROM research_subgoals WHERE id=?", (goal,)).fetchone()[0]
                == deadline
            )
