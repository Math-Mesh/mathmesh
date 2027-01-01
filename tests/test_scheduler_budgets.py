"""Budget only synthetic dispatches. Never invoke a proof executor."""

from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
import hashlib
import multiprocessing
from pathlib import Path
import sqlite3

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
import pytest

from scripts.backup_db import backup
from tests.synthetic_evidence import DIAGNOSTICS
from verifier import scheduler
from verifier.gateway import create_app

IMAGE = "sha256:" + "a" * 64
MIDNIGHT = 2 * 86400


@pytest.fixture
def pilot(client):
    # Keep app imports in the parent so spawned processes only open this test DB.
    import app
    from tests.test_security import pending

    pending(client)
    dispatcher = Ed25519PrivateKey.generate()
    worker = Ed25519PrivateKey.generate()
    with closing(scheduler.connect(app.DB)) as c:
        scheduler.initialize(c)
        scheduler.register_worker(c, "one", worker.public_key().public_bytes_raw())
        scheduler.register_worker(
            c, "two", Ed25519PrivateKey.generate().public_key().public_bytes_raw()
        )
    return app.DB, dispatcher, worker


def test_limits_are_operator_only_and_count_only(pilot):
    path, _, _ = pilot
    with closing(scheduler.connect(path)) as db:
        assert scheduler.dispatch_budget(db, "one", MIDNIGHT) == {
            "global_limit": 100,
            "worker_limit": 20,
            "remaining": 20,
            "resets_at": MIDNIGHT + 86400,
            "global_used": 0,
            "worker_used": 0,
        }
        for invalid in (-1, True, 1.5, 10001, "10", None):
            with pytest.raises(ValueError, match="Invalid daily"):
                scheduler.set_dispatch_limit(db, invalid)
        for worker_id in ("*", "unknown", "", 1):
            with pytest.raises(ValueError, match="Unknown"):
                scheduler.set_dispatch_limit(db, 0, worker_id=worker_id)
            with pytest.raises(ValueError, match="Unknown"):
                scheduler.dispatch_budget(db, worker_id, MIDNIGHT)
        for instant in (-1, True, 2**63, 1.5, "0"):
            with pytest.raises(ValueError, match="Invalid time"):
                scheduler.dispatch_budget(db, "one", instant)
        assert db.execute("SELECT count(*) FROM signed_dispatch_limits").fetchone()[0] == 0
        scheduler.set_dispatch_limit(db, 10000)
        scheduler.set_dispatch_limit(db, 4, worker_id="one")
        db.execute("PRAGMA query_only=ON")
        assert scheduler.dispatch_budget(db, "one", MIDNIGHT)["remaining"] == 4
        assert scheduler.dispatch_budget(db, "two", MIDNIGHT)["remaining"] == 20


def test_pre_upgrade_dispatch_counts_across_utc_boundary_and_rotation(pilot):
    path, dispatcher, worker = pilot
    with closing(scheduler.connect(path)) as db:
        old = scheduler.dispatch(db, "one", dispatcher, IMAGE, MIDNIGHT - 1)
        # Simulate upgrading an existing signed queue just after the day's last dispatch.
        db.executescript("DROP TABLE signed_dispatch_limits; DROP INDEX signed_jobs_by_expiry;")
        scheduler.initialize(db)
        scheduler.set_dispatch_limit(db, 1, worker_id="one")
        assert scheduler.dispatch_budget(db, "one", MIDNIGHT - 1)["remaining"] == 0
        assert scheduler.dispatch_budget(db, "one", MIDNIGHT)["global_used"] == 0
        assert scheduler.resume(db, "one", dispatcher.public_key(), IMAGE, MIDNIGHT) == old
        scheduler.register_worker(db, "one", worker.public_key().public_bytes_raw(), False)
        assert scheduler.dispatch_budget(db, "one", MIDNIGHT - 1)["worker_used"] == 1
        new_key = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
        scheduler.register_worker(db, "one", new_key)
        scheduler.dispatch(db, "one", dispatcher, IMAGE, MIDNIGHT)
        assert scheduler.dispatch_budget(db, "one", MIDNIGHT - 1)["global_used"] == 1
        assert scheduler.dispatch_budget(db, "one", MIDNIGHT)["global_used"] == 1
        scheduler.register_worker(db, "one", worker.public_key().public_bytes_raw())
        with pytest.raises(scheduler.DispatchBudgetExceeded):
            scheduler.dispatch(db, "one", dispatcher, IMAGE, MIDNIGHT + 1)
        assert scheduler.dispatch_budget(db, "two", MIDNIGHT)["worker_used"] == 0
        scheduler.dispatch(db, "two", dispatcher, IMAGE, MIDNIGHT + 1)
        assert scheduler.dispatch_budget(db, "two", MIDNIGHT)["global_used"] == 2
        # Midnight refreshes the daily budget but cannot reset per-submission retries.
        with pytest.raises(ValueError, match="exhausted retries"):
            scheduler.dispatch(db, "one", dispatcher, IMAGE, MIDNIGHT + 86400)


