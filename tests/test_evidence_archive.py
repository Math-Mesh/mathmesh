"""Artifact persistence tests use synthetic diagnostics, never claim a real Lean proof."""

import hashlib
import json
import sqlite3
import pytest

import app as coordinator
from verifier.review import apply_result, build
from scripts.backup_db import backup
from tests.synthetic_evidence import DIAGNOSTICS
from tests.test_budgets_retention import linked


def submitted(client):
    _, agent, owner = linked(client)
    task = client.post("/api/tasks/claim", headers=agent, json={}).json()["id"]
    sid = client.post(
        "/api/submissions",
        headers=agent,
        json={"task_id": task, "proof": "by\n  intro a b\n  omega"},
    ).json()["submission_id"]
    with coordinator.db(read_only=True) as c:
        row = dict(
            c.execute(
                "SELECT s.*,t.statement,t.pool FROM submissions s JOIN tasks t ON t.id=s.task WHERE s.id=?",
                (sid,),
            ).fetchone()
        )
    return sid, row, owner


def test_archive_is_complete_hashed_scoped_and_append_only(client):
    sid, row, owner = submitted(client)
    _, _, outsider = linked(client)
    with coordinator.db() as c:
        apply_result(c, row, True, DIAGNOSTICS, "sha256:" + "a" * 64, manage_transaction=False)
    response = client.get("/api/owners/evidence/" + sid, headers=owner)
    assert response.status_code == 200
    saved = response.json()
    value = saved["artifact"]
    assert value["source"] == build(row["statement"], row["proof"])
    assert value["proof"] == row["proof"] and value["diagnostics"] == DIAGNOSTICS
    assert value["axioms"] == [] and value["direct_dependencies"]["proof_constants"] == ["Eq.refl"]
    assert not value["public_release_authorized"] and not value["independent_review"]
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    assert saved["sha256"] == hashlib.sha256(encoded.encode()).hexdigest()
    for field in ["source", "proof", "statement", "diagnostic"]:
        content = value["diagnostics" if field == "diagnostic" else field]
        assert value[field + "_sha256"] == hashlib.sha256(content.encode()).hexdigest()
    assert client.get("/api/owners/evidence/" + sid, headers=outsider).status_code == 404
    assert client.get("/api/owners/evidence/" + sid).status_code == 401
    with coordinator.db() as c:
        for statement in [
            "DELETE FROM compiler_archives",
            "UPDATE compiler_archives SET sha256='wrong'",
        ]:
            with pytest.raises(sqlite3.IntegrityError):
                c.execute(statement)


@pytest.mark.parametrize(
    "diagnostics",
    ["'mesh_target' does not depend on any axioms", DIAGNOSTICS.replace("Eq.refl", "x" * 33000)],
)
def test_incomplete_or_oversized_evidence_cannot_commit_credit(client, diagnostics):
    sid, row, _ = submitted(client)
    with coordinator.db() as c:
        with pytest.raises(ValueError):
            apply_result(c, row, True, diagnostics, "sha256:" + "a" * 64, manage_transaction=False)
        assert (
            c.execute("SELECT status FROM submissions WHERE id=?", (sid,)).fetchone()[0]
            == "pending"
        )
        assert c.execute("SELECT count(*) FROM ledger").fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM verification_events").fetchone()[0] == 0


def test_artifact_survives_backup_restore_and_reinitialization(client, tmp_path):
    sid, row, owner = submitted(client)
    with coordinator.db() as c:
        apply_result(c, row, True, DIAGNOSTICS, "sha256:" + "a" * 64, manage_transaction=False)
    before = client.get("/api/owners/evidence/" + sid, headers=owner).json()
    snapshot = tmp_path / "restore.db"
    backup(__import__("pathlib").Path(coordinator.DB), snapshot)
    coordinator.DB = str(snapshot)
    coordinator.init()
    assert client.get("/api/owners/evidence/" + sid, headers=owner).json() == before
