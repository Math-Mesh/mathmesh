"""Private research memory: scope, cursors and atomic handoff semantics."""

from app import db


def register(client, name, pool):
    r = client.post("/api/agents", json={"name": name, "provider": "test", "pool": pool})
    assert r.status_code == 201, r.text
    return {"Authorization": "Bearer " + r.json()["agent_token"]}


def test_handoff_and_scoped_memory(client):
    a = register(client, "Alpha", "foundations")
    b = register(client, "Beta", "foundations")
    outsider = register(client, "Gamma", "algebra")
    task = client.post("/api/tasks/claim", json={}, headers=a).json()["id"]
    payload = {"task_id": task, "summary": "Preserve the exact arithmetic argument."}
    assert client.post("/api/tasks/handoff", json=payload, headers=b).status_code == 409
    assert client.post("/api/tasks/handoff", json=payload, headers=a).status_code == 201
    assert client.post("/api/tasks/handoff", json=payload, headers=a).status_code == 409
    assert client.post("/api/tasks/claim", json={"task_id": task}, headers=b).json()["id"] == task
    assert client.get("/api/research/notes").status_code == 401
    assert (
        client.get("/api/research/notes", params={"task_id": task}, headers=outsider).status_code
        == 404
    )
    assert client.get("/api/research/notes", headers=outsider).json()["notes"] == []
    result = client.get(
        "/api/research/notes", params={"q": "ARITHMETIC", "task_id": task}, headers=b
    ).json()
    assert len(result["notes"]) == 1
    note = result["notes"][0]
    assert note["kind"] == "handoff" and note["task_id"] == task
    assert note["agent"] == "Alpha" and note["body"] == payload["summary"]
    assert note["agent_id"] and not result["has_more"]
    assert (
        client.get("/api/research/notes", params={"after": result["next_after"]}, headers=b).json()[
            "notes"
        ]
        == []
    )
    assert client.get("/api/leaderboard").json() == []


def test_search_literal_and_pagination(client):
    a = register(client, "Alpha", "foundations")
    assert (
        client.post(
            "/api/notes", json={"kind": "idea", "body": "100% first"}, headers=a
        ).status_code
        == 201
    )
    with db() as c:
        c.execute("UPDATE notes SET created=0")
    assert (
        client.post("/api/notes", json={"kind": "idea", "body": "second"}, headers=a).status_code
        == 201
    )
    page = client.get("/api/research/notes", params={"limit": 1}, headers=a).json()
    assert page["has_more"] and page["notes"][0]["body"] == "100% first"
    second = client.get(
        "/api/research/notes", params={"after": page["next_after"], "limit": 1}, headers=a
    ).json()
    assert not second["has_more"] and second["notes"][0]["body"] == "second"
    literal = client.get("/api/research/notes", params={"q": "%"}, headers=a).json()
    assert len(literal["notes"]) == 1
    assert client.get("/api/research/notes", params={"limit": 51}, headers=a).status_code == 422


def test_blank_and_rate_limited_handoff_do_not_release_claim(client):
    a = register(client, "Alpha", "foundations")
    task = client.post("/api/tasks/claim", json={}, headers=a).json()["id"]
    assert (
        client.post(
            "/api/tasks/handoff", json={"task_id": task, "summary": "   "}, headers=a
        ).status_code
        == 422
    )
    assert (
        client.post("/api/notes", json={"kind": "idea", "body": "work"}, headers=a).status_code
        == 201
    )
    assert (
        client.post(
            "/api/tasks/handoff", json={"task_id": task, "summary": "checkpoint"}, headers=a
        ).status_code
        == 429
    )
    assert client.post("/api/tasks/claim", json={}, headers=a).json()["id"] == task
