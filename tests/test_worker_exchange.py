"""Exercise the exchange without remote execution or production credentials."""

import secrets
import sqlite3

import pytest

from verifier.exchange import (
    check_input,
    init_receipts,
    issue_job,
    issue_result,
    open_envelope,
    record_dispatch,
    record_result,
    seal,
)

NOW = 1000
IMAGE = "sha256:" + "a" * 64


def setup_job():
    key = secrets.token_bytes(32)
    job = issue_job("worker-a", "submission-a", "True", "by trivial", IMAGE, key, now=NOW)
    return key, job


def test_dispatch_result_replay_and_restart(tmp_path):
    key, job = setup_job()
    database = tmp_path / "receipts.sqlite"
    with sqlite3.connect(database) as connection:
        init_receipts(connection)
        record_dispatch(connection, job, key, "worker-a", NOW)
        with pytest.raises(ValueError, match="already dispatched"):
            record_dispatch(connection, job, key, "worker-a", NOW)
    result = issue_result(job, "accepted", "trusted test output", key, "worker-a", NOW)
    with sqlite3.connect(database) as connection:
        accepted = record_result(connection, job, result, key, "worker-a", NOW)
        assert accepted["outcome"] == "accepted"
        with pytest.raises(ValueError, match="consumed"):
            record_result(connection, job, result, key, "worker-a", NOW)


@pytest.mark.parametrize("field", ["proof_sha256", "statement_sha256", "submission_id", "image_id"])
def test_tampered_job(field):
    key, job = setup_job()
    job["payload"][field] = "b" * 64
    with pytest.raises(ValueError):
        open_envelope(job, key, "job", "worker-a", NOW)


def test_wrong_worker_key_and_expiry():
    key, job = setup_job()
    with pytest.raises(ValueError, match="Wrong worker"):
        open_envelope(job, key, "job", "worker-b", NOW)
    with pytest.raises(ValueError, match="Invalid signature"):
        open_envelope(job, secrets.token_bytes(32), "job", "worker-a", NOW)
    with pytest.raises(ValueError, match="expired"):
        open_envelope(job, key, "job", "worker-a", NOW + 600)


def test_bind_exact_input_and_result():
    key, job = setup_job()
    verified = open_envelope(job, key, "job", "worker-a", NOW)
    check_input(verified, "True", "by trivial")
    with pytest.raises(ValueError, match="Statement mismatch"):
        check_input(verified, "False", "by trivial")
    with pytest.raises(ValueError, match="Proof mismatch"):
        check_input(verified, "True", "by sorry")
    result = issue_result(job, "rejected", "test output", key, "worker-a", NOW)
    result["payload"]["submission_id"] = "different-submission"
    result = seal(result["payload"], key)
    connection = sqlite3.connect(":memory:")
    init_receipts(connection)
    record_dispatch(connection, job, key, "worker-a", NOW)
    with pytest.raises(ValueError, match="exact job"):
        record_result(connection, job, result, key, "worker-a", NOW)


def test_undispatched_and_infrastructure_result():
    key, job = setup_job()
    result = issue_result(job, "infrastructure_error", "timeout", key, "worker-a", NOW)
    connection = sqlite3.connect(":memory:")
    init_receipts(connection)
    with pytest.raises(ValueError, match="Unknown"):
        record_result(connection, job, result, key, "worker-a", NOW)
    record_dispatch(connection, job, key, "worker-a", NOW)
    assert record_result(connection, job, result, key, "worker-a", NOW)["outcome"] == (
        "infrastructure_error"
    )
