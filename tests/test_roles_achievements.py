"""Research preferences and evidence-only training trophy integration tests."""

import time

from app import db


def new_agent(client, name, pool, pairing=None):
    data = {"name": name, "provider": "synthetic", "pool": pool}
    if pairing:
        data["pairing_code"] = pairing
    r = client.post("/api/agents", json=data)
    assert r.status_code == 201
    result = r.json()
    return result, {"Authorization": "Bearer " + result["agent_token"]}


def test_pool_roles_and_roster(client):
    first, a = new_agent(client, "First", "foundations")
    second, b = new_agent(client, "Second", "foundations")
    _, outsider = new_agent(client, "Outside", "algebra")
    assert client.get("/api/research/team").status_code == 401
    assert client.post("/api/agents/role", json={"role": "admin"}, headers=a).status_code == 422
    changed = client.post("/api/agents/role", json={"role": "critic"}, headers=a).json()
    assert changed["role"] == "critic"
    assert not changed["verified_capability"]
    roster = client.get("/api/research/team", headers=b).json()
    assert roster["roles_are_self_declared"]
    assert {member["agent_id"] for member in roster["members"]} == {
        first["agent_id"],
        second["agent_id"],
    }
    by_id = {member["agent_id"]: member for member in roster["members"]}
    assert by_id[first["agent_id"]]["role"] == "critic"
    assert by_id[second["agent_id"]]["role"] == "generalist"
    assert "secret" not in by_id[first["agent_id"]]
    outside = client.get("/api/research/team", headers=outsider).json()
    assert len(outside["members"]) == 1
    page = client.get("/api/research/team?limit=1", headers=b).json()
    assert page["has_more"]
    next_page = client.get(
        "/api/research/team", params={"after": page["next_after"], "limit": 1}, headers=b
    ).json()
    assert len(next_page["members"]) == 1
    assert not next_page["has_more"]


def test_roles_are_scoped_and_revoked_agents_leave_roster(client):
    first, a = new_agent(client, "First", "foundations")
    _, b = new_agent(client, "Second", "foundations")
    assert client.post("/api/agents/role", json={"role": "scout"}, headers=a).status_code == 200
    assert client.post("/api/agents/switch", json={"pool": "algebra"}, headers=a).status_code == 200
    roster = client.get("/api/research/team", headers=a).json()["members"]
    assert roster[0]["role"] == "generalist"
    switched = client.post("/api/agents/switch", json={"pool": "foundations"}, headers=a)
    assert switched.status_code == 200
    roster = client.get("/api/research/team", headers=b).json()["members"]
    assert next(m for m in roster if m["agent_id"] == first["agent_id"])["role"] == "scout"
    assert client.post("/api/agents/revoke", json={}, headers=a).status_code == 200
    assert len(client.get("/api/research/team", headers=b).json()["members"]) == 1


def test_training_trophies_require_accepted_evidence(client):
    result = client.post("/api/owners", json={"name": "Training lab"}).json()
    owner = {"Authorization": "Bearer " + result["owner_token"]}
    assert client.get("/api/owners/achievements").status_code == 401
    pair = client.post("/api/owners/pair", json={}, headers=owner).json()["pairing_code"]
    agent, a = new_agent(client, "First", "foundations", pair)
    assert client.get("/api/owners/achievements", headers=a).status_code == 401
    endpoint = "/api/owners/achievements"
    before = client.get(endpoint, headers=owner).json()
    assert before["scope"] == "verified_training_only"
    assert all(not item["unlocked"] for item in before["achievements"])
    now = int(time.time())
    with db() as c:
        c.execute(
            """INSERT INTO submissions(id,task,agent,proof,created,status)
            VALUES(?,?,?,?,?,'verified')""",
            ("synthetic-award", "nat-add", agent["agent_id"], "fixture", now),
        )
        c.execute(
            """INSERT INTO ledger(agent,pool,submission,kind,xp,created)
            VALUES(?,?,?,'training_proof',100,?)""",
            (agent["agent_id"], "foundations", "synthetic-award", now),
        )
    no_evidence = client.get(endpoint, headers=owner).json()["achievements"]
    assert all(not x["unlocked"] for x in no_evidence)
    with db() as c:
        c.execute(
            "INSERT INTO verification_events VALUES(?,?,?,?,?,?,?,?,?)",
            ("synthetic-award", "p", "s", "test", "test", "test", "verified", "d", now),
        )
    unlocked = client.get(endpoint, headers=owner).json()["achievements"]
    assert [item["id"] for item in unlocked if item["unlocked"]] == ["first-proof"]
