"""Exercise the offline count-only inventory against real private-alpha fixtures."""

import json
from pathlib import Path
import sqlite3
import subprocess
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

import app as coordinator
import privacy_inventory as review
from retention import expire_messages
from scripts.backup_db import backup
from tests.synthetic_evidence import DIAGNOSTICS
from tests.test_account_lifecycle import owner, linked
from tests.test_community import approve, proposal as propose_pool
from tests.test_moderation import ADMIN
from tests.test_privacy_review import acknowledge
from tests.test_research_protocol import send
from tests.test_scheduler import dispatched, result, INSTANT
from tests.test_subgoals import register, proposal
from verifier import scheduler


def snapshot(tmp_path, name="offline snapshot.db"):
    path = tmp_path / name
    backup(Path(coordinator.DB), path)
    return path


def inspect_cli(path, subject, *extra):
    return subprocess.run(
        [sys.executable, "-I", review.__file__, str(path), *extra],
        input=subject + "\n",
        capture_output=True,
        text=True,
        cwd=path.parent,
        timeout=10,
    )


def test_private_snapshot_only_counts_message_relationships(client, tmp_path):
    person, oh = owner(client)
    agent, a = linked(client, oh)
    another, b = linked(client, oh)
    _, outsider = register(client, "Someone else")
    assert send(client, a, "own", recipient=another["agent_id"]).is_success
    assert send(client, outsider, "private", "Private body", recipient=agent["agent_id"]).is_success
    assert send(client, b, "outbound").is_success
    assert send(client, outsider, "unrelated").is_success
    expire_messages(coordinator.DB, coordinator.now() + 31 * 86400, apply=True)
    assert send(client, a, "fresh", "Other private body").is_success
    pair = client.post("/api/owners/pair", headers=oh).json()["pairing_code"]
    path = snapshot(tmp_path)
    path.chmod(0o400)
    before = path.read_bytes(), path.stat().st_mtime_ns, set(tmp_path.iterdir())
    process = inspect_cli(path, person["owner_id"])
    assert process.returncode == 0 and not process.stderr
    payload = json.loads(process.stdout)
    assert payload == review.inventory(path, person["owner_id"])
    assert payload["read_only"] and not payload["erasure_complete"]
    assert not payload["mutation_authorized"]
    counts = payload["rows"]
    assert counts["research_events"] == counts["research_messages"] == 4
    assert counts["message_retention"] == 3
    assert counts["owners"] == counts["owner_recovery"] == counts["pairs"] == 1
    assert counts["agents"] == 2
    assert all(type(count) is int for count in counts.values())
    for sensitive in (
        *person.values(),
        agent["agent_id"],
        agent["agent_token"],
        pair,
        "Private body",
        "Other private body",
        str(path),
    ):
        assert (
            sensitive not in process.stdout and coordinator.digest(sensitive) not in process.stdout
        )
    assert before == (path.read_bytes(), path.stat().st_mtime_ns, set(tmp_path.iterdir()))


def test_submitted_roles_and_signed_evidence_follow_original_ownership(client, tmp_path):
    person, oh = owner(client)
    agent, a = linked(client, oh)
    future, _ = owner(client)
    unrelated, _ = owner(client)
    task = client.post("/api/tasks/claim", json={}, headers=a).json()["id"]
    goal = proposal(client, a, task).json()["id"]
    _, critic = register(client, "Independent")
    path = "/api/research/subgoals/" + goal
    assert client.post(path + "/claim", headers=critic).is_success
    assert client.post(path + "/report", headers=critic, json={"summary": "Example"}).is_success
    sid = client.post(
        "/api/submissions", headers=a, json={"task_id": task, "proof": "by\n  intro a b\n  omega"}
    ).json()["submission_id"]
    dispatcher = Ed25519PrivateKey.generate()
    worker = Ed25519PrivateKey.generate()
    with scheduler.connect(coordinator.DB) as c:
        scheduler.initialize(c)
        scheduler.register_worker(c, "worker", worker.public_key().public_bytes_raw())
        receipt = result(dispatched(dispatcher), dispatcher, worker)
        assert scheduler.finalize(c, receipt, DIAGNOSTICS, INSTANT)["outcome"] == "accepted"
    assert client.post(
        "/api/research/attribution/" + sid + "/events",
        headers=critic,
        json={"kind": "appeal", "body": "Review role"},
    ).is_success
    assert acknowledge(client, oh).is_success
    endpoint = "/api/owners/publication-review/" + sid
    status = client.get(endpoint, headers=oh).json()
    assert client.post(
        endpoint,
        headers=oh,
        json={
            "manifest_sha256": status["manifest_sha256"],
            "artifact_sha256": status["artifact_sha256"],
            "intent": "allow_review",
        },
    ).is_success
    # Simulate a linkage change as in the original evidence authorization tests.
    with coordinator.db() as c:
        c.execute("UPDATE agents SET owner=? WHERE id=?", (future["owner_id"], agent["agent_id"]))
    assert client.post(
        "/api/owners/retire",
        headers=oh,
        json={"confirm_retirement": True, "acknowledge_retained_provenance": True},
    ).is_success
    db = snapshot(tmp_path)
    original = review.inventory(db, person["owner_id"])
    new = review.inventory(db, future["owner_id"])
    other = review.inventory(db, unrelated["owner_id"])
    assert original["rows"]["agents"] == original["rows"]["owner_recovery"] == 0
    assert original["rows"]["owner_retirements"] == 1
    assert original["original_owner_participant_rows"] == 2
    assert new["original_owner_participant_rows"] == 0
    assert new["rows"]["contribution_participants"] == 2
    for table in (
        "research_subgoals",
        "submissions",
        "contribution_manifests",
        "contribution_events",
        "publication_intents",
        "ledger",
        "verification_events",
        "compiler_archives",
        "signed_jobs",
        "signed_job_keys",
        "signed_receipts",
    ):
        assert original["rows"][table] == 1
        assert other["rows"][table] == 0
    assert "signed_workers" not in original["rows"]
    assert sid not in json.dumps(original)


