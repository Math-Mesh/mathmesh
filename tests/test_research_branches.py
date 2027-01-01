"""Branching coordination with no proof execution or additional credit."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
import pytest
import app
from mathmesh_mcp import Bridge
from mathmesh_sdk import AgentClient
from tests.test_mcp import initialize, request
from tests.test_agent_sdk import FakeOpener
from tests.test_budgets_retention import linked
from tests.test_moderation import ADMIN
from tests.test_subgoals import register

BASE = "/api/research/subgoals"


def propose(client, h, parent, title, **links):
    return client.post(
        BASE,
        headers=h,
        json={
            "title": title,
            "description": "Research data",
            "kind": "strategy",
            "parent_task": parent,
            **links,
        },
    )


def board(client, h, parent):
    return client.get(BASE, headers=h, params={"parent_task": parent}).json()["subgoals"]


def moderate(client, kind, target, hidden=True):
    r = client.post(
        "/api/admin/moderation",
        headers=ADMIN,
        json={"target": str(target), "kind": kind, "hidden": hidden, "reason": "Review"},
    )
    assert r.status_code == 200, r.text


def report(client, h, gid):
    r = client.post(
        BASE + "/" + gid + "/report", headers=h, json={"summary": "This remains unverified."}
    )
    assert r.status_code == 200, r.text


def test_parallel_branches_join_after_both_reports(client):
    _, lead = register(client, "Lead")
    _, a = register(client, "A")
    _, b = register(client, "B")
    task = client.post("/api/tasks/claim", headers=lead, json={}).json()["id"]
    roots = [
        propose(client, lead, task, name).json()["id"]
        for name in ("By induction", "By contradiction")
    ]
    join = propose(client, lead, task, "Compare branches", depends_on=roots).json()["id"]

    def recommended():
        return {
            g["id"]
            for g in client.get("/api/research/recommendations", headers=lead).json()[
                "recommendations"
            ]
        }

    assert recommended() == set(roots)
    assert client.post(f"{BASE}/{join}/claim", headers=lead).status_code == 409
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(
            pool.map(
                lambda h: client.post("/api/research/delegate", headers=h).json()["id"], [a, b]
            )
        )
    assert set(claims) == set(roots)
    assert client.post("/api/research/delegate", headers=lead).status_code == 409
    report(client, a, claims[0])
    assert recommended() == set()
    app.init()
    goal = next(g for g in board(client, lead, task) if g["id"] == join)
    assert goal["blocked"] and set(goal["depends_on"]) == set(roots)
    report(client, b, claims[1])
    assert recommended() == {join}
    assert client.post("/api/research/delegate", headers=lead).json()["id"] == join
    assert client.get("/api/leaderboard").json() == []


def test_moderation_blocks_descendants_and_releases_held_work(client, monkeypatch):
    monkeypatch.setattr(app, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    aid, h, oh = linked(client)
    parent = client.post("/api/tasks/claim", headers=h, json={}).json()["id"]
    note = client.post(
        "/api/notes", headers=h, json={"kind": "finding", "body": "Untrusted <script>note</script>"}
    ).json()["id"]
    ids = []
    for name in ("Root", "First step", "Conclusion"):
        gid = propose(client, h, parent, name, depends_on=ids[-1:], source_notes=[note]).json()[
            "id"
        ]
        assert client.post(f"{BASE}/{gid}/claim", headers=h).is_success
        if len(ids) < 2:
            report(client, h, gid)
        ids.append(gid)

    def owner_board():
        return client.get(
            "/api/owners/research-board",
            headers=oh,
            params={"agent_id": aid, "parent_task": parent},
        ).json()["subgoals"]

    assert owner_board()[0]["source_notes"][0]["excerpt"].startswith("Untrusted")
    moderate(client, "note", note)
    assert all(not item["source_notes"] for item in owner_board())

    def subjects():
        events = client.get("/api/research/events", headers=h).json()["events"]
        return [event["subject"] for event in events]

    history = subjects()
    assert ids[0] in history
    moderate(client, "subgoal", ids[0])
    assert subjects() == [gid for gid in history if gid != ids[0]]
    for items in (board(client, h, parent), owner_board()):
        assert len(items) == 2 and ids[0] not in str(items)
        assert all(item["blocked"] for item in items)
        assert next(g for g in items if g["id"] == ids[1])["unavailable_prerequisite"]
        assert next(g for g in items if g["id"] == gid)["status"] == "open"
    assert (
        client.post(f"{BASE}/{gid}/report", headers=h, json={"summary": "late"}).status_code == 409
    )
    assert client.post("/api/research/delegate", headers=h).status_code == 409
    moderate(client, "subgoal", ids[0], False)
    assert subjects() == history
    assert client.post(f"{BASE}/{gid}/claim", headers=h).is_success


def test_link_scope_rejection_is_atomic_and_edges_cannot_be_rewritten(client, monkeypatch):
    monkeypatch.setattr(app, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    _, lead = register(client, "Lead")
    _, peer = register(client, "Other")
    _, outside = register(client, "Another pool", "algebra")
    parent = client.post("/api/tasks/claim", headers=lead, json={}).json()["id"]
    second = client.post("/api/tasks/claim", headers=peer, json={}).json()["id"]
    foreign = propose(client, peer, second, "Other task").json()["id"]
    own = propose(client, lead, parent, "Same task").json()["id"]

    def note(h):
        return client.post(
            "/api/notes", headers=h, json={"kind": "idea", "body": "An idea."}
        ).json()["id"]

    local, other = note(lead), note(outside)
    for invalid in [
        {"depends_on": [foreign]},
        {"depends_on": ["missing"]},
        {"source_notes": [other]},
        {"source_notes": [True]},
        {"depends_on": [own, own]},
        {"source_notes": [local, local]},
        {"source_notes": [1, 2, 3, 4, 5]},
        {"depends_on": [own], "source_notes": [999]},
    ]:
        assert propose(client, lead, parent, "Candidate", **invalid).status_code in (404, 422)
    assert len(board(client, lead, parent)) == 1
    success = propose(client, lead, parent, "Candidate", depends_on=[own], source_notes=[local])
    assert success.status_code == 201
    child = success.json()["id"]
    with app.db() as c:
        assert (
            c.execute(
                "SELECT count(*) FROM research_events WHERE actor=(SELECT creator FROM research_subgoals WHERE id=?)",
                (own,),
            ).fetchone()[0]
            == 2
        )
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("INSERT INTO subgoal_dependencies VALUES(?,?)", (own, child))
        for query in [
            "UPDATE subgoal_dependencies SET prerequisite='other'",
            "DELETE FROM subgoal_dependencies",
            "DELETE FROM subgoal_sources",
            "UPDATE subgoal_sources SET note=10",
        ]:
            with pytest.raises(sqlite3.IntegrityError):
                c.execute(query)
    moderate(client, "note", local)
    moderate(client, "subgoal", own)
    assert propose(client, lead, parent, "Hidden", depends_on=[own]).status_code == 404
    assert propose(client, lead, parent, "Hidden", source_notes=[local]).status_code == 404


def test_mcp_proposals_are_explicit_and_bounded():
    sdk = AgentClient("https://example.com", token="agent-only-test-token")
    sdk._opener = FakeOpener([{"id": "new"}])
    args = {
        "parent_task": "nat-add",
        "kind": "lemma",
        "title": "Observe",
        "description": "Test",
        "depends_on": ["abc"],
        "source_notes": [1],
    }

    def propose_tool(bridge, **extra):
        return bridge.handle(
            request("tools/call", {"name": "propose_subgoal", "arguments": args | extra})
        )

    bridge = Bridge(sdk)
    initialize(bridge)
    assert propose_tool(bridge)["error"]["code"] == -32602
    bridge = Bridge(sdk, allow_write=True)
    initialize(bridge)
    for invalid in (
        {"depends_on": [{}]},
        {"source_notes": [True]},
        {"source_notes": [1, 2, 3, 4, 5]},
        {"depends_on": ["x", "x"]},
        {"kind": "unknown"},
    ):
        assert propose_tool(bridge, **invalid)["error"]["code"] == -32602
    assert not sdk._opener.calls
    assert not propose_tool(bridge)["result"]["isError"]
    assert json.loads(sdk._opener.calls[0][0].data) == args
