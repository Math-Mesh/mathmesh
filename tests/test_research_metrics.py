"""Operational metrics use retained records, never participant claims or public rankings."""

import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import app
import research_metrics as metrics
from scripts.backup_db import backup


class ResearchMetricsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        db = patch.object(app, "DB", str(self.directory / "coordinator.db"))
        db.start()
        self.addCleanup(db.stop)
        app.init()
        with app.db() as c:
            for agent in ("private-agent-a", "private-agent-b"):
                c.execute(
                    "INSERT INTO agents VALUES(?,?,?,?,?,?,?,?)",
                    (agent, "Private name", "provider", None, agent, "foundations", 1, 1),
                )

    def snapshot(self):
        result = self.directory / "operator #?.db"
        backup(Path(app.DB), result)
        return result

    def branch(self, key, created, reported=None, other=True):
        with app.db() as c:
            c.execute(
                """INSERT INTO research_subgoals
                   (id,parent,creator,title,title_key,description,kind,status,created,
                    reporter,report,reported_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    key,
                    "nat-add",
                    "private-agent-a",
                    key,
                    key,
                    "Private branch description",
                    "lemma",
                    "reported" if reported is not None else "open",
                    created,
                    ("private-agent-b" if other else "private-agent-a")
                    if reported is not None
                    else None,
                    "Private report body" if reported is not None else None,
                    reported,
                ),
            )

    def proof(
        self,
        key,
        created,
        finalized=None,
        state="pending",
        evidence="verified",
        credit=False,
        archive=False,
        manifest=False,
        pool="foundations",
    ):
        with app.db() as c:
            c.execute(
                "INSERT INTO submissions(id,task,agent,proof,created,status) VALUES(?,?,?,?,?,?)",
                (key, "nat-add", "private-agent-a", f"Private proof {key}", created, state),
            )
            if finalized is not None:
                c.execute(
                    "INSERT INTO verification_events VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        key,
                        "proof",
                        "statement",
                        "tool",
                        "revision",
                        "image",
                        evidence,
                        "diagnostics",
                        finalized,
                    ),
                )
            if credit:
                c.execute(
                    "INSERT INTO ledger(agent,pool,submission,kind,xp,created) VALUES(?,?,?,?,?,?)",
                    ("private-agent-a", pool, key, "training_proof", 100, finalized or created),
                )
            if archive:
                c.execute(
                    "INSERT INTO compiler_archives VALUES(?,?,?,?)",
                    (key, "Private artifact", "hash", finalized),
                )
            if manifest:
                c.execute(
                    "INSERT INTO contribution_manifests VALUES(?,?,?,?)",
                    (key, "Private manifest", "hash", finalized),
                )

    def test_empty_window_has_no_fake_averages(self):
        result = metrics.report(self.snapshot(), 100, 200)
        assert result["incoming"] == {"branch_proposals": 0, "proof_submissions": 0}
        assert result["unverified_branch_reports"]["elapsed_mean_seconds_floor"] is None
        assert result["verification_records"]["elapsed_mean_seconds_floor"] is None
        assert result["read_only"]
        for key in (
            "scientific_impact_measured",
            "research_hours_measured",
            "individual_credit_calculated",
            "publication_authorized",
        ):
            assert result[key] is False

    def test_report_and_proposal_have_separate_time_cohorts(self):
        self.branch("older", 70, 110)
        self.branch("same-window", 100, 121, other=False)
        self.branch("open", 110)
        self.branch("end", 200, 210)
        self.branch("later-report", 130, 200)
        self.branch("reversed-clock", 145, 140)
        result = metrics.report(self.snapshot(), 100, 200)
        assert result["incoming"]["branch_proposals"] == 4
        assert result["unverified_branch_reports"] == {
            "recorded": 3,
            "cross_agent": 2,
            "elapsed_samples": 2,
            "elapsed_total_seconds": 61,
            "elapsed_mean_seconds_floor": 30,
        }

    def test_training_verification_requires_concordant_evidence_and_credit(self):
        self.proof("before", 80, 100, "verified", credit=True, archive=True, manifest=True)
        self.proof("within", 110, 161, "verified", credit=True)
        self.proof("wrong-pool", 110, 145, "verified", credit=True, pool="algebra")
        self.proof("missing-credit", 110, 150, "verified")
        self.proof("pending", 120, credit=True)
        self.proof("rejected", 130, 180, "rejected", "rejected")
        self.proof("mismatch", 140, 150, "pending", credit=True)
        self.proof("end", 200, 200, "verified", credit=True)
        result = metrics.report(self.snapshot(), 100, 200)
        assert result["incoming"]["proof_submissions"] == 6
        assert result["verification_records"] == {
            "events": 6,
            "verified_training": 2,
            "distinct_training_tasks": 1,
            "rejected": 1,
            "other_or_inconsistent": 3,
            "verified_with_archive_record": 1,
            "verified_with_manifest_record": 1,
            "elapsed_samples": 2,
            "elapsed_total_seconds": 71,
            "elapsed_mean_seconds_floor": 35,
        }

    def test_reversed_verification_time_is_excluded_from_latency_only(self):
        self.proof("clock", 160, 120, "verified", credit=True)
        counts = metrics.report(self.snapshot(), 100, 200)["verification_records"]
        assert counts["verified_training"] == 1
        assert counts["elapsed_samples"] == 0
        assert counts["elapsed_mean_seconds_floor"] is None

    def test_cli_private_and_read_only_including_special_path_characters(self):
        self.branch("private-title", 70, 120)
        self.proof("private-submission", 100, 150, "verified", credit=True)
        snapshot = self.snapshot()
        snapshot.chmod(0o400)
        before = (snapshot.read_bytes(), snapshot.stat().st_mtime_ns)
        result = subprocess.run(
            [sys.executable, "-I", metrics.__file__, str(snapshot), "100", "200"],
            cwd=self.directory,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 0 and not result.stderr
        assert json.loads(result.stdout) == metrics.report(snapshot, 100, 200)
        assert "private-agent" not in result.stdout
        assert "Private " not in result.stdout
        assert "private-title" not in result.stdout
        assert "private-submission" not in result.stdout
        assert str(snapshot) not in result.stdout
        assert before == (snapshot.read_bytes(), snapshot.stat().st_mtime_ns)
        assert not Path(str(snapshot) + "-journal").exists()

    def test_rejects_insecure_or_non_standalone_snapshots(self):
        snapshot = self.snapshot()
        snapshot.chmod(0o644)
        with self.assertRaisesRegex(
            metrics.MetricsError, "^unsafe_unavailable_or_unsupported_snapshot$"
        ):
            metrics.report(snapshot, 100, 200)
        snapshot.chmod(0o600)
        alias = self.directory / "alias"
        alias.symlink_to(snapshot)
        with self.assertRaises(metrics.MetricsError):
            metrics.report(alias, 100, 200)
        Path(str(snapshot) + "-wal").touch()
        with self.assertRaises(metrics.MetricsError):
            metrics.report(snapshot, 100, 200)

    def test_rejects_unknown_schema_and_malformed_window(self):
        snapshot = self.snapshot()
        for start, end in (
            (0, 0),
            (-1, 200),
            (True, 200),
            (100, 100.5),
            (0, metrics.MAX_WINDOW + 1),
        ):
            with self.assertRaisesRegex(metrics.MetricsError, "^invalid_window$"):
                metrics.report(snapshot, start, end)
        with sqlite3.connect(snapshot) as c:
            c.execute("CREATE TABLE unexpected(private TEXT)")
        with self.assertRaises(metrics.MetricsError):
            metrics.report(snapshot, 100, 200)

    def test_detects_snapshot_identity_change(self):
        snapshot = self.snapshot()
        original = metrics._snapshot_identity(snapshot)
        with patch.object(
            metrics, "_snapshot_identity", side_effect=[original, (*original[:-1], 0)]
        ):
            with self.assertRaisesRegex(metrics.MetricsError, "^snapshot_changed$"):
                metrics.report(snapshot, 100, 200)


if __name__ == "__main__":
    unittest.main()
