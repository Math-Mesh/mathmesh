"""Recover a private collaboration and signed synthetic acceptance without running Lean."""

from contextlib import closing
import hashlib
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import app
from privacy_inventory import inventory
from provenance_review import audit_snapshot
from scripts import encrypted_backup as archive
from scripts.backup_db import backup
from tests.synthetic_evidence import DIAGNOSTICS
from tests.test_account_lifecycle import linked, owner
from tests.test_research_branches import BASE, board, propose, report
from tests.test_scheduler import IMAGE, INSTANT, result
from verifier import scheduler


def reference_schema(monkeypatch, path):
    # Derive the expected schema from a separate, pristine coordinator with this worker setup.
    with monkeypatch.context() as clean:
        clean.setattr(app, "DB", str(path))
        app.init()
        with closing(scheduler.connect(path)) as c:
            scheduler.initialize(c)
        return archive.schema(path)


def accept_and_rotate():
    dispatcher = Ed25519PrivateKey.generate()
    worker = Ed25519PrivateKey.generate()
    pins = {
        "dispatcher_public": dispatcher.public_key().public_bytes_raw(),
        "worker_public": worker.public_key().public_bytes_raw(),
    }
    replacement = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    with closing(scheduler.connect(app.DB)) as c:
        scheduler.initialize(c)
        scheduler.register_worker(c, "worker", pins["worker_public"])
        packet = scheduler.dispatch(c, "worker", dispatcher, IMAGE, INSTANT)
        receipt = result(packet, dispatcher, worker)
        assert scheduler.finalize(c, receipt, DIAGNOSTICS, INSTANT + 1)["outcome"] == "accepted"
        scheduler.register_worker(c, "worker", replacement)
    return receipt, pins, replacement


def test_collaboration_and_historical_signatures_survive_restore(client, tmp_path, monkeypatch):
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    expected = reference_schema(monkeypatch, private / "reference.db")
    author, author_headers = owner(client)
    collaborator, collaborator_headers = owner(client)
    _, outsider = owner(client)
    _, lead = linked(client, author_headers)
    _, helper = linked(client, collaborator_headers)
    task = client.post("/api/tasks/claim", headers=lead, json={"task_id": "nat-add"}).json()["id"]
    note = client.post(
        "/api/notes", headers=helper, json={"kind": "idea", "body": "Compare both arguments."}
    ).json()["id"]
    roots = [
        propose(client, lead, task, title).json()["id"] for title in ("Induction", "Arithmetic")
    ]
    join = propose(client, lead, task, "Synthesis", depends_on=roots, source_notes=[note]).json()[
        "id"
    ]
    assert client.post(f"{BASE}/{join}/claim", headers=lead).status_code == 409
    for gid in roots:
        assert client.post(f"{BASE}/{gid}/claim", headers=helper).is_success
        report(client, helper, gid)
    assert client.post(f"{BASE}/{join}/claim", headers=lead).is_success
    report(client, lead, join)
    sid = client.post(
        "/api/submissions",
        headers=lead,
        json={"task_id": task, "proof": "by\n  intro a b\n  omega"},
    ).json()["submission_id"]
    attribution = "/api/research/attribution/" + sid
    original = client.get(attribution, headers=collaborator_headers).json()
    people = original["manifest"]["contributors"]
    assert people[0]["role"] == "proof_author" and people[0]["owner"] == author["owner_id"]
    assert {
        p["source"]
        for p in people
        if p["role"] == "research_reporter" and p["owner"] == collaborator["owner_id"]
    } == set(roots)

    receipt, pins, replacement = accept_and_rotate()
    evidence = "/api/owners/evidence/" + sid
    artifact = client.get(evidence, headers=author_headers).json()
    assert artifact["artifact"]["diagnostics"] == DIAGNOSTICS
    baseline = private / "baseline.db"
    backup(Path(app.DB), baseline)
    subjects = [author["owner_id"], collaborator["owner_id"]]
    before = [inventory(baseline, subject) for subject in subjects]
    assert [item["original_owner_participant_rows"] for item in before] == [5, 2]
    for item in before:
        rows = item["rows"]
        assert rows["subgoal_dependencies"] == 2 and rows["subgoal_sources"] == 1
        assert rows["signed_jobs"] == rows["signed_job_keys"] == rows["signed_receipts"] == 1
        assert rows["compiler_archives"] == rows["ledger"] == rows["verification_events"] == 1
        assert not item["erasure_complete"]

    key, encrypted, restored = (
        private / "vault.key",
        private / "backup.mmbak",
        private / "restore.db",
    )
    recipient = archive.keygen(key)
    trusted_digest = archive.create(Path(app.DB), encrypted, recipient, expected)
    assert hashlib.sha256(encrypted.read_bytes()).hexdigest() == trusted_digest
    with pytest.raises(ValueError, match="trusted receipt"):
        archive.restore(encrypted, restored, key, expected, "0" * 64)
    assert not restored.exists()
    archive.restore(encrypted, restored, key, expected, trusted_digest)

    # Review the unopened backup with independently retained pins, before startup migrations.
    assert [inventory(restored, subject) for subject in subjects] == before
    audit = audit_snapshot(restored, sid, **pins)
    assert audit["status"] == "consistent" and audit["worker_evidence"] == "matched_external_keys"
    assert audit["contributors"] == {
        "agents": 2,
        "original_owners": 2,
        "unowned_agents": 0,
        "roles": 7,
    }
    assert not audit["publication_authorized"]
    wrong = audit_snapshot(
        restored, sid, dispatcher_public=pins["dispatcher_public"], worker_public=replacement
    )
    assert wrong["reason"] == "external_key_mismatch"

    monkeypatch.setattr(app, "DB", str(restored))
    app.init()
    goals = {item["id"]: item for item in board(client, lead, task)}
    assert set(goals[join]["depends_on"]) == set(roots)
    assert [source["id"] for source in goals[join]["source_notes"]] == [note]
    assert all(goal["status"] == "reported" and not goal["blocked"] for goal in goals.values())
    current = client.get(attribution, headers=collaborator_headers).json()
    assert current["manifest"] == original["manifest"]
    assert current["manifest_sha256"] == original["manifest_sha256"]
    assert current["verification"]["result"] == "verified"
    assert client.get(evidence, headers=author_headers).json() == artifact
    assert client.get(evidence, headers=outsider).status_code == 404
    with closing(scheduler.connect(restored)) as c:
        scheduler.initialize(c)
        assert c.execute("SELECT public_key FROM signed_workers").fetchone()[0] == replacement
        with pytest.raises(ValueError):
            scheduler.finalize(c, receipt, DIAGNOSTICS, INSTANT + 2)
        assert tuple(c.execute("SELECT count(*), sum(xp) FROM ledger").fetchone()) == (1, 100)


