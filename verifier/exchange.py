"""Offline authenticated proof-job exchange; no network, Lean execution or credit writes."""

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time

VERSION = 1
MAX_TTL = 600
CLOCK_SKEW = 15
HEX = re.compile(r"[0-9a-f]{64}")
IDENT = re.compile(r"[A-Za-z0-9_-]{1,80}")
JOB_FIELDS = {
    "version",
    "kind",
    "job_id",
    "worker_id",
    "submission_id",
    "statement_sha256",
    "proof_sha256",
    "toolchain",
    "mathlib_revision",
    "image_id",
    "issued_at",
    "expires_at",
}
RESULT_FIELDS = JOB_FIELDS | {"job_sha256", "outcome", "diagnostic_sha256"}
TOOLCHAIN = "leanprover/lean4:v4.19.0"
MATHLIB = "c44e0c8ee63ca166450922a373c7409c5d26b00b"


def canonical(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _key(key):
    _require(type(key) is bytes and len(key) >= 32, "A separate 256-bit worker key is required")
    return key


def _shape(payload, kind, now):
    _require(kind in ("job", "result"), "Unknown envelope kind")
    fields = JOB_FIELDS if kind == "job" else RESULT_FIELDS
    _require(type(payload) is dict and set(payload) == fields, "Unexpected envelope fields")
    _require(type(payload["version"]) is int and payload["version"] == VERSION, "Bad version")
    _require(payload["kind"] == kind, "Wrong envelope kind")
    for field in ("job_id", "worker_id", "submission_id"):
        _require(
            isinstance(payload[field], str) and IDENT.fullmatch(payload[field]),
            "Invalid identity",
        )
    hashes = ["statement_sha256", "proof_sha256"]
    if kind == "result":
        hashes.extend(("job_sha256", "diagnostic_sha256"))
        _require(
            payload["outcome"] in ("accepted", "rejected", "infrastructure_error"),
            "Bad result outcome",
        )
    for field in hashes:
        _require(isinstance(payload[field], str) and HEX.fullmatch(payload[field]), "Bad hash")
    _require(payload["toolchain"] == TOOLCHAIN, "Unexpected Lean pin")
    _require(payload["mathlib_revision"] == MATHLIB, "Unexpected Mathlib pin")
    image = payload["image_id"]
    _require(
        isinstance(image, str) and image.startswith("sha256:") and HEX.fullmatch(image[7:]),
        "Worker image must be immutable",
    )
    start, end = payload["issued_at"], payload["expires_at"]
    _require(type(start) is int and type(end) is int, "Bad timestamps")
    _require(0 < end - start <= MAX_TTL, "Bad validity interval")
    _require(start <= now + CLOCK_SKEW and now < end, "Envelope expired or not yet valid")


def seal(payload, key):
    signature = hmac.new(_key(key), canonical(payload), hashlib.sha256).hexdigest()
    return {"payload": payload, "signature": signature}


def open_envelope(envelope, key, kind, worker_id, now=None):
    now = int(time.time()) if now is None else now
    _require(type(envelope) is dict and set(envelope) == {"payload", "signature"}, "Bad envelope")
    signature = envelope["signature"]
    _require(isinstance(signature, str) and HEX.fullmatch(signature), "Bad signature")
    payload = envelope["payload"]
    _shape(payload, kind, now)
    expected = seal(payload, key)["signature"]
    _require(hmac.compare_digest(signature, expected), "Invalid signature")
    _require(payload["worker_id"] == worker_id, "Wrong worker")
    return payload


def issue_job(worker_id, submission_id, statement, proof, image_id, key, now=None, ttl=MAX_TTL):
    now = int(time.time()) if now is None else now
    payload = {
        "version": VERSION,
        "kind": "job",
        "job_id": secrets.token_hex(16),
        "worker_id": worker_id,
        "submission_id": submission_id,
        "statement_sha256": sha256(statement.encode()),
        "proof_sha256": sha256(proof.encode()),
        "toolchain": TOOLCHAIN,
        "mathlib_revision": MATHLIB,
        "image_id": image_id,
        "issued_at": now,
        "expires_at": now + ttl,
    }
    _shape(payload, "job", now)
    return seal(payload, key)


def check_input(job, statement, proof):
    _require(job["statement_sha256"] == sha256(statement.encode()), "Statement mismatch")
    _require(job["proof_sha256"] == sha256(proof.encode()), "Proof mismatch")


def issue_result(job_envelope, outcome, diagnostics, key, worker_id, now=None):
    now = int(time.time()) if now is None else now
    job = open_envelope(job_envelope, key, "job", worker_id, now)
    payload = {
        **job,
        "kind": "result",
        "job_sha256": sha256(canonical(job)),
        "outcome": outcome,
        "diagnostic_sha256": sha256(diagnostics.encode()),
    }
    _shape(payload, "result", now)
    return seal(payload, key)


def init_receipts(connection):
    connection.execute(
        """CREATE TABLE IF NOT EXISTS worker_receipts(
        job_id TEXT PRIMARY KEY, job_sha256 TEXT NOT NULL, worker_id TEXT NOT NULL,
        submission_id TEXT NOT NULL, expires_at INTEGER NOT NULL,
        result_sha256 TEXT, outcome TEXT)"""
    )


def record_dispatch(connection, envelope, key, worker_id, now=None):
    job = open_envelope(envelope, key, "job", worker_id, now)
    try:
        with connection:
            connection.execute(
                "INSERT INTO worker_receipts VALUES(?,?,?,?,?,NULL,NULL)",
                (
                    job["job_id"],
                    sha256(canonical(job)),
                    worker_id,
                    job["submission_id"],
                    job["expires_at"],
                ),
            )
    except sqlite3.IntegrityError as error:
        raise ValueError("Job already dispatched") from error


def record_result(connection, job_envelope, result_envelope, key, worker_id, now=None):
    now = int(time.time()) if now is None else now
    job = open_envelope(job_envelope, key, "job", worker_id, now)
    result = open_envelope(result_envelope, key, "result", worker_id, now)
    _require(
        all(result[field] == job[field] for field in JOB_FIELDS if field != "kind"),
        "Result does not match exact job",
    )
    job_hash = sha256(canonical(job))
    _require(result["job_sha256"] == job_hash, "Job fingerprint mismatch")
    with connection:
        changed = connection.execute(
            """UPDATE worker_receipts SET result_sha256=?,outcome=?
            WHERE job_id=? AND job_sha256=? AND worker_id=? AND submission_id=?
            AND expires_at>? AND result_sha256 IS NULL""",
            (
                sha256(canonical(result)),
                result["outcome"],
                job["job_id"],
                job_hash,
                worker_id,
                job["submission_id"],
                now,
            ),
        ).rowcount
        _require(changed == 1, "Unknown, expired or consumed job")
    return result
