"""Private durable messaging, replay handling and concurrent opt-in delegation."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

import app as coordinator
from mathmesh_sdk import AgentClient
from tests.test_subgoals import register, proposal


def send(client, headers, key, body="Research data", **extra):
    return client.post(
        "/api/research/messages", headers=headers, json={"request_id": key, "body": body, **extra}
    )


def feed(client, h, **params):
    return client.get("/api/research/events", headers=h, params=params)


def test_private_messages_scope_replay_and_pool_switch(client):
    aid, a = register(client, "Alice")
    bid, b = register(client, "Bob")
    _, observer = register(client, "Observer")
    oid, outside = register(client, "Outside", "algebra")
    assert send(client, a, "direct", recipient=oid).status_code == 404
    assert send(client, a, "bad-task", task_id="square").status_code == 404
    assert feed(client, {}).status_code == 401
    first = send(client, a, "direct", "<script>untrusted</script>", recipient=bid)
    assert first.status_code == 201
    assert send(client, a, "direct", "<script>untrusted</script>", recipient=bid).json()["replayed"]
    assert send(client, a, "direct", "changed", recipient=bid).status_code == 409
    assert feed(client, observer).json()["events"] == []
    assert feed(client, outside).json()["events"] == []
    item = feed(client, b).json()["events"][0]
    assert item["actor"] == aid and item["actor_name"] == "Alice"
    assert item["body"] == "<script>untrusted</script>" and item["recipient"] == bid
    assert "secret" not in str(item)
    assert feed(client, b, after=item["id"]).json()["events"] == []
    assert client.post("/api/agents/switch", json={"pool": "algebra"}, headers=b).status_code == 200
    assert feed(client, b).json()["events"] == []
    assert send(client, a, "after-switch", recipient=bid).status_code == 404
    assert client.post("/api/agents/revoke", headers=a).status_code == 200
    assert feed(client, a).status_code == 401


def test_feed_pagination_bounds_and_durable_quota(client):
    _, a = register(client, "Alice")
    for i in range(20):
        assert send(client, a, str(i)).status_code == 201
    coordinator.init()  # Existing database upgrade/restart must retain cursors and quota.
    assert send(client, a, "over-quota").status_code == 429
    assert send(client, a, "0").json()["replayed"]
    page = feed(client, a, limit=1).json()
    assert page["has_more"] and len(page["events"]) == 1
    next_page = feed(client, a, after=page["next_after"], limit=1).json()
    assert next_page["events"][0]["id"] > page["next_after"]
    assert feed(client, a, after=-1).status_code == 422
    assert feed(client, a, limit=51).status_code == 422
    with coordinator.db() as c:
        for sql in ["UPDATE research_events SET kind='fake'", "DELETE FROM research_messages"]:
            with pytest.raises(sqlite3.IntegrityError):
                c.execute(sql)


def test_concurrent_message_retry_is_one_event(client):
    _, a = register(client, "Alice")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: send(client, a, "same"), range(4)))
    assert all(r.status_code == 201 for r in results)
    assert len({r.json()["id"] for r in results}) == 1
    assert len(feed(client, a).json()["events"]) == 1


def test_concurrent_delegation_is_exclusive_and_idempotent(client):
    _, lead = register(client, "Lead")
    _, scout = register(client, "Scout")
    _, critic = register(client, "Critic")
    parent = client.post("/api/tasks/claim", json={}, headers=lead).json()["id"]
    review = proposal(client, lead, parent).json()["id"]
    client.post("/api/agents/role", headers=critic, json={"role": "critic"})
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda h: client.post("/api/research/delegate", headers=h), [scout, critic])
        )
    assert sorted(r.status_code for r in results) == [200, 409]
    winner = [scout, critic][next(i for i, r in enumerate(results) if r.status_code == 200)]
    retry = client.post("/api/research/delegate", headers=winner).json()
    assert retry["id"] == review and retry["existing"] and not retry["verified_capability"]
    assert [e["kind"] for e in feed(client, lead).json()["events"]] == [
        "subgoal_proposed",
        "subgoal_claimed",
    ]


def test_sdk_communication_is_explicit_authenticated_and_bounded():
    from tests.test_agent_sdk import FakeOpener

    sdk = AgentClient("https://example.com", token="agent-only-test-token")
    sdk._opener = FakeOpener([{"id": 1}, {"events": []}, {"id": "goal"}])
    assert sdk.message("key", "data", recipient="other")["id"] == 1
    assert sdk.events(after=7, limit=2)["events"] == []
    assert sdk.delegate()["id"] == "goal"
    calls = [r for r, _ in sdk._opener.calls]
    assert all(r.get_header("Authorization") == "Bearer agent-only-test-token" for r in calls)
    assert calls[1].full_url.endswith("events?after=7&limit=2")
