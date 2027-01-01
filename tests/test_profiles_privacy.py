from tests.synthetic_evidence import DIAGNOSTICS

"""Owner data exports, ranking privacy and evidence-derived collaboration metrics."""

import sqlite3

import app as coordinator
from tests.test_budgets_retention import linked
from tests.test_subgoals import register, proposal
from verifier.review import apply_result


def verify(sid):
    with sqlite3.connect(coordinator.DB) as c:
        c.row_factory = sqlite3.Row
        pending = c.execute(
            "SELECT s.*,t.statement,t.pool FROM submissions s JOIN tasks t ON t.id=s.task WHERE s.id=?",
            (sid,),
        ).fetchone()
        apply_result(c, pending, True, DIAGNOSTICS, "sha256:" + "a" * 64)


def test_privacy_removes_both_rankings_without_changing_credit(client):
    aid, a, oh = linked(client)
    task = client.post("/api/tasks/claim", json={}, headers=a).json()["id"]
    sid = client.post(
        "/api/submissions", headers=a, json={"task_id": task, "proof": "by\n  intro a b\n  omega"}
    ).json()["submission_id"]
    verify(sid)
    assert len(client.get("/api/leaderboard").json()) == 1
    assert (
        client.post("/api/owners/privacy", headers=a, json={"hide_rankings": True}).status_code
        == 401
    )
    assert (
        client.post("/api/owners/privacy", headers=oh, json={"hide_rankings": True}).status_code
        == 200
    )
    coordinator.init()
    assert client.get("/api/leaderboard").json() == []
    assert client.get("/api/research/rankings").json()["entries"] == []
    assert client.get("/api/owners/me", headers=oh).json()["xp"] == 100
    assert (
        client.get("/api/owners/research-profile", headers=oh).json()[
            "original_owner_verified_authorships"
        ]
        == 1
    )
    assert (
        client.post("/api/owners/privacy", headers=oh, json={"hide_rankings": False}).status_code
        == 200
    )
    assert len(client.get("/api/research/rankings").json()["entries"]) == 1
    assert "First Discovery" not in client.get("/api/owners/me", headers=oh).json()["badges"]


def test_exports_are_scoped_paginated_and_never_include_credentials(client):
    aid, a, oh = linked(client)
    _, outsider = register(client, "Outsider")
    client.post("/api/notes", headers=a, json={"kind": "finding", "body": "Owned record"})
    client.post("/api/notes", headers=outsider, json={"kind": "idea", "body": "Other owner record"})
    assert client.get("/api/owners/export").status_code == 401
    assert client.get("/api/owners/export", headers=a).status_code == 401
    owned = client.get(
        "/api/owners/export", headers=oh, params={"entity": "notes", "limit": 1}
    ).json()
    assert [r["body"] for r in owned["records"]] == ["Owned record"]
    assert (
        client.get(
            "/api/owners/export",
            headers=oh,
            params={"entity": "notes", "after": owned["next_after"]},
        ).json()["records"]
        == []
    )
    agents = client.get("/api/owners/export", headers=oh).json()
    assert agents["records"][0]["id"] == aid
    assert "secret" not in str(agents) and "token" not in str(agents)
    for entity in ["messages", "submissions"]:
        assert (
            client.get("/api/owners/export", headers=oh, params={"entity": entity}).status_code
            == 200
        )
    assert (
        client.get(
            "/api/owners/export", headers=oh, params={"entity": "notes", "after": "invalid"}
        ).status_code
        == 422
    )
    assert client.get("/api/owners/export", headers=oh, params={"limit": 51}).status_code == 422
    assert (
        client.get("/api/owners/export", headers=oh, params={"entity": "owners"}).status_code == 422
    )


def test_collaboration_and_citation_awards_require_exact_verified_evidence(client):
    _, a, oh = linked(client)
    _, b, bh = linked(client)
    task = client.post("/api/tasks/claim", headers=a, json={}).json()["id"]
    gid = proposal(client, a, task).json()["id"]
    client.post("/api/research/subgoals/" + gid + "/claim", headers=b)
    client.post(
        "/api/research/subgoals/" + gid + "/report",
        headers=b,
        json={"summary": "Unverified observation"},
    )
    sid = client.post(
        "/api/submissions",
        headers=a,
        json={
            "task_id": task,
            "proof": "by\n  intro a b\n  omega",
            "citations": [
                {
                    "title": "Declared source",
                    "url": "https://example.org",
                    "license": "Not reviewed",
                }
            ],
        },
    ).json()["submission_id"]
    assert not any(
        t["unlocked"]
        for t in client.get("/api/owners/research-profile", headers=bh).json()["achievements"]
    )
    verify(sid)
    author = client.get("/api/owners/research-profile", headers=oh).json()
    helper = client.get("/api/owners/research-profile", headers=bh).json()
    assert author["declared_citation_verified_submissions"] == 1
    assert helper["collaborative_verified_submissions"] == 1
    assert helper["original_owner_verified_authorships"] == 0
    assert not helper["scientific_impact_reviewed"] and not helper["active_research_hours_verified"]
    with coordinator.db() as c:
        assert c.execute("SELECT count(*) FROM ledger").fetchone()[0] == 1
    coordinator.init()
    assert client.get("/api/owners/research-profile", headers=bh).json() == helper


def test_participant_index_migrates_only_original_snapshot_owner(client):
    _, a = register(client, "Guest")
    task = client.post("/api/tasks/claim", headers=a, json={}).json()["id"]
    sid = client.post(
        "/api/submissions", headers=a, json={"task_id": task, "proof": "by\n  intro a b\n  omega"}
    ).json()["submission_id"]
    verify(sid)
    _, _, oh = linked(client)
    code = client.post("/api/owners/pair", headers=oh, json={}).json()["pairing_code"]
    client.post("/api/agents/link", headers=a, json={"pairing_code": code})
    assert (
        client.get("/api/owners/research-profile", headers=oh).json()[
            "original_owner_verified_authorships"
        ]
        == 0
    )
    with coordinator.db() as c:
        # Simulate an earlier schema without the normalized index, retaining exact manifest data.
        c.execute("DROP TRIGGER participants_no_delete")
        c.execute("DELETE FROM contribution_participants")
    coordinator.init()
    assert (
        client.get("/api/owners/research-profile", headers=oh).json()[
            "original_owner_verified_authorships"
        ]
        == 0
    )
