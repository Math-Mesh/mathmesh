"""Read-only restore checks on disposable coordinator snapshots and synthetic outcomes."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

import app
import recovery_reconcile as check
from retention import expire_messages
from scripts.backup_db import backup
from tests.synthetic_evidence import DIAGNOSTICS
from tests.test_account_lifecycle import linked, owner
from tests.test_evidence_archive import submitted
from tests.test_moderation import ADMIN
from tests.test_privacy_review import acknowledge
from tests.test_research_protocol import send
from tests.test_scheduler import IMAGE, INSTANT, result
from tests.test_subgoals import proposal
from verifier import scheduler


def snapshot(tmp_path, name):
    path = tmp_path / name
    backup(Path(app.DB), path)
    return path


def invoke(tmp_path, *args):
    return subprocess.run(
        [sys.executable, "-I", check.__file__, *args],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=15,
    )


def test_cli_identical_copies_are_read_only_and_do_not_approve_resumption(client, tmp_path):
    person, oh = owner(client)
    _, agent = linked(client, oh)
    assert send(client, agent, "example", "Private body").is_success
    left = snapshot(tmp_path, "operator ?#1.db")
    right = snapshot(tmp_path, "restored.db")
    left.chmod(0o400)

    def files():
        return {
            path: (path.stat().st_mtime_ns, path.read_bytes())
            for path in tmp_path.iterdir()
            if path.is_file()
        }

    before = files()
    proc = invoke(tmp_path, left, right)
    assert proc.returncode == 0 and not proc.stderr
    report = json.loads(proc.stdout)
    assert report == check.reconcile(left, right)
    assert report["version"] == 2 and not any(report["review_signals"].values())
    assert report["comparison"] == "equal"
    assert report["read_only"] and not report["resumption_authorized"]
    assert report["tables"]["research_messages"]["unchanged"] == 1
    assert report["tables"]["budget_usage"]["unchanged"] == 1
    with app.db(read_only=True) as c:
        tables = {row[0] for row in c.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    assert set(report["tables"]) == tables
    assert not any(item in proc.stdout for item in (*person.values(), "Private body", str(left)))
    assert files() == before


def test_older_copy_exposes_lost_suspension_retirement_moderation_and_expiry(
    client, tmp_path, monkeypatch
):
    monkeypatch.setattr(app, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    person, oh = owner(client)
    agent, h = linked(client, oh)
    pair = client.post("/api/owners/pair", headers=oh).json()["pairing_code"]
    assert send(client, h, "example", "Private research message").is_success
    note = client.post(
        "/api/notes", headers=h, json={"kind": "idea", "body": "Flagged content"}
    ).json()
    old = snapshot(tmp_path, "stale.db")
    moderation = {
        "kind": "note",
        "target": str(note["id"]),
        "reason": "Sensitive review reason",
        "hidden": True,
    }
    assert client.post("/api/admin/moderation", headers=ADMIN, json=moderation).is_success
    policy = {
        "agent_id": agent["agent_id"],
        "message_limit": 0,
        "submission_limit": 0,
        "expires_at": 0,
    }
    assert client.post("/api/owners/agent-budget", headers=oh, json=policy).is_success
    assert client.post(
        "/api/owners/retire",
        headers=oh,
        json={"confirm_retirement": True, "acknowledge_retained_provenance": True},
    ).is_success
    assert expire_messages(app.DB, app.now() + 31 * 86400, apply=True)["expired"] == 1

    latest = snapshot(tmp_path, "reference.db")
    proc = invoke(tmp_path, latest, old)
    assert proc.returncode == 1 and not proc.stderr
    report = json.loads(proc.stdout)
    assert report["comparison"] == "different" and not report["resumption_authorized"]
    assert {name: value for name, value in report["review_signals"].items() if value} == {
        "restored_bodies": 1,
        "lost_hides": 1,
        "lost_retirements": 1,
        "lost_ranking_opt_outs": 1,
        "looser_budgets": 1,
        "owner_credentials": 1,
        "agent_credentials": 1,
        "pairing_records": 1,
        "recovery_credentials": 1,
    }
    counts = report["tables"]
    for table in (
        "owner_retirements",
        "owner_privacy",
        "agent_budgets",
        "content_controls",
        "admin_audit",
        "message_retention",
    ):
        assert counts[table]["reference_only"] == 1
    for table in ("owners", "agents", "research_messages"):
        assert counts[table]["changed"] == 1
    for table in ("owner_recovery", "pairs"):
        assert counts[table]["restored_only"] == 1
    for value in (
        *person.values(),
        agent["agent_id"],
        agent["agent_token"],
        pair,
        "Flagged content",
        "Private research message",
        "Sensitive review reason",
    ):
        assert value not in proc.stdout and app.digest(value) not in proc.stdout


def test_signed_results_and_withdrawn_intents_cannot_disappear_silently(client, tmp_path):
    sid, _, oh = submitted(client)
    dispatcher = Ed25519PrivateKey.generate()
    worker = Ed25519PrivateKey.generate()
    with closing(scheduler.connect(app.DB)) as c:
        scheduler.initialize(c)
        scheduler.register_worker(c, "worker", worker.public_key().public_bytes_raw())
        job = scheduler.dispatch(c, "worker", dispatcher, IMAGE, INSTANT)
        pending = snapshot(tmp_path, "pending.db")
        signed = result(job, dispatcher, worker)
        assert scheduler.finalize(c, signed, DIAGNOSTICS, INSTANT + 1)["outcome"] == "accepted"
        scheduler.set_dispatch_limit(c, 0)
    assert acknowledge(client, oh).is_success
    endpoint = "/api/owners/publication-review/" + sid
    current = client.get(endpoint, headers=oh).json()
    hashes = {key: current[key] for key in ("manifest_sha256", "artifact_sha256")}
    assert client.post(endpoint, headers=oh, json=hashes | {"intent": "allow_review"}).is_success
    consent = snapshot(tmp_path, "review-intent.db")
    assert client.post(endpoint, headers=oh, json=hashes | {"intent": "withdraw"}).is_success
    latest = snapshot(tmp_path, "latest.db")
    counts = check.reconcile(latest, pending)["tables"]
    for table in (
        "signed_receipts",
        "signed_dispatch_limits",
        "ledger",
        "verification_events",
        "compiler_archives",
    ):
        assert counts[table]["reference_only"] == 1
    for table in ("signed_jobs", "submissions", "tasks"):
        assert counts[table]["changed"] == 1
    assert check.reconcile(latest, consent)["review_signals"]["unsupported_review_intents"] == 1
    assert check.reconcile(consent, latest)["review_signals"]["unsupported_review_intents"] == 0
    assert check.reconcile(pending, consent)["review_signals"]["unsupported_review_intents"] == 1
    withdrawn = check.reconcile(latest, consent)["tables"]
    assert withdrawn["signed_receipts"]["unchanged"] == 1
    assert withdrawn["publication_intents"] == {
        "reference_only": 1,
        "restored_only": 0,
        "changed": 0,
        "unchanged": 1,
    }


def test_equal_size_and_composite_key_changes_are_not_missed(tmp_path):
    with app.db() as c:
        c.execute("INSERT INTO content_controls VALUES ('note','first',0), ('note','last',0)")
    restored = snapshot(tmp_path, "restore.db")
    with app.db() as c:
        c.execute("UPDATE content_controls SET hidden=1 WHERE target='first'")
        c.execute("UPDATE content_controls SET kind='subgoal' WHERE target='last'")
    reference = snapshot(tmp_path, "reference.db")
    report = check.reconcile(reference, restored)
    assert report["comparison"] == "different"
    assert report["tables"]["content_controls"] == {
        "reference_only": 1,
        "restored_only": 1,
        "changed": 1,
        "unchanged": 0,
    }


def test_branch_insertion_order_is_semantic_even_when_declared_fields_match(client, tmp_path):
    _, oh = owner(client)
    _, agent = linked(client, oh)
    task = client.post("/api/tasks/claim", headers=agent, json={}).json()["id"]
    first = proposal(client, agent, task, "First").json()["id"]
    assert proposal(client, agent, task, "Second").is_success
    old = snapshot(tmp_path, "previous.db")
    # Simulate reordering rows during an incorrect restore.
    with app.db() as c:
        c.execute("UPDATE research_subgoals SET rowid=rowid+10 WHERE id=?", (first,))
    latest = snapshot(tmp_path, "reordered.db")
    assert check.reconcile(latest, old)["tables"]["research_subgoals"]["changed"] == 1


def test_autoincrement_history_is_compared_even_when_records_match(client, tmp_path):
    owner(client)
    earlier = snapshot(tmp_path, "before.db")
    with app.db() as c:
        c.execute("UPDATE sqlite_sequence SET seq=seq+1 WHERE name='owner_security_events'")
    later = snapshot(tmp_path, "after.db")
    result = check.reconcile(later, earlier)
    assert result["comparison"] == "different"
    assert result["tables"]["sqlite_sequence"]["changed"] == 1


@pytest.mark.parametrize(
    "issue",
    [
        "missing",
        "same",
        "symlink",
        "hardlink",
        "mode",
        "-shm",
        "-wal",
        "-journal",
        "corrupt",
        "empty",
        "ddl",
        "unknown",
        "version",
        "fk",
        "null_key",
        "duplicate_sequence",
    ],
)
def test_refuse_bad_snapshots_without_disclosing_details(tmp_path, issue):
    reference = snapshot(tmp_path, "private-reference.db")
    restored = snapshot(tmp_path, "restored.db")
    if issue == "missing":
        restored = tmp_path / "absent-secret.db"
    elif issue == "same":
        restored = reference
    elif issue == "symlink":
        alias = tmp_path / "alias.db"
        alias.symlink_to(restored)
        restored = alias
    elif issue == "hardlink":
        os.link(restored, tmp_path / "also.db")
    elif issue == "mode":
        restored.chmod(0o640)
    elif issue.startswith("-"):
        Path(str(restored) + issue).touch()
    elif issue in ("corrupt", "empty"):
        restored.write_bytes(b"secret marker" if issue == "corrupt" else b"")
    else:
        statement = {
            "ddl": "CREATE INDEX secret_marker ON owners(created)",
            "unknown": "CREATE TABLE secret_marker(id INTEGER PRIMARY KEY)",
            "version": "PRAGMA user_version=199",
            "fk": "INSERT INTO owner_retirements VALUES ('secret_marker',1)",
            "null_key": "INSERT INTO owners VALUES (NULL,'secret_marker','secret_marker',1)",
            "duplicate_sequence": "INSERT INTO sqlite_sequence VALUES ('notes',1),('notes',2)",
        }[issue]
        with closing(sqlite3.connect(restored)) as c:
            c.execute("PRAGMA foreign_keys=OFF")
            c.execute(statement)
            c.commit()
    proc = invoke(tmp_path, reference, restored)
    assert proc.returncode == 2 and not proc.stdout
    assert proc.stderr.strip() in {
        "unsafe_unavailable_or_unsupported_snapshot",
        "separate_snapshots_required",
        "foreign_key_failure",
        "schema_mismatch",
        "invalid_record_key",
        "ambiguous_record_order",
    }
    if issue == "missing":
        assert not restored.exists()


def test_mutation_during_comparison_discards_partial_report(tmp_path, monkeypatch):
    left = snapshot(tmp_path, "left.db")
    right = snapshot(tmp_path, "right.db")
    original = check._compare

    def change(a, b, table):
        if table == "owners":
            left.chmod(0o400)
        return original(a, b, table)

    monkeypatch.setattr(check, "_compare", change)
    with pytest.raises(check.ReconciliationError, match="snapshot_changed"):
        check.reconcile(left, right)


def test_expiration_categories_and_direction(client, tmp_path):
    _, oh = owner(client)
    _, h = linked(client, oh)
    for key, body in [("one", check.TOMBSTONE), ("two", "Personal notes")]:
        assert send(client, h, key, body).is_success
    old = snapshot(tmp_path, "old.db")
    assert send(client, h, "three", "Later message").is_success
    assert expire_messages(app.DB, app.now() + 31 * 86400, apply=True)["expired"] == 3
    latest = snapshot(tmp_path, "latest.db")
    signals = check.reconcile(latest, old)["review_signals"]
    assert (
        signals["missing_receipts_only"]
        == signals["restored_bodies"]
        == signals["missing_messages"]
        == 1
    )
    assert signals["lower_usage_counters"] == 1
    assert sum(signals.values()) == 4
    assert not any(check.reconcile(old, latest)["review_signals"].values())


@pytest.mark.parametrize("change", ["body", "request", "timestamp", "receipt"])
def test_distinguish_divergent_message_histories(client, tmp_path, change):
    _, oh = owner(client)
    _, h = linked(client, oh)
    assert send(client, h, "original", "Private body").is_success
    old = snapshot(tmp_path, "old.db")
    now = app.now() + 31 * 86400
    expire_messages(app.DB, now, apply=True)
    reference = snapshot(tmp_path, "reference.db")
    if change == "receipt":
        expire_messages(old, now + 1, apply=True)
    else:
        with closing(sqlite3.connect(old)) as db:
            trigger = db.execute(
                "SELECT sql FROM sqlite_schema WHERE name='messages_no_update'"
            ).fetchone()[0]
            db.execute("DROP TRIGGER messages_no_update")
            db.execute(
                {
                    "body": "UPDATE research_messages SET body='Unrelated'",
                    "request": "UPDATE research_messages SET request_id='another'",
                    "timestamp": "UPDATE research_messages SET created=created+1",
                }[change]
            )
            db.execute(trigger)
            db.commit()
    signals = check.reconcile(reference, old)["review_signals"]
    key = "changed_receipts" if change == "receipt" else "conflicting_messages"
    assert signals[key] == sum(signals.values()) == 1


@pytest.mark.parametrize("bad", ["digest", "body", "time"])
@pytest.mark.parametrize("reverse", [False, True])
def test_receipt_inconsistency_stops_comparison(client, tmp_path, bad, reverse):
    _, oh = owner(client)
    _, h = linked(client, oh)
    assert send(
        client, h, "example", "Secret body" if bad == "body" else check.TOMBSTONE
    ).is_success
    good = snapshot(tmp_path, "good.db")
    with app.db() as c:
        c.execute(
            "INSERT INTO message_retention SELECT id,?,? FROM research_messages",
            ("sensitive" if bad == "digest" else "a" * 64, "bad time" if bad == "time" else 42),
        )
    invalid = snapshot(tmp_path, "invalid.db")
    proc = invoke(tmp_path, *((invalid, good) if reverse else (good, invalid)))
    assert proc.returncode == 2 and not proc.stdout
    assert proc.stderr.strip() == "invalid_expiration_receipt"


@pytest.mark.parametrize("values", [(10, 1, 500), (1, 10, 500), (1, 1, 501), (1, 1, 499)])
def test_budget_relaxation_is_directional(client, tmp_path, values):
    _, oh = owner(client)
    agent, _ = linked(client, oh)
    with app.db() as c:
        c.execute("INSERT INTO agent_budgets VALUES(?,1,1,500)", (agent["agent_id"],))
    reference = snapshot(tmp_path, "reference.db")
    with app.db() as c:
        c.execute(
            "UPDATE agent_budgets SET message_limit=?,submission_limit=?,expires_at=?", values
        )
    restored = snapshot(tmp_path, "restore.db")
    flags = check.reconcile(reference, restored)["review_signals"]
    assert flags["looser_budgets"] == int(values != (1, 1, 499))
    assert flags["looser_budgets"] == sum(flags.values())


def test_recovery_token_rotation_and_benign_activity(client, tmp_path):
    person, oh = owner(client)
    _, h = linked(client, oh)
    old = snapshot(tmp_path, "old.db")
    assert send(client, h, "example").is_success
    active = snapshot(tmp_path, "active.db")
    assert check.reconcile(active, old)["review_signals"]["lower_usage_counters"] == 1
    assert not any(check.reconcile(old, active)["review_signals"].values())
    assert client.post(
        "/api/owners/recover", json={k: person[k] for k in ("owner_id", "recovery_token")}
    ).is_success
    latest = snapshot(tmp_path, "latest.db")
    flags = check.reconcile(latest, active)["review_signals"]
    assert (
        flags["owner_credentials"]
        == flags["agent_credentials"]
        == flags["recovery_credentials"]
        == 1
    )
    assert sum(flags.values()) == 3


@pytest.mark.parametrize("mode", ["rotate", "disable", "new", "unchanged"])
def test_worker_trust_and_dispatch_limits(tmp_path, mode):
    with closing(scheduler.connect(app.DB)) as db:
        scheduler.initialize(db)
        key = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
        scheduler.register_worker(db, "example", key)
        scheduler.set_dispatch_limit(db, 10)
        restored = snapshot(tmp_path, "restore.db")
        if mode == "rotate":
            scheduler.register_worker(
                db, "example", Ed25519PrivateKey.generate().public_key().public_bytes_raw()
            )
        elif mode == "disable":
            scheduler.register_worker(db, "example", key, enabled=False)
        elif mode == "new":
            scheduler.register_worker(
                db, "later", Ed25519PrivateKey.generate().public_key().public_bytes_raw()
            )
        scheduler.set_dispatch_limit(db, 5)
        scheduler.set_dispatch_limit(db, 0, worker_id="example")
        latest = snapshot(tmp_path, "latest.db")
    flags = check.reconcile(latest, restored)["review_signals"]
    assert flags["unsupported_enabled_workers"] == int(mode in {"rotate", "disable"})
    assert flags["missing_or_raised_dispatch_caps"] == 2
    reverse = check.reconcile(restored, latest)["review_signals"]
    assert reverse["missing_or_raised_dispatch_caps"] == 0
    assert reverse["unsupported_enabled_workers"] == int(mode in {"rotate", "new"})
