"""An owner's private activity history follows the submission snapshot, never a later link."""

import sqlite3

import pytest

import app
from tests.test_account_lifecycle import owner
from tests.test_budgets_retention import linked
from tests.test_privacy_review import acknowledge
from tests.test_profiles_privacy import verify
from tests.test_subgoals import proposal, register
from verifier.review import apply_result

PATH = "/api/owners/contributions"
TASK = "nat-add"
PROOF = "by\n  intro a b\n  omega"


def read(client, headers, **params):
    result = client.get(PATH, headers=headers, params=params)
    assert result.status_code == 200
    return result.json()


def claim(client, headers):
    result = client.post("/api/tasks/claim", headers=headers, json={"task_id": TASK})
    assert result.status_code == 200
    return result.json()


def submit(client, headers, proof=PROOF):
    result = client.post(
        "/api/submissions", headers=headers, json={"task_id": TASK, "proof": proof}
    )
    assert result.status_code == 201
    return result.json()["submission_id"]


def test_only_own_roles_once_per_submission_without_names_messages_or_fingerprints(
    client, monkeypatch
):
    _, author, first = linked(client)
    _, helper, second = linked(client)
    instant = app.now()
    monkeypatch.setattr(app, "now", lambda: instant)
    task = claim(client, helper)
    assert client.post(
        "/api/tasks/handoff",
        headers=helper,
        json={"task_id": TASK, "summary": "Private working notes"},
    ).is_success
    claim(client, author)
    for title in ("First approach", "Second approach"):
        gid = proposal(client, author, TASK, title).json()["id"]
        path = "/api/research/subgoals/" + gid
        assert client.post(path + "/claim", headers=helper).is_success
        assert client.post(
            path + "/report", headers=helper, json={"summary": "Unverified details"}
        ).is_success
    sid = submit(client, author)
    assert client.post(
        "/api/research/attribution/" + sid + "/events",
        headers=author,
        json={"kind": "appeal", "body": "Sensitive case notes"},
    ).is_success
    assert client.post(
        "/api/owners/privacy", headers=second, json={"hide_rankings": True}
    ).is_success
    base = {
        "submission": sid,
        "created": instant,
        "title": task["title"],
        "pool": task["pool"],
        "task_id": TASK,
        "artifact_available": False,
        "status": "pending",
        "own_latest_intent": None,
    }
    for person, roles in [
        (first, ["proof_author", "subgoal_proposer"]),
        (second, ["research_reporter", "research_handoff"]),
    ]:
        assert read(client, person, limit=1) == {
            "contributions": [base | {"roles": roles}],
            "next_after": sid,
            "has_more": False,
        }
    verify(sid)
    assert read(client, second)["contributions"][0]["artifact_available"]
    assert client.post("/api/agents/revoke", headers=helper).is_success
    assert read(client, second)["contributions"][0]["status"] == "verified"
    assert client.get(PATH, headers=helper).status_code == 401
    assert client.get(PATH, headers=author).status_code == 401
    assert client.get(PATH).status_code == 401


def test_latest_review_is_personal_and_exact_with_no_fallback_to_previous_intent(client):
    _, author, a = linked(client)
    _, reporter, b = linked(client)
    claim(client, author)
    gid = proposal(client, author, TASK).json()["id"]
    path = "/api/research/subgoals/" + gid
    client.post(path + "/claim", headers=reporter)
    client.post(path + "/report", headers=reporter, json={"summary": "Private notes"})
    sid = submit(client, author)
    verify(sid)
    path = "/api/owners/publication-review/" + sid
    acknowledge(client, b)
    status = client.get(path, headers=b).json()
    hashes = {k: status[k] for k in ("manifest_sha256", "artifact_sha256")}
    for intent in ("allow_review", "withdraw"):
        assert client.post(path, headers=b, json=hashes | {"intent": intent}).is_success
        assert read(client, b)["contributions"][0]["own_latest_intent"] == intent
        assert read(client, a)["contributions"][0]["own_latest_intent"] is None
    # A historical record for different bytes cannot reactivate an older decision.
    with app.db() as c:
        oid = c.execute("SELECT owner FROM publication_intents LIMIT 1").fetchone()[0]
        c.execute(
            "INSERT INTO publication_intents(submission,owner,manifest_sha256,artifact_sha256,intent,created) VALUES(?,?,?,?,'allow_review',1)",
            (sid, oid, hashes["manifest_sha256"], "0" * 64),
        )
    assert read(client, b)["contributions"][0]["own_latest_intent"] is None
    with app.db() as c:
        # Simulate a damaged copy. Existence alone does not make an artifact available.
        c.execute("DROP TRIGGER compiler_archive_no_update")
        c.execute("UPDATE compiler_archives SET artifact='{}'")
    assert not read(client, a)["contributions"][0]["artifact_available"]


