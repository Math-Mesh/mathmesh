from datetime import datetime, timedelta, timezone
import json
import sys
from types import SimpleNamespace

import pytest

from scripts import scan_image as scan

IMAGE = "sha256:" + "1" * 64


def finding(severity="High"):
    return {
        "vulnerability": {
            "id": "synthetic-advisory",
            "namespace": "example",
            "severity": severity,
            "fix": {"state": "fixed", "versions": ["2"]},
        },
        "artifact": {"name": "private-example", "version": "1", "type": "deb"},
    }


def document(matches):
    return {
        "matches": matches,
        "source": {"type": "image", "target": {"imageID": IMAGE, "layers": [{}]}},
        "distro": {"name": "debian"},
        "descriptor": {"version": "0.122.1"},
    }


@pytest.mark.parametrize(
    "doc",
    [
        {},
        {"matches": []},
        {"distro": {"name": "linux"}, "matches": None},
        dict(document([]), ignoredMatches=[finding()]),
    ],
)
def test_missing_evidence_or_suppressions_fail(doc):
    with pytest.raises(ValueError):
        scan.summarize(doc)


def test_counts_do_not_expose_private_details():
    counts, rows = scan.summarize(document([finding(), finding("unrated")]))
    assert counts["matches"] == 2 and counts["distinct_ids"] == 1
    assert counts["severity"]["Unknown"] == 1 and counts["severity"]["High"] == 1
    assert counts["fixed_version_available"] == 2 and len(rows) == 2
    assert "private-example" not in json.dumps(counts)


@pytest.mark.parametrize("image", ["latest", "sha256:abc", "repo/example:latest", "", IMAGE + "\n"])
def test_refuse_mutable_or_invalid_image(image, tmp_path):
    with pytest.raises(ValueError):
        scan.run(tmp_path, image, tmp_path)


@pytest.mark.parametrize("affected", [None, *scan.SCOPES])
def test_scan_requires_both_views_and_keeps_findings_private(
    monkeypatch, tmp_path, affected, capsys
):
    seen = []

    def fake(cmd, **kw):
        if cmd[1] == "db":
            return SimpleNamespace(
                stdout=json.dumps({"built": datetime.now(timezone.utc).isoformat()}).encode()
            )
        assert cmd[1] == "docker:" + IMAGE and cmd[2] == "--scope"
        assert kw["env"]["GRYPE_DB_AUTO_UPDATE"] == "false"
        assert "GRYPE_IGNORE" not in kw["env"]
        seen.append(cmd[3])
        return SimpleNamespace(
            stdout=json.dumps(document([finding()] if cmd[3] == affected else [])).encode()
        )

    monkeypatch.setattr(scan.subprocess, "run", fake)
    monkeypatch.setenv("GRYPE_IGNORE", "unexpected")
    report = tmp_path / "private.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "scan",
            IMAGE,
            "--scanner",
            sys.executable,
            "--private-report",
            str(report),
            "--require-clean",
        ],
    )
    if affected:
        with pytest.raises(SystemExit, match="blocked"):
            scan.main()
    else:
        scan.main()
    assert seen == list(scan.SCOPES)
    assert "private-example" not in capsys.readouterr().out
    assert report.stat().st_mode & 0o077 == 0
    assert ("private-example" in report.read_text()) == bool(affected)
    with pytest.raises(FileExistsError):
        scan.main()


@pytest.mark.parametrize("offset", [-130, 24])
def test_invalid_db_age(offset):
    with pytest.raises(ValueError):
        scan.check_age((datetime.now(timezone.utc) + timedelta(hours=offset)).isoformat())


def test_refuse_substituted_image():
    doc = document([])
    with pytest.raises(ValueError):
        scan.validate_source(doc, "sha256:" + "2" * 64)
    doc["source"]["target"]["layers"] = []
    with pytest.raises(ValueError):
        scan.validate_source(doc, IMAGE)


def test_scan_failure_never_creates_release_evidence(monkeypatch, tmp_path):
    report = tmp_path / "not-created"
    monkeypatch.setattr(
        sys, "argv", ["scan", IMAGE, "--scanner", sys.executable, "--private-report", str(report)]
    )

    def fail(*args):
        raise RuntimeError("Scanner unavailable")

    monkeypatch.setattr(scan, "run", fail)
    with pytest.raises(RuntimeError):
        scan.main()
    assert not report.exists()


def test_private_output_refuses_existing_symlink(monkeypatch, tmp_path):
    target = tmp_path / "existing"
    target.write_text("preserve")
    link = tmp_path / "report"
    link.symlink_to(target)
    monkeypatch.setattr(
        sys, "argv", ["scan", IMAGE, "--scanner", sys.executable, "--private-report", str(link)]
    )
    monkeypatch.setattr(scan, "run", lambda *args: ({}, {}))
    with pytest.raises(FileExistsError):
        scan.main()
    assert target.read_text() == "preserve"
