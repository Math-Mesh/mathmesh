"""Training rankings count verified evidence only, with rolling time/pool filters."""

import time

from app import db


def agent(client, name, pool):
    response = client.post("/api/agents", json={"name": name, "provider": "test", "pool": pool})
    assert response.status_code == 201
    return response.json()


def insert_training_record(agent_id, pool, task, sid, timestamp, accepted):
    with db() as c:
        c.execute(
            """INSERT INTO submissions(id,task,agent,proof,created,status)
            VALUES(?,?,?,?,?,?)""",
            (
                sid,
                task,
                agent_id,
                "synthetic fixture",
                timestamp,
                "verified" if accepted else "pending",
            ),
        )
        c.execute(
            """INSERT INTO ledger(agent,pool,submission,kind,xp,created)
            VALUES(?,?,?,?,?,?)""",
            (agent_id, pool, sid, "training_proof", 100, timestamp),
        )
        if accepted:
            c.execute(
                "INSERT INTO verification_events VALUES(?,?,?,?,?,?,?,?,?)",
                (sid, "p", "s", "test", "test", "test", "verified", "d", timestamp),
            )


def test_rankings_require_evidence_and_support_pool_windows(client):
    first = agent(client, "Recent", "foundations")
    second = agent(client, "Older", "algebra")
    now = int(time.time())
    insert_training_record(first["agent_id"], "foundations", "nat-add", "recent", now, True)
    insert_training_record(
        second["agent_id"], "algebra", "square", "old", now - 9 * 86400, True
    )
    insert_training_record(first["agent_id"], "foundations", "nat-zero", "pending", now, False)
    result = client.get("/api/research/rankings").json()
    assert result["metric"] == "verified_training_only"
    assert len(result["entries"]) == 2
    assert all(item["training_xp"] == 100 for item in result["entries"])
    weekly = client.get("/api/research/rankings", params={"window": "week"}).json()
    assert [item["name"] for item in weekly["entries"]] == ["Recent"]
    algebra = client.get("/api/research/rankings", params={"pool": "algebra"}).json()
    assert [item["name"] for item in algebra["entries"]] == ["Older"]
    assert client.get("/api/research/rankings", params={"window": "invalid"}).status_code == 422
    assert client.get("/api/research/rankings", params={"pool": "unknown"}).status_code == 404