def test_dispatch_rolls_back_an_unrecorded_lease_and_failed_attempts_still_count(pilot):
    from tests.test_scheduler import result

    path, dispatcher, worker = pilot
    with closing(scheduler.connect(path)) as db:
        scheduler.set_dispatch_limit(db, 2)
        db.executescript("""CREATE TEMP TRIGGER interrupt BEFORE INSERT ON signed_job_keys
                         BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END;""")
        with pytest.raises(sqlite3.IntegrityError, match="synthetic failure"):
            scheduler.dispatch(db, "one", dispatcher, IMAGE, MIDNIGHT)
        db.execute("DROP TRIGGER interrupt")
        assert scheduler.dispatch_budget(db, "one", MIDNIGHT)["remaining"] == 2
        scheduler.dispatch(db, "one", dispatcher, IMAGE, MIDNIGHT)
        instant = MIDNIGHT + 600
        packet = scheduler.dispatch(db, "one", dispatcher, IMAGE, instant)
        signed = result(packet, dispatcher, worker, "infrastructure_error", instant=instant)
        scheduler.finalize(db, signed, DIAGNOSTICS, instant)
        with pytest.raises(ValueError, match="consumed"):
            scheduler.finalize(db, signed, DIAGNOSTICS, instant)
        assert [r[0] for r in db.execute("SELECT state FROM signed_jobs ORDER BY expires")] == [
            "expired",
            "infrastructure_error",
        ]
        assert scheduler.dispatch_budget(db, "one", instant)["worker_used"] == 2
        with pytest.raises(scheduler.DispatchBudgetExceeded):
            scheduler.dispatch(db, "two", dispatcher, IMAGE, instant)
        assert db.execute("SELECT count(*) FROM ledger").fetchone()[0] == 0
        assert db.execute("SELECT status FROM submissions").fetchone()[0] == "pending"


@pytest.mark.parametrize("outcome", ["accepted", "rejected"])
def test_gateway_pause_preserves_completion_redelivery_and_receipts(pilot, outcome):
    from tests.test_scheduler import result

    path, dispatcher, worker = pilot
    bearer = "test-worker-capability"
    credentials = {"one": hashlib.sha256(bearer.encode()).hexdigest()}
    gateway = create_app(path, dispatcher, IMAGE, credentials, clock=lambda: MIDNIGHT + 10)
    with (
        closing(scheduler.connect(path)) as db,
        TestClient(gateway, headers={"Authorization": "Bearer " + bearer}) as client,
    ):
        route = "/v1/workers/one/"
        scheduler.set_dispatch_limit(db, 0, worker_id="one")
        denial = client.post(route + "job", json={})
        assert denial.status_code == 429 and denial.headers["Retry-After"] == "86390"
        assert scheduler.dispatch_budget(db, "one", MIDNIGHT)["global_used"] == 0
        scheduler.set_dispatch_limit(db, 1, worker_id="one")
        packet = client.post(route + "job", json={}).json()
        job_id = packet["job"]["payload"]["job_id"]
        scheduler.set_dispatch_limit(db, 0)
        assert client.post(route + "job", json={}).json() == packet
        signed = result(packet, dispatcher, worker, outcome, instant=MIDNIGHT + 10)
        frame = {"envelope": signed, "diagnostics": DIAGNOSTICS}
        assert client.post(route + "result", json=frame).json()["outcome"] == outcome
        assert client.post(route + "result", json=frame).status_code == 409
        assert client.post(route + "receipt", json={"job_id": job_id}).json()["state"] == outcome
        assert client.post(route + "job", json={}).status_code == 429
        summary = scheduler.dispatch_budget(db, "one", MIDNIGHT)
        assert summary["remaining"] == 0 and summary["worker_used"] == summary["global_used"] == 1


def _start_dispatchers(barrier):
    global _ready
    _ready = barrier


def _compete(path, name, key):
    dispatcher = Ed25519PrivateKey.from_private_bytes(key)
    with closing(scheduler.connect(path)) as db:
        _ready.wait()
        try:
            scheduler.dispatch(db, name, dispatcher, IMAGE, MIDNIGHT)
        except scheduler.DispatchBudgetExceeded:
            return False
        return True


def test_competing_writers_share_last_slot_and_preserve_limits_on_restore(client, pilot, tmp_path):
    from tests.test_security import pending

    path, dispatcher, _ = pilot
    pending(client)
    with closing(scheduler.connect(path)) as db:
        scheduler.set_dispatch_limit(db, 1)
        assert (
            db.execute("SELECT count(*) FROM submissions WHERE status='pending'").fetchone()[0] == 2
        )
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(
        max_workers=2,
        mp_context=context,
        initializer=_start_dispatchers,
        initargs=(context.Barrier(2, timeout=20),),
    ) as pool:
        keys = dispatcher.private_bytes_raw()
        jobs = [pool.submit(_compete, path, name, keys) for name in ("one", "two")]
        assert sum(j.result(timeout=60) for j in jobs) == 1
    restored = tmp_path / "restored.db"
    backup(Path(path), restored)
    for location in (path, restored):
        with closing(scheduler.connect(location)) as db:
            scheduler.initialize(db)
            winner = db.execute("SELECT worker FROM signed_jobs").fetchone()[0]
            other = "two" if winner == "one" else "one"
            assert scheduler.dispatch_budget(db, winner, MIDNIGHT)["worker_used"] == 1
            assert scheduler.dispatch_budget(db, other, MIDNIGHT)["remaining"] == 0
            with pytest.raises(scheduler.DispatchBudgetExceeded):
                scheduler.dispatch(db, other, dispatcher, IMAGE, MIDNIGHT)
            scheduler.set_dispatch_limit(db, 2)
            scheduler.dispatch(db, other, dispatcher, IMAGE, MIDNIGHT)
            assert scheduler.dispatch_budget(db, other, MIDNIGHT)["global_used"] == 2
