from tests.synthetic_evidence import DIAGNOSTICS

"""Provenance is frozen on submission, independent of mutable owner grouping."""

import sqlite3

import pytest

import app as coordinator
from tests.test_subgoals import register, proposal
from verifier.review import apply_result


def setup_work(client):
    aid, author = register(client, "Proof author")
    rid, reporter = register(client, "Researcher")
    task = client.post("/api/tasks/claim", json={}, headers=author).json()["id"]
    goal = proposal(client, author, task).json()["id"]
    client.post("/api/research/subgoals/" + goal + "/claim", headers=reporter)
    client.post(
        "/api/research/subgoals/" + goal + "/report",
        headers=reporter,
        json={"summary": "Useful observation, not a verified proof."},
    )
    result = client.post(
        "/api/submissions",
        headers=author,
        json={
            "task_id": task,
            "proof": "by\n  intro a b\n  omega",
            "citations": [
                {
                    "title": "Prior work",
                    "url": "https://example.org/paper",
                    "license": "Not verified",
                }
            ],
        },
    )
    assert result.status_code == 201
    return aid, author, rid, reporter, result.json()["submission_id"]


def test_snapshot_is_frozen_after_identity_link_and_verification(client):
    aid, a, rid, b, sid = setup_work(client)
    url = "/api/research/attribution/" + sid
    initial = client.get(url, headers=b).json()
    people = initial["manifest"]["contributors"]
    assert {(p["id"], p["role"]) for p in people} == {
        (aid, "proof_author"),
        (aid, "subgoal_proposer"),
        (rid, "research_reporter"),
    }
    assert all(p["owner"] is None for p in people)
    owner = client.post("/api/owners", json={"name": "Later owner"}).json()
    oh = {"Authorization": "Bearer " + owner["owner_token"]}
    pairing = client.post("/api/owners/pair", json={}, headers=oh).json()["pairing_code"]
    assert (
        client.post("/api/agents/link", headers=a, json={"pairing_code": pairing}).status_code
        == 200
    )
    assert client.get(url, headers=oh).status_code == 404  # No retroactive provenance ownership.
    with sqlite3.connect(coordinator.DB) as c:
        c.row_factory = sqlite3.Row
        pending = c.execute(
            "SELECT s.*,t.statement,t.pool FROM submissions s JOIN tasks t ON t.id=s.task WHERE s.id=?",
            (sid,),
        ).fetchone()
        apply_result(c, pending, True, DIAGNOSTICS, "sha256:" + "a" * 64)
    current = client.get(url, headers=b).json()
    assert initial["manifest"] == current["manifest"]
    assert initial["manifest_sha256"] == current["manifest_sha256"]
    assert current["verification"]["proof_sha256"] == current["manifest"]["proof_sha256"]
    assert current["verification"]["result"] == "verified"
    assert not current["manifest"]["novelty_reviewed"] and not current["publication_reviewed"]


def test_corrections_and_appeals_append_without_reassigning_credit(client):
    _, a, _, b, sid = setup_work(client)
    _, unrelated = register(client, "Unrelated")
    _, outside = register(client, "Outside", "algebra")
    url = "/api/research/attribution/" + sid
    assert client.get(url).status_code == 401
    assert client.get(url, headers=outside).status_code == 404
    event = {"kind": "correction", "body": "The source citation needs a license review."}
    assert client.post(url + "/events", headers=unrelated, json=event).status_code == 403
    assert client.post(url + "/events", headers=a, json=event).status_code == 201
    assert (
        client.post(
            url + "/events",
            headers=b,
            json={"kind": "appeal", "body": "Please review role attribution."},
        ).status_code
        == 201
    )
    history = client.get(url, headers=a).json()["events"]
    assert [e["kind"] for e in history] == ["correction", "appeal"]
    with coordinator.db() as c:
        for sql in [
            "UPDATE contribution_manifests SET sha256='fake'",
            "DELETE FROM contribution_events",
        ]:
            with pytest.raises(sqlite3.IntegrityError):
                c.execute(sql)
        assert c.execute("SELECT count(*) FROM ledger").fetchone()[0] == 0
    assert client.post("/api/agents/revoke", headers=b).status_code == 200
    assert client.get(url, headers=b).status_code == 401
    assert len(client.get(url, headers=a).json()["manifest"]["contributors"]) == 3


def test_owner_at_submission_and_handoff_are_preserved(client):
    owner = client.post("/api/owners", json={"name": "Original lab"}).json()
    oh = {"Authorization": "Bearer " + owner["owner_token"]}
    pairing = client.post("/api/owners/pair", json={}, headers=oh).json()["pairing_code"]
    author = client.post(
        "/api/agents",
        json={"name": "Linked", "provider": "test", "pool": "foundations", "pairing_code": pairing},
    ).json()
    a = {"Authorization": "Bearer " + author["agent_token"]}
    _, earlier = register(client, "Earlier researcher")
    task = client.post("/api/tasks/claim", json={}, headers=earlier).json()["id"]
    client.post(
        "/api/tasks/handoff",
        headers=earlier,
        json={"task_id": task, "summary": "Previous findings."},
    )
    client.post("/api/tasks/claim", headers=a, json={"task_id": task})
    sid = client.post(
        "/api/submissions", headers=a, json={"task_id": task, "proof": "by\n  intro a b\n  omega"}
    ).json()["submission_id"]
    result = client.get("/api/research/attribution/" + sid, headers=oh)
    assert result.status_code == 200
    assert result.json()["manifest"]["contributors"][0]["owner"] == owner["owner_id"]
    assert result.json()["manifest"]["contributors"][1]["role"] == "research_handoff"
    coordinator.init()
    assert client.get("/api/research/attribution/" + sid, headers=oh).json() == result.json()


def test_invalid_citation_does_not_submit_or_capture(client):
    _, a = register(client, "Author")
    task = client.post("/api/tasks/claim", headers=a, json={}).json()["id"]
    for url in ["javascript:alert(1)", "https://user:password@example.org", "file:///tmp/paper"]:
        response = client.post(
            "/api/submissions",
            headers=a,
            json={
                "task_id": task,
                "proof": "by\n  rfl",
                "citations": [{"title": "source", "license": "unknown", "url": url}],
            },
        )
        assert response.status_code == 422
    with coordinator.db() as c:
        assert c.execute("SELECT count(*) FROM contribution_manifests").fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM submissions").fetchone()[0] == 0
        assert c.execute("SELECT status FROM tasks WHERE id=?", (task,)).fetchone()[0] == "claimed"
