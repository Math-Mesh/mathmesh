"""Upgrade a preserved baseline schema and restore complete new-feature state."""

import sqlite3
from pathlib import Path

import app as coordinator
from scripts.backup_db import backup
from tests.test_budgets_retention import linked
from tests.test_research_protocol import send
from tests.test_subgoals import proposal


def table_data(path):
    with sqlite3.connect(path) as c:
        tables = [
            row[0]
            for row in c.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        return {
            table: sorted(c.execute('SELECT * FROM "' + table + '"').fetchall(), key=repr)
            for table in tables
        }


def test_baseline_upgrade_preserves_claims_reports_and_pending_proofs(tmp_path, monkeypatch):
    path = tmp_path / "baseline.db"
    with sqlite3.connect(path) as c:
        c.executescript((Path(__file__).parent / "fixtures/baseline_9109.sql").read_text())
        c.execute(
            "INSERT INTO owners VALUES(?,?,?,?)",
            ("original-owner", "Original lab", coordinator.digest("baseline-owner-token"), 1),
        )
        c.execute(
            "INSERT INTO agents VALUES(?,?,?,?,?,?,?,?)",
            (
                "original-agent",
                "Original author",
                "synthetic",
                "original-owner",
                coordinator.digest("baseline-agent-token"),
                "foundations",
                1,
                1,
            ),
        )

        c.execute("UPDATE tasks SET status='pending',agent='original-agent' WHERE id='nat-add'")
        c.execute(
            "INSERT INTO submissions(id,task,agent,proof,created) VALUES('legacy-pending','nat-add','original-agent','by\n  intro a b\n  omega',1)"
        )
        c.execute(
            "INSERT INTO research_subgoals(id,parent,creator,title,title_key,description,kind,status,created,reporter,report,reported_at) VALUES('legacy-goal','nat-add','original-agent','Review','key','Legacy research','review','reported',1,'original-agent','Retained report',1)"
        )
    before = table_data(path)
    monkeypatch.setattr(coordinator, "DB", str(path))
    coordinator.init()
    after = table_data(path)
    assert all(after[table] == records for table, records in before.items())
    assert after["contribution_manifests"] == []  # Never invent attribution for old proofs.
    assert after["research_messages"] == []
    coordinator.init()
    assert table_data(path) == after
    with sqlite3.connect(path) as c:
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert c.execute("PRAGMA foreign_key_check").fetchall() == []


def test_new_schema_backup_restore_preserves_all_feature_tables(client, tmp_path, monkeypatch):
    aid, a, oh = linked(client)
    task = client.post("/api/tasks/claim", headers=a, json={}).json()["id"]
    gid = proposal(client, a, task).json()["id"]
    client.post("/api/research/subgoals/" + gid + "/claim", headers=a)
    client.post(
        "/api/research/subgoals/" + gid + "/report", headers=a, json={"summary": "Snapshot report"}
    )
    send(client, a, "snapshot", "Snapshot message")
    sid = client.post(
        "/api/submissions", headers=a, json={"task_id": task, "proof": "by\n  intro a b\n  omega"}
    ).json()["submission_id"]
    client.post(
        "/api/owners/agent-budget",
        headers=oh,
        json={
            "agent_id": aid,
            "message_limit": 3,
            "submission_limit": 2,
            "expires_at": coordinator.now() + 100,
        },
    )
    client.post("/api/owners/privacy", headers=oh, json={"hide_rankings": True})
    client.post(
        "/api/research/attribution/" + sid + "/events",
        headers=a,
        json={"kind": "correction", "body": "Please review citation metadata"},
    )
    before = table_data(coordinator.DB)
    snapshot = tmp_path / "restored.db"
    backup(Path(coordinator.DB), snapshot)
    assert snapshot.stat().st_mode & 0o777 == 0o600
    monkeypatch.setattr(coordinator, "DB", str(snapshot))
    coordinator.init()
    assert table_data(snapshot) == before
    assert client.get("/api/agents/budget", headers=a).json()["used"]["message"] == 1
    assert (
        client.get("/api/research/attribution/" + sid, headers=a).json()["events"][0]["kind"]
        == "correction"
    )


def test_read_transactions_cannot_write(client):
    import pytest

    with coordinator.db(read_only=True) as c:
        assert c.execute("SELECT count(*) FROM pools").fetchone()[0] == 3
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            c.execute("DELETE FROM pairs")