def test_restore_incident_generations_after_key_rotation(tmp_path, monkeypatch):
    import multiprocessing
    import secrets
    from recovery_reconcile import reconcile
    from scripts.qualify_incident import stage

    work = tmp_path / "exercise"
    work.mkdir(mode=0o700)
    expected = reference_schema(monkeypatch, work / "reference.db")
    keys = {
        label: "mmop_" + secrets.token_urlsafe(32)
        for label in ("original", "replacement", "appeals")
    }
    keys["invite"] = secrets.token_urlsafe(32)
    ctx = multiprocessing.get_context("spawn")
    for restart in (False, True):
        process = ctx.Process(target=stage, args=(work, keys, restart))
        process.start()
        process.join(30)
        if process.is_alive():
            process.kill()
            process.join()
        assert process.exitcode == 0

    receipts = {}
    for name in ("earlier", "later"):
        public = archive.keygen(work / (name + ".key"))
        receipts[name] = archive.create(
            work / (name + ".db"), work / (name + ".mmbak"), public, expected
        )
    for name, other in (("earlier", "later"), ("later", "earlier")):
        source = work / (name + ".mmbak")
        target = work / (name + "-restored.db")
        key = work / (name + ".key")
        with pytest.raises(ValueError, match="trusted receipt"):
            archive.restore(source, target, key, expected, receipts[other])
        assert not target.exists()
        archive.restore(source, target, key, expected, receipts[name])
        assert target.stat().st_mode & 0o077 == 0
        result = reconcile(work / "later.db", target)
        assert not result["resumption_authorized"]
        flags = result["review_signals"]
        if name == "later":
            assert result["comparison"] == "equal" and not any(flags.values())
        else:
            assert result["comparison"] == "different"
            for signal in (
                "lost_message_holds",
                "lost_retirements",
                "lost_ranking_opt_outs",
                "owner_credentials",
                "agent_credentials",
                "recovery_credentials",
                "unsupported_enabled_workers",
                "unsupported_worker_leases",
                "missing_or_raised_dispatch_caps",
            ):
                assert flags[signal] == 1
    assert not list(work.glob(".mathmesh-private-*"))
