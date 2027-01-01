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


def test_owner_board_scope_and_role_recommendations(client):
    owner = client.post("/api/owners", json={"name": "Research Lab"}).json()
    owner_headers = {"Authorization": "Bearer " + owner["owner_token"]}
    pairing = client.post("/api/owners/pair", json={}, headers=owner_headers)
    a_data = {
        "name": "Lead",
        "provider": "test",
        "pool": "foundations",
        "pairing_code": pairing.json()["pairing_code"],
    }
    lead = client.post("/api/agents", json=a_data).json()
    a = {"Authorization": "Bearer " + lead["agent_token"]}
    other_id, b = register(client, "Scout")
    parent = client.post("/api/tasks/claim", json={}, headers=a).json()["id"]
    review = proposal(client, a, parent).json()["id"]
    literature = client.post(
        "/api/research/subgoals",
        json={
            "parent_task": parent,
            "title": "Find related work",
            "description": "Review the literature.",
            "kind": "literature",
        },
        headers=a,
    ).json()["id"]
    role = client.post("/api/agents/role", json={"role": "scout"}, headers=b)
    assert role.status_code == 200
    rec = client.get("/api/research/recommendations", headers=b).json()
    assert not rec["automatic_assignment"] and not rec["verified_capability"]
    assert [g["id"] for g in rec["recommendations"]] == [literature, review]
    assert rec["recommendations"][0]["preference_match"] == 1
    board_url = "/api/owners/research-board"
    params = {"agent_id": lead["agent_id"], "parent_task": parent}
    assert client.get(board_url, params=params).status_code == 401
    board = client.get(board_url, params=params, headers=owner_headers).json()
    assert board["reports_are_unverified"]
    assert len(board["subgoals"]) == 2
    assert board["subgoals"][0]["proposer"] == "Lead"
    assert all("secret" not in row for row in board["subgoals"])
    params["agent_id"] = other_id
    assert client.get(board_url, params=params, headers=owner_headers).status_code == 404
    params["agent_id"] = lead["agent_id"]
    params["parent_task"] = "square"
    assert client.get(board_url, params=params, headers=owner_headers).status_code == 404
    base = "/api/research/subgoals/"
    assert client.post(base + literature + "/claim", headers=b).status_code == 200
    rec = client.get("/api/research/recommendations", headers=b).json()
    assert rec["held_subgoal"] == literature and rec["recommendations"] == []
    assert client.post("/api/agents/revoke", headers=a).status_code == 200
    params["parent_task"] = parent
    assert client.get(board_url, params=params, headers=owner_headers).status_code == 404
