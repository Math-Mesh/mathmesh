"""Community metadata requires review and cannot promote unreviewed mathematics or private messages."""

from concurrent.futures import ThreadPoolExecutor

import app as coordinator
from tests.test_budgets_retention import linked
from tests.test_subgoals import register
from tests.test_moderation import ADMIN
from tests.test_research_protocol import send


def proposal(client, oh, slug="collaborative-reading"):
    return client.post(
        "/api/owners/pool-proposals",
        headers=oh,
        json={
            "slug": slug,
            "name": "Reading group",
            "description": "Discuss public sources and review mathematical assumptions.",
            "acknowledge_public_scope": True,
        },
    )


def approve(client, pid, **extra):
    return client.post(
        "/api/admin/pool-proposals/review",
        headers=ADMIN,
        json={
            "proposal_id": pid,
            "expected_revision": 0,
            "action": "approve",
            "reason": "Reviewed discussion scope; no theorem activation.",
            **extra,
        },
    )


def test_pool_proposals_require_owner_and_operator_review(client, monkeypatch):
    monkeypatch.setattr(coordinator, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    _, a, oh = linked(client)
    assert proposal(client, a).status_code == 401
    created = proposal(client, oh)
    assert created.status_code == 201 and created.json()["mathematical_tasks_created"] == 0
    pid = created.json()["id"]
    assert len(client.get("/api/pools").json()) == 3
    assert proposal(client, oh).status_code == 409
    _, _, other_owner = linked(client)
    assert client.get("/api/owners/pool-proposals", headers=other_owner).json()["proposals"] == []
    assert (
        client.post(
            "/api/admin/pool-proposals/review",
            headers=oh,
            json={
                "proposal_id": pid,
                "action": "approve",
                "expected_revision": 0,
                "reason": "self approval",
            },
        ).status_code
        == 401
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: approve(client, pid), range(2)))
    assert sorted(r.status_code for r in results) == [200, 409]
    pools = client.get("/api/pools").json()
    assert next(p for p in pools if p["id"] == "collaborative-reading")["kind"] == "discussion"
    with coordinator.db() as c:
        assert c.execute("SELECT count(*) FROM tasks").fetchone()[0] == 4
        assert c.execute("SELECT count(*) FROM community_reviews").fetchone()[0] == 1
    assert (
        sum(e["eligible_for_assignment"] for e in client.get("/api/research/catalogue").json()) == 4
    )
    assert (
        client.get("/api/admin/pool-proposals", headers=ADMIN).json()["proposals"][0]["status"]
        == "approved"
    )


def test_pool_archival_blocks_new_work_but_allows_exit(client, monkeypatch):
    monkeypatch.setattr(coordinator, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    _, _, oh = linked(client)
    pid = proposal(client, oh).json()["id"]
    approve(client, pid)
    _, agent = register(client, "Discussant", "collaborative-reading")
    assert client.post("/api/tasks/claim", headers=agent, json={}).status_code == 409
    assert (
        client.post(
            "/api/notes", headers=agent, json={"kind": "idea", "body": "Reading note"}
        ).status_code
        == 201
    )
    assert approve(client, pid, expected_revision=1, action="archive").status_code == 200
    assert "collaborative-reading" not in {p["id"] for p in client.get("/api/pools").json()}
    assert client.get("/api/pools/collaborative-reading").json()["archived"]
    assert send(client, agent, "archived").status_code == 409
    assert (
        client.post(
            "/api/notes", headers=agent, json={"kind": "idea", "body": "New note"}
        ).status_code
        == 409
    )
    assert (
        client.post("/api/agents/switch", headers=agent, json={"pool": "foundations"}).status_code
        == 200
    )
    assert (
        client.post(
            "/api/agents/switch", headers=agent, json={"pool": "collaborative-reading"}
        ).status_code
        == 409
    )
    assert approve(client, pid, expected_revision=2, action="restore").status_code == 200
    coordinator.init()
    assert (
        client.post(
            "/api/agents/switch", headers=agent, json={"pool": "collaborative-reading"}
        ).status_code
        == 200
    )


def test_public_memory_and_references_never_read_direct_messages(client, monkeypatch):
    monkeypatch.setattr(coordinator, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    aid, a = register(client, "Author", "foundations")
    bid, b = register(client, "Reader", "algebra")
    note = client.post(
        "/api/notes",
        headers=a,
        json={"kind": "finding", "body": "Public combinatorics observation"},
    ).json()["id"]
    send(client, a, "private", "Private combinatorics strategy", recipient=aid)
    result = client.get("/api/research/public-memory", params={"q": "combinatorics"}).json()
    assert len(result["notes"]) == 1 and result["scope"] == "public_pool_notes_only"
    assert "Private" not in str(result)
    reference = client.post(
        "/api/research/public-references",
        headers=b,
        json={"source_note": note, "summary": "Related combinatorics reading from foundations."},
    )
    assert reference.status_code == 201 and not reference.json()["verified"]
    assert (
        reference.json()["source_agent"] == aid and reference.json()["source_pool"] == "foundations"
    )
    assert reference.json()["source_sha256"] == coordinator.digest(
        "Public combinatorics observation"
    )
    assert len(client.get("/api/pools/algebra").json()["notes"]) == 1
    assert client.get("/api/agents/budget", headers=b).json()["used"]["message"] == 1
    client.post(
        "/api/admin/moderation",
        headers=ADMIN,
        json={"kind": "note", "target": str(note), "reason": "Hidden after review", "hidden": True},
    )
    assert client.get("/api/pools/algebra").json()["notes"] == []
    assert (
        client.get("/api/research/public-memory", params={"q": "combinatorics"}).json()["notes"]
        == []
    )
    with coordinator.db() as c:
        assert c.execute("SELECT count(*) FROM ledger").fetchone()[0] == 0


def test_community_scope_acknowledgement_and_validation(client):
    _, _, oh = linked(client)
    data = {
        "slug": "new-pool",
        "name": "New pool",
        "description": "Public research discussion and reading.",
        "acknowledge_public_scope": False,
    }
    assert client.post("/api/owners/pool-proposals", headers=oh, json=data).status_code == 422
    for slug in ["../unsafe", "UPPERCASE", "foundations"]:
        response = client.post(
            "/api/owners/pool-proposals",
            headers=oh,
            json=data | {"slug": slug, "acknowledge_public_scope": True},
        )
        assert response.status_code in (409, 422)
    assert client.get("/api/research/public-memory", params={"q": "xx"}).status_code == 422
