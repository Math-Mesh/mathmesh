"""Privacy history, current ownership isolation and exact-artifact review intent."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import pytest

import app as coordinator
from privacy_review import NOTICE_SHA
from scripts.backup_db import backup
from tests.test_evidence_archive import submitted
from tests.test_profiles_privacy import verify
from tests.test_budgets_retention import linked
from tests.test_moderation import ADMIN


def acknowledge(client, owner):
    return client.post(
        "/api/owners/data-notice",
        headers=owner,
        json={"notice_sha256": NOTICE_SHA, "acknowledged": True},
    )


def test_notice_version_acknowledgement_is_explicit_idempotent_and_scoped(client):
    _, _, owner = linked(client)
    notice = client.get("/api/research/data-notice").json()
    assert notice["sha256"] == NOTICE_SHA and not notice["legal_policy_approved"]
    assert (
        client.post(
            "/api/owners/data-notice",
            headers=owner,
            json={"notice_sha256": "0" * 64, "acknowledged": True},
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/owners/data-notice",
            headers=owner,
            json={"notice_sha256": NOTICE_SHA, "acknowledged": False},
        ).status_code
        == 409
    )
    assert acknowledge(client, owner).status_code == 200
    assert acknowledge(client, owner).status_code == 200
    with coordinator.db() as c:
        assert c.execute("SELECT count(*) FROM data_acknowledgements").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("DELETE FROM data_acknowledgements")
    _, _, other = linked(client)
    assert client.get("/api/owners/data-notice", headers=other).json()["acknowledgement"] is None


def test_publication_review_exact_hashes_withdrawal_and_original_ownership(client):
    sid, row, owner = submitted(client)
    verify(sid)
    _, _, other = linked(client)
    status = client.get("/api/owners/publication-review/" + sid, headers=owner).json()
    payload = {
        "manifest_sha256": status["manifest_sha256"],
        "artifact_sha256": status["artifact_sha256"],
        "intent": "allow_review",
    }
    path = "/api/owners/publication-review/" + sid
    assert client.post(path, headers=owner, json=payload).status_code == 409
    acknowledge(client, owner)
    assert (
        client.post(path, headers=owner, json=payload | {"artifact_sha256": "0" * 64}).status_code
        == 409
    )
    assert client.post(path, headers=owner, json=payload).status_code == 200
    assert client.post(path, headers=owner, json=payload).status_code == 200
    status = client.get(path, headers=owner).json()
    assert status["eligible_for_review"] and not status["publication_authorized"]
    assert status["remaining_review"]
    with coordinator.db() as c:
        oid = c.execute(
            "SELECT id FROM owners WHERE secret=?",
            (coordinator.digest(other["Authorization"][7:]),),
        ).fetchone()[0]
        c.execute("UPDATE agents SET owner=? WHERE id=?", (oid, row["agent"]))
        assert c.execute("SELECT count(*) FROM publication_intents").fetchone()[0] == 1
    assert client.get(path, headers=other).status_code == 404
    assert client.post(path, headers=other, json=payload).status_code == 404
    assert (
        client.post(path, headers=owner, json=payload | {"intent": "withdraw"}).status_code == 200
    )
    assert not client.get(path, headers=owner).json()["eligible_for_review"]
    with coordinator.db() as c:
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("UPDATE publication_intents SET intent='allow_review'")


def test_withdrawal_remains_possible_after_limit_or_notice_change(client, monkeypatch):
    sid, _, owner = submitted(client)
    verify(sid)
    acknowledge(client, owner)
    status = client.get("/api/owners/publication-review/" + sid, headers=owner).json()
    payload = {
        "manifest_sha256": status["manifest_sha256"],
        "artifact_sha256": status["artifact_sha256"],
        "intent": "allow_review",
    }
    with coordinator.db() as c:
        oid = c.execute("SELECT id FROM owners LIMIT 1").fetchone()[0]
        c.executemany(
            "INSERT INTO publication_intents(submission,owner,manifest_sha256,artifact_sha256,intent,created) VALUES(?,?,?,?,?,1)",
            [(sid, oid, payload["manifest_sha256"], payload["artifact_sha256"], "allow_review")]
            * 50,
        )
    monkeypatch.setattr("privacy_review.NOTICE_SHA", "a" * 64)
    assert (
        client.post(
            "/api/owners/publication-review/" + sid,
            headers=owner,
            json=payload | {"intent": "withdraw"},
        ).status_code
        == 200
    )
    assert not client.get("/api/owners/publication-review/" + sid, headers=owner).json()[
        "eligible_for_review"
    ]


def test_private_requests_responses_concurrency_audit_and_complete_export(
    client, monkeypatch, tmp_path
):
    monkeypatch.setattr(coordinator, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    _, _, owner = linked(client)
    _, agent, other = linked(client)
    r = client.post(
        "/api/owners/privacy-requests",
        headers=owner,
        json={"kind": "erasure", "body": "Review retained provenance; synthetic request."},
    )
    assert r.status_code == 201 and not r.json()["erasure_complete"]
    rid = r.json()["id"]
    assert client.get("/api/owners/privacy-requests", headers=other).json()["requests"] == []
    assert client.get("/api/admin/privacy-requests", headers=agent).status_code == 401
    assert (
        client.get("/api/admin/privacy-requests", headers=ADMIN).json()["requests"][0]["id"] == rid
    )
    data = {
        "expected_response_id": 0,
        "status": "needs_information",
        "body": "Review requires retention-policy adjudication. No deletion performed.",
    }
    path = f"/api/admin/privacy-requests/{rid}/response"
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post(path, headers=ADMIN, json=data), range(2)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    case = client.get("/api/owners/privacy-requests", headers=owner).json()["requests"][0]
    assert case["status"] == "needs_information" and not case["erasure_complete"]
    history = client.get(
        f"/api/owners/privacy-requests/{rid}/history", headers=owner, params={"limit": 1}
    ).json()
    assert len(history["responses"]) == 1 and not history["has_more"]
    assert (
        client.get(f"/api/owners/privacy-requests/{rid}/history", headers=other).status_code == 404
    )
    acknowledge(client, owner)
    for entity in [
        "security_events",
        "data_acknowledgements",
        "privacy_requests",
        "privacy_responses",
    ]:
        page = client.get(
            "/api/owners/export", headers=owner, params={"entity": entity, "limit": 1}
        ).json()
        assert len(page["records"]) == 1 and "secret" not in str(page) and "token" not in str(page)
        if entity != "security_events":
            assert (
                client.get("/api/owners/export", headers=other, params={"entity": entity}).json()[
                    "records"
                ]
                == []
            )
    before = client.get("/api/owners/privacy-requests", headers=owner).json()
    snapshot = tmp_path / "restore.db"
    backup(Path(coordinator.DB), snapshot)
    monkeypatch.setattr(coordinator, "DB", str(snapshot))
    coordinator.init()
    assert client.get("/api/owners/privacy-requests", headers=owner).json() == before
    with coordinator.db() as c:
        for table in ["privacy_requests", "privacy_responses"]:
            with pytest.raises(sqlite3.IntegrityError):
                c.execute("DELETE FROM " + table)
        assert (
            c.execute(
                "SELECT count(*) FROM admin_audit WHERE action='privacy_response'"
            ).fetchone()[0]
            == 1
        )


def test_requests_and_histories_have_bounded_validated_input(client):
    _, _, owner = linked(client)
    for data in [
        {"kind": "unknown", "body": "x"},
        {"kind": "erasure", "body": " "},
        {"kind": "access", "body": "x" * 2001},
    ]:
        assert (
            client.post("/api/owners/privacy-requests", headers=owner, json=data).status_code == 422
        )
    assert (
        client.get("/api/owners/privacy-requests?after=" + ("9" * 40), headers=owner).status_code
        == 422
    )


def test_owner_followup_replay_scope_stale_operator_review_and_export(client, monkeypatch):
    monkeypatch.setattr(coordinator, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    _, _, owner = linked(client)
    _, _, outsider = linked(client)
    rid = client.post(
        "/api/owners/privacy-requests",
        headers=owner,
        json={"kind": "retention_review", "body": "Synthetic request"},
    ).json()["id"]
    reply = f"/api/admin/privacy-requests/{rid}/response"
    assert (
        client.post(
            reply,
            headers=ADMIN,
            json={
                "expected_response_id": 0,
                "status": "needs_information",
                "body": "Please add context",
            },
        ).status_code
        == 200
    )
    case = client.get("/api/owners/privacy-requests", headers=owner).json()["requests"][0]
    response = case["latest_response_id"]
    path = f"/api/owners/privacy-requests/{rid}/followup"
    body = {"expected_response_id": response, "body": "Synthetic additional context"}
    assert client.post(path, headers=outsider, json=body).status_code == 404
    assert (
        client.post(
            path, headers=owner, json=body | {"expected_response_id": response + 1}
        ).status_code
        == 409
    )
    first = client.post(path, headers=owner, json=body)
    assert (
        first.status_code == 201
        and not first.json()["replayed"]
        and not first.json()["erasure_complete"]
    )
    fid = first.json()["id"]
    replay = client.post(path, headers=owner, json=body)
    assert replay.status_code == 201 and replay.json()["replayed"]
    assert (
        client.post(path, headers=owner, json=body | {"body": "Changed replay"}).status_code == 409
    )
    assert client.post(path, headers=owner, json=body | {"status": "reviewed"}).status_code == 422
    data = {
        "expected_response_id": response,
        "status": "reviewed",
        "body": "Reviewed context; retention policy remains pending",
    }
    assert client.post(reply, headers=ADMIN, json=data).status_code == 409
    assert (
        client.post(reply, headers=ADMIN, json=data | {"expected_followup_id": fid}).status_code
        == 200
    )
    saved = client.get(
        "/api/owners/export", headers=owner, params={"entity": "privacy_followups"}
    ).json()["records"]
    assert len(saved) == 1 and saved[0]["body"] == body["body"]
    assert (
        client.get(
            "/api/owners/export", headers=outsider, params={"entity": "privacy_followups"}
        ).json()["records"]
        == []
    )
    with coordinator.db() as c:
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("DELETE FROM privacy_followups")


def test_delayed_allow_request_does_not_reverse_withdrawal(client):
    sid, _, owner = submitted(client)
    verify(sid)
    assert acknowledge(client, owner).is_success
    path = "/api/owners/publication-review/" + sid

    def read():
        return client.get(path, headers=owner).json()

    status = read()

    def save(intent, expected=0):
        return client.post(
            path,
            headers=owner,
            json={
                "intent": intent,
                "manifest_sha256": status["manifest_sha256"],
                "artifact_sha256": status["artifact_sha256"],
                "expected_intent_id": expected,
            },
        )

    assert save("allow_review").is_success
    old = read()["own_latest_intent"]["id"]
    assert save("withdraw").is_success
    assert save("allow_review").status_code == 409
    assert save("allow_review", old).status_code == 409
    current = read()
    assert (
        not current["eligible_for_review"] and current["own_latest_intent"]["intent"] == "withdraw"
    )
    assert save("allow_review", current["own_latest_intent"]["id"]).is_success
    assert read()["eligible_for_review"]
    assert save("withdraw", old).is_success
    assert not read()["eligible_for_review"]
