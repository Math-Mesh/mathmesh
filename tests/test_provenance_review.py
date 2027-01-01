"""Read-only evidence audits with synthetic diagnostics and isolated disposable snapshots."""

import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import app
from evidence_archive import fingerprint
from provenance_review import audit_snapshot
from scripts.backup_db import backup
from tests.synthetic_evidence import DIAGNOSTICS
from tests.test_attribution import setup_work
from tests.test_evidence_archive import submitted
from tests.test_subgoals import proposal, register
from verifier import scheduler
from verifier.exchange import canonical
from verifier.review import apply_result

IMAGE = "sha256:" + "a" * 64


def accept(sid):
    with app.db() as c:
        row = c.execute(
            "SELECT s.*,t.statement,t.pool FROM submissions s JOIN tasks t ON t.id=s.task WHERE s.id=?",
            (sid,),
        ).fetchone()
        apply_result(c, row, True, DIAGNOSTICS, IMAGE, manage_transaction=False)


def snapshot(tmp_path):
    path = tmp_path / "private #1?.db"
    backup(Path(app.DB), path)
    return path


@pytest.fixture()
def accepted(client, tmp_path):
    sid, _, _ = submitted(client)
    accept(sid)
    return snapshot(tmp_path), sid


def test_collaboration_uses_original_identities_and_keeps_claims_private(client, tmp_path):
    _, author, _, reporter, sid = setup_work(client)
    # Pairing after submission must never confer a historical role or change the audit.
    owner = client.post("/api/owners", json={"name": "Later owner"}).json()
    headers = {"Authorization": "Bearer " + owner["owner_token"]}
    code = client.post("/api/owners/pair", json={}, headers=headers).json()["pairing_code"]
    assert client.post("/api/agents/link", headers=author, json={"pairing_code": code}).is_success
    assert client.post(
        "/api/research/attribution/" + sid + "/events",
        headers=reporter,
        json={"kind": "appeal", "body": "Sensitive appeal text"},
    ).is_success
    accept(sid)
    path = snapshot(tmp_path)
    before = path.read_bytes()
    report = audit_snapshot(path, sid)
    assert report["status"] == "consistent"
    assert report["contributors"] == {
        "agents": 2,
        "original_owners": 0,
        "unowned_agents": 2,
        "roles": 3,
    }
    assert report["declared_citations"] == 1
    assert report["unreviewed_events"] == {"correction": 0, "appeal": 1}
    assert report["direct_constants"] == {"proof_constants": 1, "statement_constants": 2}
    assert report["dependency_scope"] == "direct_constants_only"
    assert report["worker_evidence"] == "no_accepted_job"
    assert not any(
        report[key]
        for key in (
            "publication_authorized",
            "rights_and_licenses_verified",
            "proof_reexecuted",
            "independent_mathematical_review",
        )
    )
    result = subprocess.run(
        [sys.executable, "provenance_review.py", str(path), sid],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    assert json.loads(result.stdout) == report and result.stderr == ""
    for sensitive in (
        sid,
        "example.org",
        "Proof author",
        "Later owner",
        "Sensitive appeal",
        "intro",
        "mesh_target",
        "Eq.refl",
        "Prior work",
        owner["owner_token"],
    ):
        assert sensitive not in result.stdout
    assert path.read_bytes() == before and list(tmp_path.glob("private*")) == [path]
    with sqlite3.connect(path) as c:
        c.execute("UPDATE research_subgoals SET report='edited'")
    assert audit_snapshot(path, sid)["reason"] == "contributor_sources"


def test_handoffs_and_same_second_late_report(client, tmp_path, monkeypatch):
    monkeypatch.setattr(app, "now", lambda: 1900000000)
    _, a = register(client, "Initial")
    _, b = register(client, "Author")
    task = client.post("/api/tasks/claim", json={}, headers=a).json()["id"]
    assert client.post(
        "/api/tasks/handoff", headers=a, json={"task_id": task, "summary": "Draft"}
    ).is_success
    assert client.post("/api/tasks/claim", json={"task_id": task}, headers=b).is_success
    gid = proposal(client, b, task).json()["id"]
    goal = "/api/research/subgoals/" + gid
    assert client.post(goal + "/claim", headers=a).is_success
    sid = client.post(
        "/api/submissions", headers=b, json={"task_id": task, "proof": "by\n  rfl"}
    ).json()["submission_id"]
    assert client.post(goal + "/report", headers=a, json={"summary": "Arrived later"}).is_success
    accept(sid)
    path = snapshot(tmp_path)
    result = audit_snapshot(path, sid)
    assert result["status"] == "consistent"
    assert result["contributors"]["roles"] == 2
    with sqlite3.connect(path) as c:
        c.execute("UPDATE notes SET body='edited'")
    assert audit_snapshot(path, sid)["reason"] == "contributor_sources"


@pytest.mark.parametrize(
    ("drift", "reason"),
    [
        ("UPDATE tasks SET status='open'", "task_state"),
        (
            "DROP TRIGGER statement_no_update; UPDATE tasks SET statement='False'",
            "training_statement",
        ),
        ("UPDATE submissions SET proof='by  rfl'", "verification_event"),
        (
            "DROP TRIGGER evidence_no_update; UPDATE verification_events SET diagnostic_sha256='bad'",
            "verification_event",
        ),
        ("DROP TRIGGER ledger_no_update; UPDATE ledger SET xp=500", "training_credit"),
        ("DROP TRIGGER ledger_no_update; UPDATE ledger SET agent=NULL", "training_credit"),
        (
            "DROP TRIGGER participants_no_update; UPDATE contribution_participants SET owner=NULL",
            "participant_index",
        ),
        (
            "DROP TRIGGER manifest_no_update; UPDATE contribution_manifests SET sha256='bad'",
            "manifest_hash",
        ),
        (
            "DROP TRIGGER compiler_archive_no_update; UPDATE compiler_archives SET sha256='bad'",
            "compiler_archive",
        ),
    ],
)
def test_detects_damaged_snapshot(accepted, drift, reason):
    path, sid = accepted
    with sqlite3.connect(path) as c:
        c.executescript(drift)
    result = audit_snapshot(path, sid)
    assert result["status"] == "failed" and result["reason"] == reason


def test_rehashed_archive_cannot_reclassify_direct_constants(accepted):
    path, sid = accepted
    with sqlite3.connect(path) as c:
        c.execute("DROP TRIGGER compiler_archive_no_update")
        data = json.loads(c.execute("SELECT artifact FROM compiler_archives").fetchone()[0])
        data["direct_dependencies"]["proof_constants"] = ["Forged"]
        raw = canonical(data).decode()
        c.execute("UPDATE compiler_archives SET artifact=?,sha256=?", (raw, fingerprint(raw)))
    assert audit_snapshot(path, sid)["reason"] == "compiler_archive"


@pytest.mark.parametrize(
    ("patch", "reason"),
    [
        ({"version": True}, "manifest_binding"),
        ({"novelty_reviewed": True}, "manifest_binding"),
        (
            {"citations": [{"url": "file:///tmp/secret", "title": "test", "license": "unknown"}]},
            "citation_format",
        ),
        (
            {"citations": [{"url": "https://example.org", "title": "work", "license": " "}]},
            "citation_format",
        ),
    ],
)
def test_rehashed_manifest_checks_shape_and_declarations(accepted, patch, reason):
    path, sid = accepted
    with sqlite3.connect(path) as c:
        c.execute("DROP TRIGGER manifest_no_update")
        data = json.loads(c.execute("SELECT manifest FROM contribution_manifests").fetchone()[0])
        raw = canonical(data | patch).decode()
        c.execute("UPDATE contribution_manifests SET manifest=?,sha256=?", (raw, fingerprint(raw)))
    assert audit_snapshot(path, sid)["reason"] == reason


def test_legacy_snapshot_never_fills_gaps(accepted):
    path, sid = accepted
    with sqlite3.connect(path) as c:
        c.executescript(
            "DROP TABLE compiler_archives; DROP TABLE contribution_participants; DROP TABLE contribution_manifests;"
        )
    before = path.read_bytes()
    result = audit_snapshot(path, sid)
    assert result["status"] == "incomplete"
    assert result["missing"] == ["compiler_archive", "contributor_manifest"]
    assert "contributors" not in result and path.read_bytes() == before


def test_pending_bad_database_or_oversized_records_fail_closed(client, tmp_path):
    sid, _, _ = submitted(client)
    path = snapshot(tmp_path)
    assert audit_snapshot(path, sid)["reason"] == "accepted_submission_required"
    absent = tmp_path / "unavailable.db"
    assert audit_snapshot(absent, sid)["status"] == "failed" and not absent.exists()
    Path(str(path) + "-wal").touch()
    assert audit_snapshot(path, sid)["reason"] == "offline_snapshot_required"
    accept(sid)
    other = tmp_path / "bad.db"
    backup(Path(app.DB), other)
    with sqlite3.connect(other) as c:
        c.execute("UPDATE submissions SET detail=zeroblob(2000000)")
    assert audit_snapshot(other, sid)["status"] == "unavailable"


@pytest.fixture
def signed(client, tmp_path):
    sid, _, _ = submitted(client)
    d, w = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    dp, wp = d.public_key().public_bytes_raw(), w.public_key().public_bytes_raw()
    with scheduler.connect(app.DB) as c:
        scheduler.initialize(c)
        scheduler.register_worker(c, "test", wp)
        job = scheduler.dispatch(c, "test", d, IMAGE, 100)
        signed = scheduler.sign_result(
            job["job"],
            d.public_key(),
            w,
            job["statement"],
            job["proof"],
            "accepted",
            DIAGNOSTICS,
            101,
        )
        scheduler.finalize(c, signed, DIAGNOSTICS, 101)
        scheduler.register_worker(
            c, "test", Ed25519PrivateKey.generate().public_key().public_bytes_raw()
        )
    return snapshot(tmp_path), sid, dp, wp


def test_signed_result_distinguishes_local_keys_and_operator_pins(signed):
    path, sid, dp, wp = signed
    local = audit_snapshot(path, sid)
    assert local["status"] == "consistent" and local["worker_evidence"] == "snapshot_keys_only"
    pinned = audit_snapshot(path, sid, dispatcher_public=dp, worker_public=wp)
    assert pinned["status"] == "consistent" and pinned["worker_evidence"] == "matched_external_keys"
    assert audit_snapshot(path, sid, dispatcher_public=dp)["status"] == "failed"
    assert (
        audit_snapshot(path, sid, dispatcher_public=wp, worker_public=dp)["reason"]
        == "external_key_mismatch"
    )
    assert not pinned["publication_authorized"]


@pytest.mark.parametrize(
    ("sql", "problem"),
    [
        (
            "DROP TRIGGER signed_receipts_no_update; UPDATE signed_receipts SET finalized_at=700",
            "worker_signatures",
        ),
        (
            "DROP TRIGGER signed_receipts_no_update; UPDATE signed_receipts SET envelope=json_set(envelope,'$.signature',lower(hex(zeroblob(64))))",
            "worker_signatures",
        ),
        (
            "DROP TRIGGER signed_job_identity; UPDATE signed_jobs SET result_sha256='bad'",
            "receipt_binding",
        ),
        ("DROP TABLE signed_receipts", "partial_receipt"),
    ],
)
def test_signed_history_tampering_fails(signed, sql, problem):
    path, sid, _, _ = signed
    with sqlite3.connect(path) as c:
        c.executescript(sql)
    assert audit_snapshot(path, sid)["reason"] == problem


def test_pre_signature_job_is_incomplete(signed):
    path, sid, dp, wp = signed
    with sqlite3.connect(path) as c:
        c.executescript("DROP TABLE signed_receipts; DROP TABLE signed_job_keys;")
    result = audit_snapshot(path, sid, dispatcher_public=dp, worker_public=wp)
    assert result["status"] == "incomplete" and "historical_signatures" in result["missing"]


@pytest.mark.parametrize("state", ["rejected", "expired", "infrastructure_error"])
def test_altered_state_does_not_hide_signed_acceptance(signed, state):
    path, sid, _, _ = signed
    with sqlite3.connect(path) as c:
        c.execute("DROP TRIGGER signed_job_identity")
        c.execute("UPDATE signed_jobs SET state=?", (state,))
    assert audit_snapshot(path, sid)["reason"] == "job_state"


def test_owner_review_permission_can_be_withdrawn_and_never_confers_rights(client, tmp_path):
    from tests.test_privacy_review import acknowledge

    sid, _, owner = submitted(client)
    accept(sid)
    assert acknowledge(client, owner).is_success
    url = "/api/owners/publication-review/" + sid
    status = client.get(url, headers=owner).json()
    hashes = {key: status[key] for key in ("manifest_sha256", "artifact_sha256")}
    for decision in ["allow_review", "withdraw"]:
        assert client.post(url, headers=owner, json=hashes | {"intent": decision}).is_success
        path = tmp_path / (decision + ".db")
        backup(Path(app.DB), path)
        result = audit_snapshot(path, sid)
        assert result["status"] == "consistent"
        assert result["owner_review_intent"][decision] == 1
        assert sum(result["owner_review_intent"].values()) == 1
        assert not result["rights_and_licenses_verified"] and not result["publication_authorized"]
    with sqlite3.connect(path) as c:
        c.execute("DROP TRIGGER publication_intents_no_update")
        c.execute("UPDATE publication_intents SET artifact_sha256='changed'")
    assert audit_snapshot(path, sid)["reason"] == "review_intent_binding"


def test_operator_acceptance_has_no_external_authority(accepted):
    path, sid = accepted
    result = audit_snapshot(path, sid, dispatcher_public=b"a" * 32, worker_public=b"b" * 32)
    assert result["status"] == "incomplete"
    assert result["missing"] == ["signed_job"]
