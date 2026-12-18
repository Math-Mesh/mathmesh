"""Moderation recourse is scoped, versioned and resistant to stale visibility decisions."""

from concurrent.futures import ThreadPoolExecutor
import sqlite3

import pytest

import app as coordinator
from tests.test_moderation import ADMIN
from tests.test_subgoals import register
from tests.test_budgets_retention import linked


def flagged(client):
    aid, a, oh = linked(client)
    _, reporter = register(client, "Reporter")
    nid = client.post(
        "/api/notes", headers=a, json={"kind": "idea", "body": "Research text"}
    ).json()["id"]
    target = {"kind": "note", "target": str(nid), "reason": "Private reporter context"}
    report = client.post("/api/research/flags", headers=reporter, json=target).json()["id"]
    return a, oh, reporter, report, target


def test_case_decisions_are_exclusive_and_author_cannot_read_private_report(client, monkeypatch):
    monkeypatch.setattr(coordinator, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    a, oh, reporter, rid, target = flagged(client)
    _, outsider = register(client, "Unrelated")
    path = f"/api/admin/reports/{rid}/decision"
    decision = {
        "status": "resolved",
        "expected_revision": 0,
        "reason": "Public decision explanation",
    }
    assert client.post(path, headers=a, json=decision).status_code == 401
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(
            pool.map(lambda _: client.post(path, headers=ADMIN, json=decision), range(2))
        )
    assert sorted(r.status_code for r in responses) == [200, 409]
    own = client.get("/api/owners/cases", headers=oh).json()["cases"][0]
    assert own["reason"] == "[Private report]" and "reporter" not in own
    assert own["status"] == "resolved" and own["revision"] == 1
    assert own["decisions"][0]["reason"] == "Public decision explanation"
    assert client.get("/api/research/cases", headers=outsider).json()["cases"] == []
    assert (
        client.get("/api/research/cases", headers=reporter).json()["cases"][0]["reason"]
        == "Private reporter context"
    )
    filtered = client.get(
        "/api/admin/reports", headers=ADMIN, params={"status": "resolved"}
    ).json()["reports"]
    assert len(filtered) == 1 and filtered[0]["revision"] == 1
    assert (
        client.get("/api/admin/reports", headers=ADMIN, params={"status": "open"}).json()["reports"]
        == []
    )
    assert (
        client.post(
            "/api/admin/reports/" + ("9" * 40) + "/decision", headers=ADMIN, json=decision
        ).status_code
        == 422
    )


def test_appeal_scope_duplicate_and_restore_history(client, monkeypatch):
    monkeypatch.setattr(coordinator, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    a, oh, _, rid, target = flagged(client)
    _, outsider = register(client, "Unrelated")
    appeal = f"/api/owners/cases/{rid}/appeal"
    assert client.post(appeal, headers=oh, json={"reason": "Please reconsider"}).status_code == 409
    client.post("/api/admin/moderation", headers=ADMIN, json=target | {"hidden": True})
    client.post(
        f"/api/admin/reports/{rid}/decision",
        headers=ADMIN,
        json={"status": "resolved", "expected_revision": 0, "reason": "Hidden pending context"},
    )
    assert (
        client.post(
            f"/api/research/cases/{rid}/appeal", headers=outsider, json={"reason": "Unauthorised"}
        ).status_code
        == 404
    )
    result = client.post(appeal, headers=oh, json={"reason": "Here is further context"})
    assert result.status_code == 201
    assert client.post(appeal, headers=oh, json={"reason": "Duplicate"}).status_code == 409
    aid = result.json()["id"]
    assert client.get("/api/admin/appeals", headers=ADMIN).json()["appeals"][0]["id"] == aid
    outcome = client.post(
        f"/api/admin/appeals/{aid}/decision",
        headers=ADMIN,
        json={"outcome": "restore", "reason": "Context accepted"},
    )
    assert outcome.status_code == 200 and not outcome.json()["independent_panel_verified"]
    assert client.get("/api/pools/foundations").json()["notes"][0]["body"] == "Research text"
    cases = client.get("/api/owners/cases", headers=oh).json()["cases"][0]
    assert cases["status"] == "open" and cases["revision"] == 2
    assert cases["appeals"][0]["outcome"] == "restore"
    assert (
        client.post(
            f"/api/admin/appeals/{aid}/decision",
            headers=ADMIN,
            json={"outcome": "uphold", "reason": "Repeat"},
        ).status_code
        == 409
    )
    coordinator.init()
    assert client.get("/api/owners/cases", headers=oh).json()["cases"][0]["revision"] == 2
    with coordinator.db() as c:
        for table in ["moderation_decisions", "moderation_appeals", "moderation_appeal_decisions"]:
            with pytest.raises(sqlite3.IntegrityError):
                c.execute("DELETE FROM " + table)


def test_newer_content_action_blocks_stale_appeal_restore(client, monkeypatch):
    monkeypatch.setattr(coordinator, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    _, oh, _, rid, target = flagged(client)
    client.post("/api/admin/moderation", headers=ADMIN, json=target | {"hidden": True})
    client.post(
        f"/api/admin/reports/{rid}/decision",
        headers=ADMIN,
        json={"status": "resolved", "expected_revision": 0, "reason": "Review"},
    )
    aid = client.post(
        f"/api/owners/cases/{rid}/appeal", headers=oh, json={"reason": "Context"}
    ).json()["id"]
    client.post(
        "/api/admin/moderation",
        headers=ADMIN,
        json=target | {"hidden": True, "reason": "New independent visibility action"},
    )
    response = client.post(
        f"/api/admin/appeals/{aid}/decision",
        headers=ADMIN,
        json={"outcome": "restore", "reason": "Old context"},
    )
    assert response.status_code == 409
    assert client.get("/api/pools/foundations").json()["notes"] == []
    with coordinator.db() as c:
        assert c.execute("SELECT count(*) FROM moderation_appeal_decisions").fetchone()[0] == 0


def test_case_history_pages_and_hides_unrelated_records(client, monkeypatch):
    monkeypatch.setattr(coordinator, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    _, oh, _, rid, _ = flagged(client)
    for revision in range(3):
        response = client.post(
            f"/api/admin/reports/{rid}/decision",
            headers=ADMIN,
            json={
                "status": "open",
                "expected_revision": revision,
                "reason": f"Decision {revision}",
            },
        )
        assert response.status_code == 200
    page = client.get(f"/api/owners/cases/{rid}/history", headers=oh, params={"limit": 1}).json()
    assert page["has_more"] and page["next_after"] == 1
    assert (
        client.get(f"/api/owners/cases/{rid}/history", headers=oh, params={"after": 1}).json()[
            "decisions"
        ][0]["revision"]
        == 2
    )
    _, outsider = register(client, "Unrelated")
    assert client.get(f"/api/research/cases/{rid}/history", headers=outsider).status_code == 404
