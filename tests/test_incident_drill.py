"""Containment and restore signals exercised with synthetic records only."""

import json
import os
from pathlib import Path
import subprocess
import sys

import app
from recovery_reconcile import reconcile
from scripts.backup_db import backup
from tests.test_pilot_controls import message, participant
from tests.test_moderation import ADMIN

SCRIPT = Path(app.__file__).parent / "scripts" / "qualify_incident.py"


def test_exercise_ignores_external_settings_and_keeps_databases_private(tmp_path):
    decoy = tmp_path / "existing.db"
    decoy.write_bytes(b"untouched")
    env = os.environ | {
        "MATHMESH_DB": str(decoy),
        "MATHMESH_OPERATORS": "invalid-private-example",
        "MATHMESH_ADMIN_TOKEN": "invalid",
        "MATHMESH_URL": "https://unused.example",
    }
    response = subprocess.run(
        [sys.executable, "-I", str(SCRIPT)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=80,
    )
    assert response.returncode == 0
    assert json.loads(response.stdout) == {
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
    for value in (str(decoy), "invalid-private-example", "mmop_", "unused.example"):
        assert value not in response.stdout + response.stderr
    assert decoy.read_bytes() == b"untouched"


def test_rehearsal_rejects_external_target(tmp_path):
    path = tmp_path / "unwanted.db"
    response = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--db", str(path)],
        capture_output=True,
        timeout=10,
    )
    assert response.returncode != 0 and not response.stdout and not path.exists()


def test_restore_flags_lost_appeal_hold_without_leaking_messages(client, tmp_path, monkeypatch):
    monkeypatch.setattr(app, "ADMIN_TOKEN", ADMIN["Authorization"][7:])
    _, sender, _ = participant(client)
    mid = message(client, sender, "example", "Private synthetic example").json()["id"]
    target = {"kind": "message", "target": str(mid), "reason": "Private dispute"}
    rid = client.post("/api/research/flags", json=target, headers=sender).json()["id"]
    decision = {"status": "resolved", "expected_revision": 0, "reason": "Reviewed"}
    path = f"/api/admin/reports/{rid}/decision"
    assert client.post(path, headers=ADMIN, json=decision).is_success
    prior = tmp_path / "prior.db"
    backup(Path(app.DB), prior)
    appeal = f"/api/research/cases/{rid}/appeal"
    assert client.post(appeal, headers=sender, json={"reason": "Check again"}).is_success
    later = tmp_path / "later.db"
    backup(Path(app.DB), later)
    before = prior.read_bytes(), later.read_bytes()
    result = reconcile(later, prior)
    assert result["review_signals"]["lost_message_holds"] == 1
    assert reconcile(prior, later)["review_signals"]["lost_message_holds"] == 0
    assert "Private synthetic example" not in json.dumps(result)
    assert "Private dispute" not in json.dumps(result)
    assert not result["resumption_authorized"]
    assert before == (prior.read_bytes(), later.read_bytes())
