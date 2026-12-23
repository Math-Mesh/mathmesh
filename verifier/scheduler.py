"""Offline operator-only signed job scheduling. Never executes Lean or opens a listener."""

import sqlite3
from pathlib import Path
from contextlib import contextmanager
import json
import re
import secrets

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from verifier.exchange import canonical, sha256, check_input
from verifier.review import TOOLCHAIN, MATHLIB_REVISION, apply_result, audit, source_text

# All persisted scheduler generations have issued exactly ten-minute leases.
# Changing this duration requires migrating the dispatch-day calculation below.
LEASE_SECONDS = 600
DEFAULT_GLOBAL_DISPATCHES = 100
DEFAULT_WORKER_DISPATCHES = 20
MAX_DAILY_DISPATCHES = 10_000

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS signed_workers(
 id TEXT PRIMARY KEY, public_key BLOB NOT NULL, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)));
CREATE TABLE IF NOT EXISTS signed_dispatch_limits(
 scope TEXT PRIMARY KEY NOT NULL,
 daily_limit INTEGER NOT NULL CHECK(typeof(daily_limit)='integer' AND daily_limit BETWEEN 0 AND {MAX_DAILY_DISPATCHES}));
CREATE TABLE IF NOT EXISTS signed_jobs(
 id TEXT PRIMARY KEY, submission TEXT NOT NULL REFERENCES submissions(id), worker TEXT NOT NULL REFERENCES signed_workers(id),
 key_id TEXT NOT NULL, envelope TEXT NOT NULL, expires INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('leased','expired','accepted','rejected','infrastructure_error')),
 result_sha256 TEXT);
CREATE TABLE IF NOT EXISTS signed_job_keys(
 job TEXT PRIMARY KEY REFERENCES signed_jobs(id),
 dispatcher_public BLOB NOT NULL CHECK(length(dispatcher_public)=32),
 worker_public BLOB NOT NULL CHECK(length(worker_public)=32),
 CHECK(dispatcher_public!=worker_public));