def test_guest_pairing_and_current_owner_do_not_move_history(client):
    _, guest = register(client, "Early guest")
    claim(client, guest)
    submit(client, guest)
    _, later = owner(client)
    code = client.post("/api/owners/pair", headers=later).json()["pairing_code"]
    assert client.post("/api/agents/link", headers=guest, json={"pairing_code": code}).is_success
    assert (
        len(
            client.get(
                "/api/owners/export", headers=later, params={"entity": "submissions"}
            ).json()["records"]
        )
        == 1
    )
    app.init()
    assert read(client, later) == {"contributions": [], "has_more": False, "next_after": "0"}


def test_original_owner_survives_reassignment_while_new_owner_has_no_access(client):
    aid, agent, original = linked(client)
    claim(client, agent)
    sid = submit(client, agent)
    identity, new = owner(client)
    with app.db() as c:
        c.execute("UPDATE agents SET owner=? WHERE id=?", (identity["owner_id"], aid))
    assert read(client, original)["contributions"][0]["submission"] == sid
    assert read(client, new)["contributions"] == []
    assert client.post(
        "/api/owners/retire",
        headers=original,
        json={"confirm_retirement": True, "acknowledge_retained_provenance": True},
    ).is_success
    assert client.get(PATH, headers=original).status_code == 401


def test_cursor_uses_stable_order_across_ties_new_inserts_and_vacuum(client, monkeypatch):
    _, agent, headers = linked(client)
    instant = app.now()
    monkeypatch.setattr(app, "now", lambda: instant)

    def rejected(index):
        claim(client, agent)
        sid = submit(client, agent, f"synthetic rejection {index}")
        with app.db() as c:
            row = c.execute(
                "SELECT s.*,t.statement FROM submissions s JOIN tasks t ON t.id=s.task WHERE s.id=?",
                (sid,),
            ).fetchone()
            apply_result(
                c, row, False, "Hidden diagnostics", "policy-only", manage_transaction=False
            )
        return sid

    ids = sorted([rejected(n) for n in range(12)], reverse=True)
    page = read(client, headers, after=0)
    assert page["has_more"] and page["next_after"] == ids[9]
    assert [r["submission"] for r in page["contributions"]] == ids[:10]
    assert all(
        not r["artifact_available"] and r["status"] == "rejected" for r in page["contributions"]
    )
    instant += 1
    new = rejected(13)
    c = sqlite3.connect(app.DB)
    try:
        c.execute("VACUUM")
    finally:
        c.close()
    page = read(client, headers, after=page["next_after"])
    assert not page["has_more"] and page["next_after"] == ids[-1]
    assert [r["submission"] for r in page["contributions"]] == ids[10:]
    assert read(client, headers, limit=1)["contributions"][0]["submission"] == new
    assert read(client, headers, after=ids[-1]) == {
        "contributions": [],
        "has_more": False,
        "next_after": ids[-1],
    }
    _, other = owner(client)
    assert client.get(PATH, headers=other, params={"after": new}).status_code == 422
    for params in (
        {"after": "unknown"},
        {"after": ""},
        {"after": "x" * 81},
        {"limit": 0},
        {"limit": 26},
    ):
        assert client.get(PATH, headers=headers, params=params).status_code == 422


@pytest.mark.parametrize("change", ["participant", "manifest"])
def test_mismatched_owner_index_or_manifest_digest_fails_closed(client, change):
    aid, agent, original = linked(client)
    claim(client, agent)
    sid = submit(client, agent)
    identity, unrelated = owner(client)
    with app.db() as c:
        if change == "participant":
            c.execute(
                "INSERT INTO contribution_participants VALUES(?,1,?,?,'proof_author')",
                (sid, aid, identity["owner_id"]),
            )
        else:
            c.execute("DROP TRIGGER manifest_no_update")
            c.execute("UPDATE contribution_manifests SET sha256='invalid'")
    response = client.get(PATH, headers=unrelated if change == "participant" else original)
    assert response.status_code == 409 and sid not in response.text
