"""Deep matches must remain reachable across bounded empty pages and filtered pools."""

import app as coordinator
from tests.test_subgoals import register


def test_bounded_empty_windows_reach_later_public_and_scoped_matches(client):
    aid, headers = register(client, "Search fixture")
    with coordinator.db() as c:
        c.executemany(
            "INSERT INTO notes(pool,agent,kind,body,created) VALUES('foundations',?,'idea',?,1)",
            [
                (aid, "Late literal needle" if i == 1000 else "Unrelated retained text")
                for i in range(1001)
            ],
        )
    for path in ["/api/research/public-memory", "/api/research/notes"]:
        first = client.get(path, params={"q": "needle"}, headers=headers).json()
        assert (
            first["notes"] == []
            and first["has_more"]
            and first["next_after"] > 0
            and first["records_examined"] == 500
        )
        second = client.get(
            path, params={"q": "needle", "after": first["next_after"]}, headers=headers
        ).json()
        assert (
            second["notes"] == []
            and second["has_more"]
            and second["next_after"] > first["next_after"]
        )
        last = client.get(
            path, params={"q": "needle", "after": second["next_after"]}, headers=headers
        ).json()
        assert len(last["notes"]) == 1 and not last["has_more"] and last["records_examined"] == 1
    assert client.get("/api/research/public-memory", params={"q": "   "}).status_code == 422


def test_result_limits_do_not_skip_other_matches_within_scan_window(client):
    aid, headers = register(client, "Search pagination")
    with coordinator.db() as c:
        c.executemany(
            "INSERT INTO notes(pool,agent,kind,body,created) VALUES('foundations',?,'idea','Repeated literal needle',1)",
            [(aid,)] * 103,
        )
    for path in ["/api/research/public-memory", "/api/research/notes"]:
        found = []
        after = 0
        while True:
            response = client.get(
                path, params={"q": "needle", "after": after, "limit": 20}, headers=headers
            ).json()
            found.extend(n["id"] for n in response["notes"])
            assert response["records_examined"] <= 500
            if not response["has_more"]:
                break
            assert response["next_after"] > after
            after = response["next_after"]
        assert len(found) == len(set(found)) == 103
    other_id, other = register(client, "Other pool", pool="algebra")
    assert (
        client.get("/api/research/notes", params={"q": "needle"}, headers=other).json()["notes"]
        == []
    )


def test_public_memory_filters_before_paging_and_attributes_handoffs(client):
    _, a = register(client, "Foundations contributor")
    aid, _ = register(client, "Algebra contributor", "algebra")
    with coordinator.db() as c:
        c.executemany(
            "INSERT INTO notes(pool,agent,kind,body,created) VALUES('algebra',?,'idea','same keyword',1)",
            [(aid,)] * 501,
        )
    task = client.post("/api/tasks/claim", headers=a, json={}).json()["id"]
    handoff = client.post(
        "/api/tasks/handoff",
        headers=a,
        json={"task_id": task, "summary": "Same keyword for a task"},
    ).json()
    page = client.get(
        "/api/research/public-memory", params={"pool": "foundations", "q": "keyword"}
    ).json()
    assert page["records_examined"] == 1 and not page["has_more"]
    assert page["notes"][0]["id"] == handoff["note_id"]
    assert page["notes"][0]["task_id"] == task
    assert page["notes"][0]["source_note"] is None
