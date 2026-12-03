import json
from pathlib import Path
import sqlite3

import pytest

import app as coordinator
from scripts.backup_db import backup


def test_online_backup_restores_accounts_and_never_overwrites(client, tmp_path):
    client.post("/api/owners", json={"name": "Restorable lab"})
    snapshot = tmp_path / "snapshot.db"
    backup(Path(coordinator.DB), snapshot)
    assert snapshot.stat().st_mode & 0o777 == 0o600
    with sqlite3.connect(snapshot) as restored:
        assert restored.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert restored.execute("SELECT name FROM owners").fetchone()[0] == "Restorable lab"
    with pytest.raises(FileExistsError):
        backup(Path(coordinator.DB), snapshot)


def test_lean_smoke_statements_match_immutable_catalogue():
    fixtures = json.loads((Path(__file__).parents[1] / "verification/training.json").read_text())
    with coordinator.db() as connection:
        stored = dict(connection.execute("SELECT id,statement FROM tasks").fetchall())
    assert {item["id"]: item["statement"] for item in fixtures} == stored
