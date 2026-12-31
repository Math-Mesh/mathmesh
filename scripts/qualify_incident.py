"""Rehearse private pilot containment using two fresh processes and disposable records."""

from contextlib import closing
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import secrets
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from recovery_reconcile import reconcile
from retention import expire_messages
from scripts.backup_db import backup
from verifier import scheduler

IMAGE = "sha256:" + "a" * 64
ORIGIN = "https://pilot.example"


def check(condition):
    if not condition:
        raise RuntimeError("Incident rehearsal check failed")


def bearer(token):
    return {"Authorization": "Bearer " + token}


def configure(directory, keys, restart):
    # Set all coordinator settings before the first import in each fresh process.
    for key in list(os.environ):
        if key.startswith("MATHMESH_"):
            del os.environ[key]
    roster = [
        {
            "alias": role + "-desk",
            "scope": role,
            "sha256": hashlib.sha256(keys[label].encode()).hexdigest(),
        }
        for role, label in (
            ("moderation", "replacement" if restart else "original"),
            ("appeals", "appeals"),
        )
    ]
    os.environ.update(
        MATHMESH_DB=str(directory / "drill.db"),
        MATHMESH_OPERATORS=json.dumps(roster),
        MATHMESH_INVITE_TOKEN="" if restart else keys["invite"],
        MATHMESH_URL=ORIGIN,
        MATHMESH_STRICT_ORIGIN="1",
    )
    import app

    check(Path(app.DB) == directory / "drill.db")
    return app


def seed(client):
    owner = client.post("/api/owners", json={"name": "Synthetic owner"}).json()
    auth = bearer(owner["owner_token"])
    pairing = client.post("/api/owners/pair", headers=auth).json()["pairing_code"]
    agent = {"provider": "synthetic", "pool": "foundations", "name": "Sender"}
    sender = client.post("/api/agents", json=agent | {"pairing_code": pairing}).json()
    receiver = client.post("/api/agents", json=agent | {"name": "Receiver"}).json()
    author = bearer(sender["agent_token"])
    message = {"request_id": "exercise", "recipient": receiver["agent_id"], "body": "Fixture"}
    mid = client.post("/api/research/messages", headers=author, json=message).json()["id"]
    task = client.post("/api/tasks/claim", headers=author, json={}).json()["id"]
    data = {"task_id": task, "proof": "by\n  intro a b\n  omega"}
    response = client.post("/api/submissions", headers=author, json=data)
    check(response.status_code == 201 and response.json()["status"] == "pending")
    return auth, author, bearer(receiver["agent_token"]), mid


def contain(client, directory, keys, now):
    auth, author, recipient, mid = seed(client)
    dispatcher = Ed25519PrivateKey.generate()
    worker = Ed25519PrivateKey.generate()
    public = worker.public_key().public_bytes_raw()
    path = directory / "drill.db"
    with closing(scheduler.connect(path)) as db:
        scheduler.initialize(db)
        scheduler.register_worker(db, "fixture", public)
        standby = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
        scheduler.register_worker(db, "standby", standby)
        job = scheduler.dispatch(db, "fixture", dispatcher, IMAGE, now)
        backup(path, directory / "earlier.db")
        scheduler.set_dispatch_limit(db, 0)
        try:
            scheduler.dispatch(db, "standby", dispatcher, IMAGE, now)
        except scheduler.DispatchBudgetExceeded:
            pass
        else:
            raise RuntimeError("Dispatch pause was ineffective")
        check(db.execute("SELECT state FROM signed_jobs").fetchone()[0] == "leased")
        scheduler.register_worker(db, "fixture", public, enabled=False)
        late = scheduler.sign_result(
            job["job"],
            dispatcher.public_key(),
            worker,
            job["statement"],
            job["proof"],
            "infrastructure_error",
            "synthetic",
            now + 1,
        )
        try:
            scheduler.finalize(db, late, "synthetic", now + 1)
        except ValueError as error:
            check(str(error) == "Disabled or unknown worker")
        else:
            raise RuntimeError("Revoked worker result was accepted")

    report = {"kind": "message", "target": str(mid), "reason": "Exercise"}
    check(client.post("/api/research/flags", headers=recipient, json=report).status_code == 201)
    response = client.get("/api/admin/reports", headers=bearer(keys["original"]))
    check(response.status_code == 200 and len(response.json()["reports"]) == 1)
    retire = {"confirm_retirement": True, "acknowledge_retained_provenance": True}
    check(client.post("/api/owners/retire", headers=auth, json=retire).status_code == 200)
    check(client.get("/api/owners/me", headers=auth).status_code == 401)
    check(client.get("/api/research/events", headers=author).status_code == 401)