CREATE TABLE IF NOT EXISTS signed_receipts(
 job TEXT PRIMARY KEY REFERENCES signed_jobs(id),
 envelope TEXT NOT NULL CHECK(length(envelope)<=8192),
 finalized_at INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS signed_keys_no_update BEFORE UPDATE ON signed_job_keys
 BEGIN SELECT RAISE(ABORT,'Dispatch public keys are immutable'); END;
CREATE TRIGGER IF NOT EXISTS signed_keys_no_delete BEFORE DELETE ON signed_job_keys
 BEGIN SELECT RAISE(ABORT,'Dispatch public keys are retained'); END;
CREATE TRIGGER IF NOT EXISTS signed_receipts_no_update BEFORE UPDATE ON signed_receipts
 BEGIN SELECT RAISE(ABORT,'Signed receipts are immutable'); END;
CREATE TRIGGER IF NOT EXISTS signed_receipts_no_delete BEFORE DELETE ON signed_receipts
 BEGIN SELECT RAISE(ABORT,'Signed receipts are retained'); END;
CREATE INDEX IF NOT EXISTS signed_jobs_by_expiry ON signed_jobs(expires,worker);
CREATE INDEX IF NOT EXISTS signed_jobs_by_submission ON signed_jobs(submission);
CREATE UNIQUE INDEX IF NOT EXISTS signed_jobs_one_submission ON signed_jobs(submission) WHERE state='leased';
CREATE UNIQUE INDEX IF NOT EXISTS signed_jobs_one_worker ON signed_jobs(worker) WHERE state='leased';
CREATE TRIGGER IF NOT EXISTS signed_job_identity BEFORE UPDATE ON signed_jobs
 WHEN NEW.id IS NOT OLD.id OR NEW.submission IS NOT OLD.submission OR NEW.worker IS NOT OLD.worker
 OR NEW.key_id IS NOT OLD.key_id OR NEW.envelope IS NOT OLD.envelope OR NEW.expires IS NOT OLD.expires
 OR OLD.state!='leased'
 BEGIN SELECT RAISE(ABORT,'Signed job identity and terminal state are immutable'); END;
CREATE TRIGGER IF NOT EXISTS signed_jobs_no_delete BEFORE DELETE ON signed_jobs
 BEGIN SELECT RAISE(ABORT,'Signed job history is retained'); END;
"""
JOB_FIELDS = {
    "version",
    "kind",
    "job_id",
    "worker_id",
    "key_id",
    "submission_id",
    "statement_sha256",
    "proof_sha256",
    "source_sha256",
    "toolchain",
    "mathlib_revision",
    "image_id",
    "issued_at",
    "expires_at",
}
RESULT_FIELDS = JOB_FIELDS | {"job_sha256", "outcome", "diagnostic_sha256"}
DOMAIN = b"mathmesh-worker-v3\0"


def require(value, text):
    if not value:
        raise ValueError(text)


def connect(path):
    connection = sqlite3.connect(
        Path(path).resolve(strict=True).as_uri() + "?mode=rw", uri=True, timeout=15
    )
    connection.row_factory = sqlite3.Row
    return connection


def initialize(connection):
    require(not connection.in_transaction, "Initialize outside a transaction")
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript(SCHEMA)


def decode_envelope(raw):
    require(type(raw) is bytes and len(raw) <= 8192, "Envelope byte limit")

    def unique(pairs):
        obj = {}
        for key, value in pairs:
            require(key not in obj, "Duplicate envelope field")
            obj[key] = value
        return obj

    try:
        decoded = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=unique,
            parse_constant=lambda _: (_ for _ in ()).throw(ValueError("Non-finite number")),
        )
        require(type(decoded) is dict, "Envelope must be an object")
        stack = [(decoded, 0)]
        nodes = 0
        while stack:
            value, depth = stack.pop()
            nodes += 1
            require(depth <= 8 and nodes <= 256, "Envelope structure limit")
            if type(value) is dict:
                stack.extend((item, depth + 1) for item in value.values())
            elif type(value) is list:
                stack.extend((item, depth + 1) for item in value)
        return decoded
    except (UnicodeError, RecursionError) as error:
        raise ValueError("Invalid envelope encoding") from error


@contextmanager
def transaction(c):
    require(not c.in_transaction, "Scheduler requires its own transaction")
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=15000")
    c.execute("BEGIN IMMEDIATE")
    try:
        yield
        c.commit()
    except BaseException:
        c.rollback()
        raise


def register_worker(c, worker_id, public_key, enabled=True):
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,80}", worker_id), "Invalid worker identity")
    Ed25519PublicKey.from_public_bytes(public_key)
    with transaction(c):
        c.execute(
            "INSERT INTO signed_workers VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET "
            "public_key=excluded.public_key,enabled=excluded.enabled",
            (worker_id, public_key, int(enabled)),
        )
        # Rotation/revocation immediately invalidates outstanding leases and allows safe retry.
        c.execute(
            "UPDATE signed_jobs SET state='expired' WHERE worker=? AND state='leased'", (worker_id,)
        )


def seal(payload, private_key):
    return {"payload": payload, "signature": private_key.sign(DOMAIN + canonical(payload)).hex()}


def open_signed(envelope, public_key, kind, instant):
    require(
        type(envelope) is dict and set(envelope) == {"payload", "signature"},
        "Invalid signed envelope",
    )
    payload = envelope["payload"]
    require(
        type(payload) is dict and set(payload) == (JOB_FIELDS if kind == "job" else RESULT_FIELDS),
        "Invalid payload shape",
    )
    require(
        payload["version"] == 3 and type(payload["version"]) is int and payload["kind"] == kind,
        "Wrong version or kind",
    )
    for field in ("job_id", "worker_id", "submission_id"):
        require(
            type(payload[field]) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", payload[field]),
            "Invalid job identity",
        )
    for field in ("key_id", "statement_sha256", "proof_sha256", "source_sha256"):
        require(
            type(payload[field]) is str and re.fullmatch(r"[a-f0-9]{64}", payload[field]),
            "Invalid hash",
        )
    require(
        payload["toolchain"] == TOOLCHAIN and payload["mathlib_revision"] == MATHLIB_REVISION,
        "Wrong toolchain",
    )
    require(
        type(payload["image_id"]) is str
        and re.fullmatch(r"sha256:[a-f0-9]{64}", payload["image_id"]),
        "Mutable image",
    )
    start, end = payload["issued_at"], payload["expires_at"]
    require(
        type(start) is int
        and type(end) is int
        and 0 < end - start <= LEASE_SECONDS
        and start <= instant < end,
        "Expired or future job",
    )
    if kind == "result":
        require(
            payload["outcome"] in ("accepted", "rejected", "infrastructure_error"), "Wrong outcome"
        )
        for field in ("job_sha256", "diagnostic_sha256"):
            require(
                type(payload[field]) is str and re.fullmatch(r"[a-f0-9]{64}", payload[field]),
                "Invalid result hash",
            )
    signature = envelope["signature"]
    require(
        type(signature) is str and re.fullmatch(r"[a-f0-9]{128}", signature),
        "Invalid signature encoding",
    )
    require(len(canonical(envelope)) <= 8192, "Envelope exceeds limit")
    try:
        public_key.verify(bytes.fromhex(signature), DOMAIN + canonical(payload))
    except InvalidSignature:
        raise ValueError("Invalid signing authority") from None
    return payload


class DispatchBudgetExceeded(ValueError):
    """New dispatches have reached the UTC day limit or have been paused."""


def set_dispatch_limit(c, daily_limit, *, worker_id=None):
    """Operator-only. Omitting the worker sets the database-wide cap."""
    require(
        type(daily_limit) is int and 0 <= daily_limit <= MAX_DAILY_DISPATCHES,
        "Invalid daily dispatch limit",
    )
    with transaction(c):
        if worker_id is not None:
            require(
                type(worker_id) is str
                and worker_id != "*"
                and c.execute("SELECT 1 FROM signed_workers WHERE id=?", (worker_id,)).fetchone(),
                "Unknown worker",
            )
        # The global scope cannot be a registered worker ID.
        scope = "*" if worker_id is None else worker_id
        c.execute(
            """INSERT INTO signed_dispatch_limits(scope,daily_limit) VALUES(?,?)
            ON CONFLICT(scope) DO UPDATE SET daily_limit=excluded.daily_limit""",
            (scope, daily_limit),
        )


def dispatch_budget(c, worker_id, instant):
    """Read one consistent, count-only snapshot for a registered worker and UTC day."""
    require(type(instant) is int and 0 <= instant < 2**63 - 86400 - LEASE_SECONDS, "Invalid time")
    require(type(worker_id) is str and worker_id != "*", "Unknown worker")
    start = instant - instant % 86400
    reset = start + 86400
    # Expiry is immutable even on revocation. Shift both bounds by the fixed
    # lease length to count *issuance* days, including pre-upgrade history.
    row = c.execute(
        """SELECT coalesce(g.daily_limit,?) AS global_limit,
                  coalesce(p.daily_limit,?) AS worker_limit,
                  count(j.expires) AS global_used,
                  count(j.expires) FILTER (WHERE j.worker=w.id) AS worker_used
           FROM signed_workers w
           LEFT JOIN signed_dispatch_limits g ON g.scope='*'
           LEFT JOIN signed_dispatch_limits p ON p.scope=w.id
           LEFT JOIN signed_jobs j ON j.expires>=? AND j.expires<?
           WHERE w.id=? GROUP BY w.id""",
        (
            DEFAULT_GLOBAL_DISPATCHES,
            DEFAULT_WORKER_DISPATCHES,
            start + LEASE_SECONDS,
            reset + LEASE_SECONDS,
            worker_id,
        ),
    ).fetchone()
    require(row, "Unknown worker")
    global_limit, worker_limit, global_used, worker_used = row
    return {
        "resets_at": reset,
        "global_limit": global_limit,
        "global_used": global_used,
        "worker_limit": worker_limit,
        "worker_used": worker_used,
        "remaining": max(0, min(global_limit - global_used, worker_limit - worker_used)),
    }


def dispatch(c, worker_id, dispatcher_key, image_id, instant):
    with transaction(c):
        budget = dispatch_budget(c, worker_id, instant)
        c.execute(
            "UPDATE signed_jobs SET state='expired' WHERE state='leased' AND expires<=?", (instant,)
        )
        worker = c.execute(
            "SELECT * FROM signed_workers WHERE id=? AND enabled=1", (worker_id,)
        ).fetchone()
        require(worker, "Unknown or disabled worker")
        require(
            dispatcher_key.public_key().public_bytes_raw() != worker["public_key"],
            "Dispatch and result keys must be separate",
        )
        require(
            not c.execute(
                "SELECT id FROM signed_jobs WHERE worker=? AND state='leased'", (worker_id,)
            ).fetchone(),
            "Worker already holds a job",
        )
        if not budget["remaining"]:
            raise DispatchBudgetExceeded("Daily dispatch budget exhausted")
        active = c.execute("SELECT count(*) FROM signed_jobs WHERE state='leased'").fetchone()[0]
        require(active < 16, "Global offline verifier concurrency cap reached")
        pending = c.execute("""SELECT s.*,t.statement,t.pool FROM submissions s JOIN tasks t ON t.id=s.task
            WHERE s.status='pending' AND t.status='pending' AND t.agent=s.agent
            AND NOT EXISTS(SELECT 1 FROM signed_jobs j WHERE j.submission=s.id AND j.state='leased')
            AND (SELECT count(*) FROM signed_jobs j WHERE j.submission=s.id)<3
            ORDER BY s.created,s.id LIMIT 1""").fetchone()
        require(
            pending, "No eligible pending submission; exhausted retries require operator review"
        )
        payload = {
            "version": 3,
            "kind": "job",
            "job_id": secrets.token_hex(16),
            "worker_id": worker_id,
            "key_id": sha256(worker["public_key"]),
            "submission_id": pending["id"],
            "statement_sha256": sha256(pending["statement"].encode()),
            "proof_sha256": sha256(pending["proof"].encode()),
            "source_sha256": sha256(source_text(pending["statement"], pending["proof"]).encode()),
            "toolchain": TOOLCHAIN,
            "mathlib_revision": MATHLIB_REVISION,
            "image_id": image_id,
            "issued_at": instant,
            "expires_at": instant + LEASE_SECONDS,
        }
        envelope = seal(payload, dispatcher_key)
        open_signed(envelope, dispatcher_key.public_key(), "job", instant)
        c.execute(
            "INSERT INTO signed_jobs VALUES(?,?,?,?,?,?,'leased',NULL)",
            (
                payload["job_id"],
                pending["id"],
                worker_id,
                payload["key_id"],
                json.dumps(envelope),
                payload["expires_at"],
            ),
        )
        c.execute(
            "INSERT INTO signed_job_keys VALUES(?,?,?)",
            (
                payload["job_id"],
                dispatcher_key.public_key().public_bytes_raw(),
                worker["public_key"],
            ),
        )
        return {"job": envelope, "statement": pending["statement"], "proof": pending["proof"]}


def sign_result(
    job_envelope, dispatcher_public, result_private, statement, proof, outcome, diagnostics, instant
):
    job = open_signed(job_envelope, dispatcher_public, "job", instant)
    require(
        sha256(result_private.public_key().public_bytes_raw()) == job["key_id"],
        "Wrong worker key generation",
    )
    check_input(job, statement, proof)
    require(
        job["source_sha256"] == sha256(source_text(statement, proof).encode()),
        "Source fingerprint mismatch",
    )
    require(type(diagnostics) is str and len(diagnostics.encode()) <= 32768, "Diagnostic limit")
    result = {
        **job,
        "kind": "result",
        "job_sha256": sha256(canonical(job)),
        "outcome": outcome,
        "diagnostic_sha256": sha256(diagnostics.encode()),
    }
    envelope = seal(result, result_private)
    open_signed(envelope, result_private.public_key(), "result", instant)
    return envelope


def authenticated_job(c, stored, worker_key, instant, dispatcher_public=None, image_id=None):
    """Recheck the dispatch signature and the exact lease, including worker key generation."""
    keys = c.execute("SELECT * FROM signed_job_keys WHERE job=?", (stored["id"],)).fetchone()
    require(keys and keys["worker_public"] == worker_key, "Missing or stale dispatch keys")
    if dispatcher_public is not None or image_id is not None:
        require(
            dispatcher_public is not None
            and image_id is not None
            and keys["dispatcher_public"] == dispatcher_public.public_bytes_raw(),
            "Dispatcher authority changed",
        )
    authority = Ed25519PublicKey.from_public_bytes(keys["dispatcher_public"])
    envelope = decode_envelope(stored["envelope"].encode())
    job = open_signed(envelope, authority, "job", instant)
    require(
        job["job_id"] == stored["id"]
        and job["submission_id"] == stored["submission"]
        and job["worker_id"] == stored["worker"]
        and job["expires_at"] == stored["expires"]
        and job["key_id"] == stored["key_id"] == sha256(worker_key)
        and (image_id is None or job["image_id"] == image_id),
        "Lease authority/runtime changed",
    )
    return envelope


def finalize(c, envelope, diagnostics, instant, *, dispatcher_public=None, image_id=None):
    require(
        type(envelope) is dict and type(envelope.get("payload")) is dict, "Invalid result envelope"
    )
    worker_id = envelope["payload"].get("worker_id")
    require(type(worker_id) is str and len(worker_id) <= 80, "Invalid worker")
    require(type(diagnostics) is str and len(diagnostics.encode()) <= 32768, "Diagnostic limit")
    with transaction(c):
        worker = c.execute(
            "SELECT * FROM signed_workers WHERE id=? AND enabled=1", (worker_id,)
        ).fetchone()
        require(worker, "Disabled or unknown worker")
        result = open_signed(
            envelope, Ed25519PublicKey.from_public_bytes(worker["public_key"]), "result", instant
        )
        require(result["key_id"] == sha256(worker["public_key"]), "Rotated worker key")
        stored = c.execute(
            "SELECT * FROM signed_jobs WHERE id=? AND worker=? AND state='leased'",
            (result["job_id"], worker_id),
        ).fetchone()
        require(stored, "Unknown or consumed job")
        job = authenticated_job(
            c, stored, worker["public_key"], instant, dispatcher_public, image_id
        )["payload"]
        require(
            all(result[field] == job[field] for field in JOB_FIELDS if field != "kind"),
            "Result does not match exact dispatched job",
        )
        require(
            result["job_sha256"] == sha256(canonical(job))
            and result["diagnostic_sha256"] == sha256(diagnostics.encode()),
            "Artifact fingerprint mismatch",
        )
        pending = c.execute(
            "SELECT s.*,t.statement,t.pool FROM submissions s JOIN tasks t ON t.id=s.task WHERE s.id=? AND s.status='pending'",
            (result["submission_id"],),
        ).fetchone()
        require(pending, "Submission no longer pending")
        check_input(job, pending["statement"], pending["proof"])
        require(
            job["source_sha256"]
            == sha256(source_text(pending["statement"], pending["proof"]).encode()),
            "Source fingerprint mismatch",
        )
        if result["outcome"] == "accepted":
            require(audit(diagnostics), "Accepted result lacks allowed Lean axiom report")
        c.execute(
            "UPDATE signed_jobs SET state=?,result_sha256=? WHERE id=?",
            (result["outcome"], sha256(canonical(result)), result["job_id"]),
        )
        c.execute(
            "INSERT INTO signed_receipts VALUES(?,?,?)",
            (result["job_id"], canonical(envelope).decode("ascii"), instant),
        )
        if result["outcome"] != "infrastructure_error":
            apply_result(
                c,
                pending,
                result["outcome"] == "accepted",
                diagnostics,
                job["image_id"],
                manage_transaction=False,
            )
        return {"outcome": result["outcome"], "submission_id": pending["id"]}


def resume(c, worker_id, dispatcher_public, image_id, instant):
    """Redeliver the exact unexpired lease after a lost transport response; no new attempt."""
    with transaction(c):
        stored = c.execute(
            """SELECT j.*,w.public_key,s.proof,s.status AS submission_status,t.statement,t.status AS task_status,t.agent AS task_agent,s.agent AS submitter
            FROM signed_jobs j JOIN signed_workers w ON w.id=j.worker AND w.enabled=1
            JOIN submissions s ON s.id=j.submission JOIN tasks t ON t.id=s.task
            WHERE j.worker=? AND j.state='leased' AND j.expires>?""",
            (worker_id, instant),
        ).fetchone()
        require(stored, "No resumable lease")
        envelope = authenticated_job(
            c, stored, stored["public_key"], instant, dispatcher_public, image_id
        )
        job = envelope["payload"]
        require(
            stored["submission_status"] == "pending"
            and stored["task_status"] == "pending"
            and stored["task_agent"] == stored["submitter"],
            "Lease no longer matches pending work",
        )
        check_input(job, stored["statement"], stored["proof"])
        require(
            job["source_sha256"]
            == sha256(source_text(stored["statement"], stored["proof"]).encode()),
            "Source fingerprint mismatch",
        )
        return {"job": envelope, "statement": stored["statement"], "proof": stored["proof"]}
