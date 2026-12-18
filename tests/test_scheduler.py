from tests.synthetic_evidence import DIAGNOSTICS

"""Real signature/transaction tests with synthetic verification outcomes; no Lean execution."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import app as coordinator
from tests.test_security import pending
from verifier import scheduler as queue

IMAGE = "sha256:" + "a" * 64
INSTANT = 100000


@pytest.fixture
def signing(client):
    _, _, submitted = pending(client)
    dispatcher = Ed25519PrivateKey.generate()
    worker = Ed25519PrivateKey.generate()
    with queue.connect(coordinator.DB) as c:
        queue.initialize(c)
        queue.register_worker(c, "worker", worker.public_key().public_bytes_raw())
    return submitted["submission_id"], dispatcher, worker


def dispatched(dispatcher):
    with queue.connect(coordinator.DB) as c:
        return queue.dispatch(c, "worker", dispatcher, IMAGE, INSTANT)


def result(job, dispatcher, worker, outcome="accepted", diagnostics=DIAGNOSTICS, instant=INSTANT):
    return queue.sign_result(
        job["job"],
        dispatcher.public_key(),
        worker,
        job["statement"],
        job["proof"],
        outcome,
        diagnostics,
        instant,
    )


def test_separate_signatures_finalize_once_and_preserve_snapshot(client, signing):
    sid, dispatcher, worker = signing
    job = dispatched(dispatcher)
    envelope = result(job, dispatcher, worker)
    with queue.connect(coordinator.DB) as c:
        assert queue.finalize(c, envelope, DIAGNOSTICS, INSTANT)["outcome"] == "accepted"
        assert (
            c.execute("SELECT status FROM submissions WHERE id=?", (sid,)).fetchone()[0]
            == "verified"
        )
        assert c.execute("SELECT count(*) FROM ledger").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM verification_events").fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM contribution_manifests").fetchone()[0] == 1
        with pytest.raises(ValueError, match="consumed"):
            queue.finalize(c, envelope, DIAGNOSTICS, INSTANT)
    # A dispatcher can sign jobs but cannot impersonate the worker result authority.
    forged = queue.seal(envelope["payload"], dispatcher)
    with queue.connect(coordinator.DB) as c:
        with pytest.raises(ValueError, match="authority"):
            queue.finalize(c, forged, DIAGNOSTICS, INSTANT)


def test_concurrent_dispatch_has_one_reservation(client, signing):
    _, dispatcher, worker = signing
    with queue.connect(coordinator.DB) as c:
        queue.register_worker(c, "second", worker.public_key().public_bytes_raw())

    def attempt(worker_id):
        with queue.connect(coordinator.DB) as c:
            try:
                return queue.dispatch(c, worker_id, dispatcher, IMAGE, INSTANT)
            except ValueError:
                return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, ["worker", "second"]))
    assert sum(r is not None for r in results) == 1
    with queue.connect(coordinator.DB) as c:
        assert c.execute("SELECT count(*) FROM signed_jobs WHERE state='leased'").fetchone()[0] == 1


def test_diagnostic_tampering_and_stale_state_roll_back_receipt_and_credit(client, signing):
    sid, dispatcher, worker = signing
    job = dispatched(dispatcher)
    envelope = result(job, dispatcher, worker)
    with queue.connect(coordinator.DB) as c:
        with pytest.raises(ValueError, match="fingerprint"):
            queue.finalize(c, envelope, "changed", INSTANT)
        c.execute(
            "UPDATE tasks SET status='open' WHERE id=(SELECT task FROM submissions WHERE id=?)",
            (sid,),
        )
        c.commit()
        with pytest.raises(RuntimeError, match="Task no longer"):
            queue.finalize(c, envelope, DIAGNOSTICS, INSTANT)
        assert c.execute("SELECT state FROM signed_jobs").fetchone()[0] == "leased"
        assert c.execute("SELECT count(*) FROM ledger").fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM verification_events").fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM signed_receipts").fetchone()[0] == 0
        assert (
            c.execute("SELECT status FROM submissions WHERE id=?", (sid,)).fetchone()[0]
            == "pending"
        )


def test_expiry_rotation_and_retry_cap_leave_infrastructure_pending(client, signing):
    sid, dispatcher, worker = signing
    job = dispatched(dispatcher)
    old = result(job, dispatcher, worker)
    replacement = Ed25519PrivateKey.generate()
    with queue.connect(coordinator.DB) as c:
        queue.register_worker(c, "worker", replacement.public_key().public_bytes_raw())
        with pytest.raises(ValueError, match="authority"):
            queue.finalize(c, old, DIAGNOSTICS, INSTANT)
        for _ in range(2):
            attempt = queue.dispatch(c, "worker", dispatcher, IMAGE, INSTANT)
            envelope = result(
                attempt,
                dispatcher,
                replacement,
                "infrastructure_error",
                "Synthetic runtime failure",
            )
            queue.finalize(c, envelope, "Synthetic runtime failure", INSTANT)
        with pytest.raises(ValueError, match="retries"):
            queue.dispatch(c, "worker", dispatcher, IMAGE, INSTANT)
        assert (
            c.execute("SELECT status FROM submissions WHERE id=?", (sid,)).fetchone()[0]
            == "pending"
        )
        assert c.execute("SELECT count(*) FROM ledger").fetchone()[0] == 0


def test_expired_or_disabled_results_do_not_apply(client, signing):
    _, dispatcher, worker = signing
    job = dispatched(dispatcher)
    envelope = result(job, dispatcher, worker)
    with queue.connect(coordinator.DB) as c:
        with pytest.raises(ValueError, match="Expired"):
            queue.finalize(c, envelope, DIAGNOSTICS, INSTANT + 600)
        queue.register_worker(c, "worker", worker.public_key().public_bytes_raw(), enabled=False)
        with pytest.raises(ValueError, match="Disabled"):
            queue.finalize(c, envelope, DIAGNOSTICS, INSTANT)
        assert c.execute("SELECT count(*) FROM verification_events").fetchone()[0] == 0


def test_signed_input_pin_and_axiom_report_checks(client, signing):
    _, dispatcher, worker = signing
    job = dispatched(dispatcher)
    with pytest.raises(ValueError, match="Statement"):
        queue.sign_result(
            job["job"],
            dispatcher.public_key(),
            worker,
            "False",
            job["proof"],
            "accepted",
            DIAGNOSTICS,
            INSTANT,
        )
    bad = result(job, dispatcher, worker, diagnostics="'mesh_target' depends on axioms: [sorryAx]")
    with queue.connect(coordinator.DB) as c:
        with pytest.raises(ValueError, match="axiom"):
            queue.finalize(c, bad, "'mesh_target' depends on axioms: [sorryAx]", INSTANT)
    modified = deepcopy(job["job"])
    modified["payload"]["image_id"] = "mutable-tag"
    with pytest.raises(ValueError, match="Mutable"):
        queue.open_signed(modified, dispatcher.public_key(), "job", INSTANT)
    with queue.connect(coordinator.DB) as c:
        queue.register_worker(c, "worker", dispatcher.public_key().public_bytes_raw())
        with pytest.raises(ValueError, match="separate"):
            queue.dispatch(c, "worker", dispatcher, IMAGE, INSTANT)


def test_bounded_decoding_rejects_duplicates_nonfinite_and_deep_input():
    for raw in [
        b"x" * 8193,
        b'{"payload":1,"payload":2}',
        b"NaN",
        b"\xff",
        b"[" * 2000 + b"]" * 2000,
    ]:
        with pytest.raises(ValueError):
            queue.decode_envelope(raw)
    assert queue.decode_envelope(json.dumps({"example": True}).encode()) == {"example": True}


def test_scheduler_receipts_survive_backup_restore(client, signing, tmp_path):
    from pathlib import Path
    from scripts.backup_db import backup

    sid, dispatcher, worker = signing
    job = dispatched(dispatcher)
    signed = result(job, dispatcher, worker)
    restored = tmp_path / "restored-scheduler.db"
    backup(Path(coordinator.DB), restored)
    with queue.connect(restored) as c:
        queue.initialize(c)
        queue.finalize(c, signed, DIAGNOSTICS, INSTANT)
        assert c.execute("SELECT count(*) FROM ledger").fetchone()[0] == 1
        assert (
            c.execute("SELECT status FROM submissions WHERE id=?", (sid,)).fetchone()[0]
            == "verified"
        )
        with pytest.raises(ValueError, match="consumed"):
            queue.finalize(c, signed, DIAGNOSTICS, INSTANT)


def test_complete_source_fingerprint_and_legacy_protocol_fail_closed(client, signing, monkeypatch):
    _, dispatcher, worker = signing
    packet = dispatched(dispatcher)
    job = packet["job"]
    assert job["payload"]["version"] == 3
    from verifier.review import build
    from verifier.exchange import sha256

    assert job["payload"]["source_sha256"] == sha256(
        build(packet["statement"], packet["proof"]).encode()
    )
    legacy = deepcopy(job["payload"])
    legacy["version"] = 2
    with pytest.raises(ValueError, match="version"):
        queue.open_signed(queue.seal(legacy, dispatcher), dispatcher.public_key(), "job", INSTANT)
    envelope = result(packet, dispatcher, worker)
    monkeypatch.setattr(queue, "source_text", lambda statement, proof: "Changed compiler wrapper")
    with pytest.raises(ValueError, match="Source"):
        result(packet, dispatcher, worker)
    with queue.connect(coordinator.DB) as c:
        with pytest.raises(ValueError, match="Source"):
            queue.finalize(c, envelope, DIAGNOSTICS, INSTANT)
        with pytest.raises(ValueError, match="Source"):
            queue.resume(c, "worker", dispatcher.public_key(), IMAGE, INSTANT)
        assert c.execute("SELECT count(*) FROM ledger").fetchone()[0] == 0
        assert c.execute("SELECT state FROM signed_jobs").fetchone()[0] == "leased"


@pytest.mark.parametrize("outcome", ["accepted", "rejected", "infrastructure_error"])
def test_signed_receipt_survives_rotation_and_restore(signing, tmp_path, outcome):
    from pathlib import Path
    import sqlite3
    from scripts.backup_db import backup
    from verifier.exchange import canonical

    _, dispatcher, worker = signing
    packet = dispatched(dispatcher)
    signed = result(packet, dispatcher, worker, outcome=outcome)
    restored = tmp_path / "receipt.db"
    with queue.connect(coordinator.DB) as c:
        queue.finalize(c, signed, DIAGNOSTICS, INSTANT + 1)
        new_key = Ed25519PrivateKey.generate().public_key()
        queue.register_worker(c, "worker", new_key.public_bytes_raw())
    backup(Path(coordinator.DB), restored)
    with queue.connect(restored) as c:
        queue.initialize(c)
        row = c.execute("SELECT * FROM signed_receipts JOIN signed_job_keys USING(job)").fetchone()
        assert row["job"] == signed["payload"]["job_id"]
        assert row["dispatcher_public"] == dispatcher.public_key().public_bytes_raw()
        assert row["worker_public"] == worker.public_key().public_bytes_raw()
        assert row["envelope"].encode() == canonical(signed)
        opened = queue.open_signed(
            json.loads(row["envelope"]), worker.public_key(), "result", row["finalized_at"]
        )
        assert opened["outcome"] == outcome
        for sql in [
            "DELETE FROM signed_receipts",
            "DELETE FROM signed_job_keys",
            "UPDATE signed_receipts SET finalized_at=0",
            "UPDATE signed_job_keys SET worker_public=randomblob(32)",
        ]:
            with pytest.raises(sqlite3.IntegrityError):
                c.execute(sql)


def test_changed_gateway_configuration_cannot_consume_old_lease(signing):
    _, dispatcher, worker = signing
    packet = dispatched(dispatcher)
    signed = result(packet, dispatcher, worker)
    other = Ed25519PrivateKey.generate().public_key()
    with queue.connect(coordinator.DB) as c:
        for key, image in [(other, IMAGE), (dispatcher.public_key(), "sha256:" + "b" * 64)]:
            with pytest.raises(ValueError):
                queue.finalize(
                    c, signed, DIAGNOSTICS, INSTANT, dispatcher_public=key, image_id=image
                )
            with pytest.raises(ValueError):
                queue.resume(c, "worker", key, image, INSTANT)
        assert c.execute("SELECT count(*) FROM signed_receipts").fetchone()[0] == 0
        assert c.execute("SELECT state FROM signed_jobs").fetchone()[0] == "leased"
        queue.finalize(
            c,
            signed,
            DIAGNOSTICS,
            INSTANT,
            dispatcher_public=dispatcher.public_key(),
            image_id=IMAGE,
        )


def test_legacy_lease_never_acquires_invented_signatures(signing):
    _, dispatcher, worker = signing
    packet = dispatched(dispatcher)
    signed = result(packet, dispatcher, worker)
    with queue.connect(coordinator.DB) as c:
        # Simulate a pre-upgrade database which lacked the key/receipt tables.
        c.executescript("DROP TABLE signed_job_keys; DROP TABLE signed_receipts;")
        queue.initialize(c)
        with pytest.raises(ValueError, match="Missing"):
            queue.finalize(c, signed, DIAGNOSTICS, INSTANT)
        with pytest.raises(ValueError, match="Missing"):
            queue.resume(c, "worker", dispatcher.public_key(), IMAGE, INSTANT)
        assert c.execute("SELECT count(*) FROM signed_receipts").fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM ledger").fetchone()[0] == 0