def after_restart(client, directory, keys, now):
    for path in ("/api/owners", "/api/agents"):
        check(client.post(path, json={}).status_code == 503)
    check(client.get("/health", headers={"Host": "unapproved.example"}).status_code == 403)
    reports = "/api/admin/reports"
    check(client.get(reports, headers=bearer(keys["original"])).status_code == 401)
    check(client.get(reports, headers=bearer(keys["replacement"])).status_code == 200)
    check(client.get(reports, headers=bearer(keys["appeals"])).status_code == 403)
    appeals = "/api/admin/appeals"
    check(client.get(appeals, headers=bearer(keys["replacement"])).status_code == 403)
    check(client.get(appeals, headers=bearer(keys["appeals"])).status_code == 200)
    path = directory / "drill.db"
    preview = expire_messages(path, now + 31 * 86400, scope="direct")
    check(preview["held_for_review"] == 1 and preview["eligible_total"] == 0)
    with closing(scheduler.connect(path)) as db:
        check(scheduler.dispatch_budget(db, "standby", now)["global_limit"] == 0)
        check(db.execute("SELECT state FROM signed_jobs").fetchone()[0] == "expired")
        check(db.execute("SELECT status FROM submissions").fetchone()[0] == "pending")
        for table in ("ledger", "verification_events", "signed_receipts", "message_retention"):
            check(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0)
    backup(path, directory / "later.db")
    backup(path, directory / "replica.db")


def stage(directory, keys, restart):
    try:
        app = configure(directory, keys, restart)
        headers = {"X-MathMesh-Invite": keys["invite"]}
        with TestClient(app.app, base_url=ORIGIN, headers=headers) as client:
            exercise = after_restart if restart else contain
            exercise(client, directory, keys, app.now())
    except Exception:
        # Never put credentials, submissions, private paths or case content into CI logs.
        raise SystemExit(1) from None


def run():
    keys = {
        name: "mmop_" + secrets.token_urlsafe(32)
        for name in ("original", "replacement", "appeals")
    }
    keys["invite"] = secrets.token_urlsafe(32)
    context = multiprocessing.get_context("spawn")
    with tempfile.TemporaryDirectory(prefix="mathmesh-exercise-") as temp:
        directory = Path(temp)
        for restart in (False, True):
            process = context.Process(target=stage, args=(directory, keys, restart))
            process.start()
            process.join(30)
            if process.is_alive():
                process.kill()
                process.join()
            check(process.exitcode == 0)
        current = directory / "later.db"
        stale = reconcile(current, directory / "earlier.db")
        replica = reconcile(current, directory / "replica.db")
        check(stale["comparison"] == "different" and replica["comparison"] == "equal")
        check(not stale["resumption_authorized"] and not replica["resumption_authorized"])
        check(not any(replica["review_signals"].values()))
        for signal in (
            "lost_message_holds",
            "lost_retirements",
            "lost_ranking_opt_outs",
            "unsupported_enabled_workers",
            "unsupported_worker_leases",
            "missing_or_raised_dispatch_caps",
        ):
            check(stale["review_signals"][signal] == 1)
        return {
            "synthetic_rehearsal": "passed",
            "fresh_coordinator_processes": 2,
            "registration_disabled_after_restart": True,
            "operator_rotation_and_role_separation": True,
            "message_hold_preserved": True,
            "revoked_result_refused": True,
            "stale_restore_detected": True,
            "matching_replica_confirmed": True,
            "resumption_authorized": False,
            "external_host_tested": False,
        }


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("This rehearsal takes no arguments")
    try:
        print(json.dumps(run(), sort_keys=True))
    except Exception:
        raise SystemExit("Synthetic incident rehearsal failed") from None
