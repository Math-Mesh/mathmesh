"""Competing coordinators must share one daily agent budget across restarts."""

from concurrent.futures import ProcessPoolExecutor
import multiprocessing
import os

# Freeze the UTC day, even if the test runs across midnight.
INSTANT = 1_800_000_000


def _start(database, barrier):
    global _ready
    _ready = barrier
    # Each spawned interpreter initializes its own coordinator on the same test database.
    os.environ["MATHMESH_DB"] = database
    import app

    assert app.DB == database
    app.now = lambda: INSTANT


def _attempts(headers, keys):
    from fastapi.testclient import TestClient
    import app
    from tests.test_research_protocol import send

    with TestClient(app.app) as client:
        results = []
        for key in keys:
            _ready.wait()
            reply = send(client, headers, key)
            results.append((reply.status_code, reply.json()))
        _ready.wait()
        budget = client.get("/api/agents/budget", headers=headers).json()
        return results, budget["used"]


def test_daily_budget_shared_by_processes_and_restart(client, monkeypatch):
    import app
    from tests.test_budgets_retention import linked

    monkeypatch.setattr(app, "now", lambda: INSTANT)
    agent_id, agent, owner = linked(client)
    policy = {
        "agent_id": agent_id,
        "message_limit": 2,
        "submission_limit": 0,
        "expires_at": INSTANT + 3600,
    }
    assert client.post("/api/owners/agent-budget", headers=owner, json=policy).is_success

    context = multiprocessing.get_context("spawn")

    def run(*sequences):
        count = len(sequences)
        with ProcessPoolExecutor(
            max_workers=count,
            mp_context=context,
            initializer=_start,
            initargs=(app.DB, context.Barrier(count, timeout=20)),
        ) as pool:
            jobs = [pool.submit(_attempts, agent, keys) for keys in sequences]
            return [job.result(timeout=60) for job in jobs]

    # Race the same request first, then two distinct contenders for the last unit.
    rounds = run(("shared", "left"), ("shared", "right"))
    assert all(used == {"message": 2} for _, used in rounds)
    first, second = [results for results, _ in rounds]
    assert first[0][0] == second[0][0] == 201
    assert first[0][1]["id"] == second[0][1]["id"]
    assert {first[0][1]["replayed"], second[0][1]["replayed"]} == {True, False}
    assert sorted([first[1][0], second[1][0]]) == [201, 429]
    winner = "left" if first[1][0] == 201 else "right"

    # No surviving process-local state. Replays still work after the quota is spent.
    [(replies, used)] = run(("shared", winner, "another"))
    assert used == {"message": 2}
    assert replies[0] == (201, {"id": first[0][1]["id"], "replayed": True})
    winner_id = first[1][1]["id"] if winner == "left" else second[1][1]["id"]
    assert replies[1] == (201, {"id": winner_id, "replayed": True})
    assert replies[2] == (429, {"detail": "Daily coordinator message budget exhausted"})
    with app.db(read_only=True) as c:
        assert c.execute("SELECT count(*) FROM research_messages").fetchone()[0] == 2
        assert (
            c.execute("SELECT count(*) FROM research_events WHERE kind='message'").fetchone()[0]
            == 2
        )