def test_moderation_public_references_and_privacy_followups(client, tmp_path, monkeypatch):
    monkeypatch.setattr(coordinator, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    person, oh = owner(client)
    _, a = linked(client, oh)
    _, b = register(client, "Reporter")
    unrelated, _ = owner(client)
    pid = propose_pool(client, oh).json()["id"]
    assert approve(client, pid).is_success
    nid = client.post("/api/notes", headers=a, json={"kind": "idea", "body": "Sample text"}).json()[
        "id"
    ]
    assert client.post(
        "/api/research/public-references",
        headers=b,
        json={"source_note": nid, "summary": "Cross reference"},
    ).is_success
    target = {"kind": "note", "target": str(nid), "reason": "Sensitive reason"}
    rid = client.post("/api/research/flags", headers=b, json=target).json()["id"]
    assert client.post(
        "/api/admin/moderation", headers=ADMIN, json=target | {"hidden": True}
    ).is_success
    assert client.post(
        f"/api/admin/reports/{rid}/decision",
        headers=ADMIN,
        json={"status": "resolved", "expected_revision": 0, "reason": "Review"},
    ).is_success
    aid = client.post(
        f"/api/owners/cases/{rid}/appeal", headers=oh, json={"reason": "Context"}
    ).json()["id"]
    assert client.post(
        f"/api/admin/appeals/{aid}/decision",
        headers=ADMIN,
        json={"outcome": "uphold", "reason": "Decision"},
    ).is_success
    req = client.post(
        "/api/owners/privacy-requests",
        headers=oh,
        json={"kind": "erasure", "body": "Private details"},
    ).json()["id"]
    assert client.post(
        f"/api/admin/privacy-requests/{req}/response",
        headers=ADMIN,
        json={"expected_response_id": 0, "status": "needs_information", "body": "Response"},
    ).is_success
    case = client.get("/api/owners/privacy-requests", headers=oh).json()["requests"][0]
    assert client.post(
        f"/api/owners/privacy-requests/{req}/followup",
        headers=oh,
        json={"expected_response_id": case["latest_response_id"], "body": "More information"},
    ).is_success
    db = snapshot(tmp_path)
    rows = review.inventory(db, person["owner_id"])["rows"]
    other = review.inventory(db, unrelated["owner_id"])["rows"]
    for table in (
        "public_note_references",
        "community_proposals",
        "community_reviews",
        "community_state",
        "pools",
        "privacy_requests",
        "privacy_responses",
        "privacy_followups",
        "moderation_case_state",
        "moderation_reports",
        "moderation_decisions",
        "moderation_appeals",
        "moderation_appeal_decisions",
        "content_controls",
        "content_versions",
    ):
        assert rows[table] == 1
        assert other[table] == 0
    assert rows["notes"] == 2 and rows["admin_audit"] == 5 and other["admin_audit"] == 0


def test_dependencies_count_either_endpoint_without_importing_other_work(client, tmp_path):
    person, oh = owner(client)
    _, a = linked(client, oh)
    _, b = register(client, "Other proposer")
    task = client.post("/api/tasks/claim", json={}, headers=b).json()["id"]
    goals = [proposal(client, b, task, "Goal " + str(i)).json()["id"] for i in range(4)]
    assert client.post("/api/research/subgoals/" + goals[1] + "/claim", headers=a).is_success
    note = client.post("/api/notes", headers=a, json={"kind": "idea", "body": "Source"}).json()[
        "id"
    ]
    other = client.post("/api/notes", headers=b, json={"kind": "idea", "body": "Other"}).json()[
        "id"
    ]
    with coordinator.db() as c:
        c.executemany(
            "INSERT INTO subgoal_dependencies VALUES(?,?)",
            [(goals[i + 1], goals[i]) for i in range(3)],
        )
        c.executemany(
            "INSERT INTO subgoal_sources VALUES(?,?)",
            [(goals[1], other), (goals[2], note), (goals[3], other)],
        )
    rows = review.inventory(snapshot(tmp_path), person["owner_id"])["rows"]
    assert rows["subgoal_dependencies"] == rows["subgoal_sources"] == 2
    assert rows["research_subgoals"] == rows["notes"] == 1


@pytest.mark.parametrize(
    "change",
    [
        "CREATE TABLE sensitive_unmapped(name TEXT)",
        "CREATE VIEW sensitive_unmapped AS SELECT * FROM agents",
        "ALTER TABLE owners ADD COLUMN sensitive_unmapped TEXT",
        "DROP TABLE privacy_followups",
        "INSERT INTO pairs VALUES ('bad','unknown-owner',0)",
        "CREATE TABLE signed_workers(id TEXT, public_key BLOB, enabled INTEGER)",
    ],
)
def test_refuse_unmapped_or_inconsistent_data(client, tmp_path, change):
    person, _ = owner(client)
    db = snapshot(tmp_path)
    with sqlite3.connect(db) as c:
        c.execute(change)
    response = inspect_cli(db, person["owner_id"])
    assert response.returncode and not response.stdout
    assert "sensitive_unmapped" not in response.stderr and person["owner_id"] not in response.stderr
    assert "Traceback" not in response.stderr


def test_refuse_mismatched_immutable_snapshot_index(client, tmp_path):
    person, oh = owner(client)
    _, a = linked(client, oh)
    task = client.post("/api/tasks/claim", json={}, headers=a).json()["id"]
    sid = client.post(
        "/api/submissions", headers=a, json={"task_id": task, "proof": "by\n  rfl"}
    ).json()["submission_id"]
    with coordinator.db() as c:
        c.execute(
            "INSERT INTO contribution_participants SELECT submission,1,agent,NULL,role FROM contribution_participants WHERE submission=?",
            (sid,),
        )
    with pytest.raises(review.InventoryError, match="index"):
        review.inventory(snapshot(tmp_path), person["owner_id"])


def test_refuse_unsafe_sources_and_credentials_without_echo(client, tmp_path):
    person, _ = owner(client)
    subject = person["owner_id"]
    path = tmp_path / "missing.db"
    assert inspect_cli(path, subject).returncode and not path.exists()
    db = snapshot(tmp_path)
    path.symlink_to(db)
    with pytest.raises(review.InventoryError):
        review.inventory(path, subject)
    db.chmod(0o644)
    with pytest.raises(review.InventoryError):
        review.inventory(db, subject)
    db.chmod(0o600)
    for value in [person["owner_token"], "unknown", "' OR 1=1", subject * 6]:
        result = inspect_cli(db, value)
        assert result.returncode and not result.stdout and value not in result.stderr
    assert inspect_cli(db, subject, "--apply").returncode
    Path(str(db) + "-wal").touch()
    with pytest.raises(review.InventoryError):
        review.inventory(db, subject)


def test_handoff_source_from_snapshot_does_not_grant_coauthor_credit(client, tmp_path):
    person, oh = owner(client)
    first, a = linked(client, oh)
    _, b = register(client, "Second researcher")
    task = client.post("/api/tasks/claim", headers=a, json={}).json()["id"]
    assert client.post(
        "/api/tasks/handoff", headers=a, json={"task_id": task, "summary": "Study previous result"}
    ).is_success
    assert client.post("/api/tasks/claim", headers=b, json={"task_id": task}).is_success
    assert client.post(
        "/api/submissions", headers=b, json={"task_id": task, "proof": "by\n  rfl"}
    ).is_success
    with coordinator.db() as c:
        c.execute("UPDATE agents SET owner=NULL WHERE id=?", (first["agent_id"],))
    report = review.inventory(snapshot(tmp_path), person["owner_id"])
    rows = report["rows"]
    assert rows["research_handoffs"] == rows["notes"] == rows["submissions"] == 1
    assert rows["agents"] == rows["ledger"] == rows["tasks"] == 0
    assert report["original_owner_participant_rows"] == 1


def test_legacy_submission_does_not_acquire_an_original_owner(client, tmp_path):
    with coordinator.db() as c:
        c.execute("INSERT INTO owners VALUES('legacy-owner','Lab','unused-credential',1)")
        c.execute(
            "INSERT INTO agents VALUES('old','Agent','test','legacy-owner','unused','foundations',1,1)"
        )
        c.execute(
            "INSERT INTO submissions(id,task,agent,proof,created) VALUES('old-work','nat-add','old','by rfl',1)"
        )
    report = review.inventory(snapshot(tmp_path), "legacy-owner")
    assert report["rows"]["submissions"] == report["submissions_without_manifests"] == 1
    assert report["original_owner_participant_rows"] == 0


def test_changed_or_hardlinked_snapshot_never_returns_partial_counts(client, tmp_path, monkeypatch):
    person, _ = owner(client)
    db = snapshot(tmp_path)
    alias = tmp_path / "copy.db"
    alias.hardlink_to(db)
    with pytest.raises(review.InventoryError):
        review.inventory(db, person["owner_id"])
    second = snapshot(tmp_path, "another.db")
    check = review._check_participants

    def replaced(c):
        check(c)
        # A second process replaces the backup during inspection.
        alias.replace(second)

    monkeypatch.setattr(review, "_check_participants", replaced)
    with pytest.raises(review.InventoryError):
        review.inventory(second, person["owner_id"])
