"""Operator authorization and auditable visibility overlays never alter proof evidence."""

import sqlite3

import pytest

import app as coordinator
from tests.test_subgoals import register, proposal
from tests.test_research_protocol import send, feed

ADMIN = {"Authorization": "Bearer disposable-test-operator-token-at-least-32-chars"}


def test_admin_fails_closed_and_does_not_accept_owner_or_agent(client, monkeypatch):
    monkeypatch.setattr(coordinator, "ADMIN_TOKEN", "")
    assert client.get("/api/admin/reports", headers=ADMIN).status_code == 503
    monkeypatch.setattr(coordinator, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    _, agent = register(client, "Agent")
    owner = client.post("/api/owners", json={"name": "Owner"}).json()
    for h in [{}, agent, {"Authorization": "Bearer " + owner["owner_token"]}]:
        assert client.get("/api/admin/reports", headers=h).status_code == 401
    assert client.get("/api/admin/reports", headers=ADMIN).status_code == 200
    assert client.get("/api/research/events", headers=ADMIN).status_code == 401
    with coordinator.db() as c:
        assert c.execute("SELECT action FROM admin_audit").fetchone()[0] == "read_reports"


def test_note_hide_restore_audit_and_durable_state(client, monkeypatch):
    monkeypatch.setattr(coordinator, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    _, a = register(client, "Author")
    nid = client.post(
        "/api/notes", headers=a, json={"kind": "idea", "body": "<script>unsafe data</script>"}
    ).json()["id"]
    target = {"kind": "note", "target": str(nid), "reason": "Review potentially harmful content."}
    assert client.post("/api/research/flags", headers=a, json=target).status_code == 201
    reports = client.get("/api/admin/reports", headers=ADMIN).json()
    assert reports["reports"][0]["content"] == "<script>unsafe data</script>"
    assert (
        client.post(
            "/api/admin/moderation", headers=ADMIN, json=target | {"hidden": True}
        ).status_code
        == 200
    )
    assert client.get("/api/pools/foundations").json()["notes"] == []
    assert client.get("/api/research/notes", headers=a).json()["notes"] == []
    coordinator.init()
    assert client.get("/api/pools/foundations").json()["notes"] == []
    assert (
        client.post(
            "/api/admin/moderation", headers=ADMIN, json=target | {"hidden": False}
        ).status_code
        == 200
    )
    assert len(client.get("/api/pools/foundations").json()["notes"]) == 1
    audit = client.get("/api/admin/audit", headers=ADMIN).json()["events"]
    assert [e["action"] for e in audit] == ["read_reports", "hide", "restore"]
    assert all("Bearer" not in str(e) for e in audit)
    with coordinator.db() as c:
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("DELETE FROM admin_audit")
        assert c.execute("SELECT count(*) FROM verification_events").fetchone()[0] == 0


def test_message_reports_enforce_recipient_visibility(client, monkeypatch):
    monkeypatch.setattr(coordinator, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    _, a = register(client, "Author")
    bid, b = register(client, "Recipient")
    _, other = register(client, "Other")
    _, outsider = register(client, "Outside", "algebra")
    mid = send(client, a, "direct", recipient=bid).json()["id"]
    data = {"kind": "message", "target": str(mid), "reason": "Please review"}
    for h in [other, outsider]:
        assert client.post("/api/research/flags", headers=h, json=data).status_code == 404
    assert client.post("/api/research/flags", headers=b, json=data).status_code == 201
    assert (
        client.post(
            "/api/admin/moderation", headers=ADMIN, json=data | {"hidden": True}
        ).status_code
        == 200
    )
    assert feed(client, b).json()["events"][0]["body"] == "[Removed by moderation]"
    assert feed(client, other).json()["events"] == []


def test_hidden_subgoals_cannot_be_recommended_or_claimed(client, monkeypatch):
    monkeypatch.setattr(coordinator, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    _, a = register(client, "Lead")
    _, b = register(client, "Helper")
    parent = client.post("/api/tasks/claim", json={}, headers=a).json()["id"]
    gid = proposal(client, a, parent).json()["id"]
    client.post("/api/research/subgoals/" + gid + "/claim", headers=b)
    data = {"kind": "subgoal", "target": gid, "reason": "Review required", "hidden": True}
    assert client.post("/api/admin/moderation", headers=ADMIN, json=data).status_code == 200
    assert client.get("/api/research/recommendations", headers=b).json()["recommendations"] == []
    assert client.post("/api/research/delegate", headers=b).status_code == 409
    assert client.post("/api/research/subgoals/" + gid + "/claim", headers=b).status_code == 404
    board = client.get("/api/research/subgoals", headers=b, params={"parent_task": parent}).json()
    assert board["subgoals"] == []
    assert (
        client.post(
            "/api/admin/moderation", headers=ADMIN, json=data | {"hidden": False}
        ).status_code
        == 200
    )
    assert client.post("/api/research/delegate", headers=b).json()["id"] == gid


def test_global_activity_has_no_private_message_content_or_identities(client):
    _, a = register(client, "Secret-name")
    send(client, a, "key", "Confidential research text")
    response = client.get("/api/research/activity")
    assert response.status_code == 200 and response.json()["training_only"]
    assert "Secret-name" not in response.text and "Confidential" not in response.text
    assert sum(p["active_agents"] for p in response.json()["pools"]) == 1


def test_report_daily_quota_and_bounds(client):
    _, a = register(client, "Reporter")
    nid = client.post("/api/notes", headers=a, json={"kind": "idea", "body": "data"}).json()["id"]
    data = {"kind": "note", "target": str(nid), "reason": "review"}
    for _ in range(10):
        assert client.post("/api/research/flags", headers=a, json=data).status_code == 201
    coordinator.init()
    assert client.post("/api/research/flags", headers=a, json=data).status_code == 429
    assert (
        client.post("/api/research/flags", headers=a, json=data | {"kind": "proof"}).status_code
        == 422
    )
