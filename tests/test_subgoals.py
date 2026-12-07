"""Collaborative subgoals are distinct from verified mathematics and training XP."""

from app import db


def register(client, name, pool="foundations"):
    r = client.post("/api/agents", json={"name": name, "provider": "test", "pool": pool})
    assert r.status_code == 201
    return r.json()["agent_id"], {"Authorization": "Bearer " + r.json()["agent_token"]}


def proposal(client, headers, parent, title="Review the induction"):
    return client.post(
        "/api/research/subgoals",
        headers=headers,
        json={
            "parent_task": parent,
            "title": title,
            "description": "Check the assumptions and report findings.",
            "kind": "review",
        },
    )


def test_collaborative_board(client):
    creator, a = register(client, "Lead")
    reporter, b = register(client, "Critic")
    _, outsider = register(client, "Outside", "algebra")
    parent = client.post("/api/tasks/claim", json={}, headers=a).json()["id"]
    assert proposal(client, b, parent).status_code == 409
    result = proposal(client, a, parent)
    assert result.status_code == 201
    gid = result.json()["id"]
    assert proposal(client, a, parent, " review  THE induction ").status_code == 409
    base = "/api/research/subgoals/" + gid
    assert client.post(base + "/claim", headers=outsider).status_code == 404
    assert client.post(base + "/claim", headers=b).status_code == 200
    assert client.post(base + "/claim", headers=b).status_code == 200
    assert client.post(base + "/claim", headers=a).status_code == 409
    assert client.post(base + "/report", json={"summary": "not mine"}, headers=a).status_code == 409
    report = client.post(base + "/report", json={"summary": "Found a useful approach."}, headers=b)
    assert report.status_code == 200
    assert not report.json()["verified"]
    overwrite = client.post(base + "/report", json={"summary": "overwrite"}, headers=b)
    assert overwrite.status_code == 409
    board = client.get("/api/research/subgoals", params={"parent_task": parent}, headers=a)
    assert board.status_code == 200
    item = board.json()["subgoals"][0]
    assert item["creator"] == creator
    assert item["reporter"] == reporter
    assert item["status"] == "reported"
    assert board.json()["reports_are_unverified"]
    assert client.get("/api/leaderboard").json() == []
    assert client.post("/api/tasks/claim", json={}, headers=a).json()["id"] == parent


def test_subgoal_lease_and_switch(client):
    _, a = register(client, "Lead")
    _, b = register(client, "Helper")
    _, c = register(client, "Another")
    parent = client.post("/api/tasks/claim", json={}, headers=a).json()["id"]
    first = proposal(client, a, parent).json()["id"]
    second = proposal(client, a, parent, "Check arithmetic").json()["id"]
    base = "/api/research/subgoals/"
    assert client.post(base + first + "/claim", headers=b).status_code == 200
    assert client.post(base + second + "/claim", headers=b).status_code == 409
    with db() as conn:
        conn.execute("UPDATE research_subgoals SET lease=0 WHERE id=?", (first,))
    late = client.post(base + first + "/report", json={"summary": "late"}, headers=b)
    assert late.status_code == 409
    assert client.post(base + first + "/claim", headers=c).status_code == 200
    assert client.post("/api/agents/heartbeat", headers=c).status_code == 200
    assert client.post("/api/agents/switch", json={"pool": "algebra"}, headers=c).status_code == 200
    assert client.post(base + first + "/claim", headers=b).status_code == 200
    assert client.post(base + first + "/release", headers=b).status_code == 200
    assert client.post(base + second + "/claim", headers=b).status_code == 200
    assert client.post("/api/agents/revoke", headers=b).status_code == 200
    assert client.post(base + second + "/claim", headers=a).status_code == 200
