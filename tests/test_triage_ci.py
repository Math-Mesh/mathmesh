"""Count-only CI evidence, built from synthetic offline records."""

from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
import sys
import tarfile

import pytest

from scripts import triage_ci as ci


KEY = "CVE-2000-1234"
ROW = {
    "id": KEY,
    "package": "private-bin",
    "version": "3",
    "type": "deb",
    "namespace": "ubuntu:distro:ubuntu:24.04",
}
IMAGE = "sha256:" + "b" * 64
NOW = datetime.now(timezone.utc)


def record(fixed=False):
    events = [{"introduced": "0"}]
    if fixed:
        events.append({"fixed": "2"})
    return {
        "id": "UBUNTU-" + KEY,
        "severity": [{"type": "Ubuntu", "score": "high"}],
        "affected": [
            {
                "package": {"name": "private-source", "ecosystem": "Ubuntu:24.04:LTS"},
                "ranges": [{"type": "ECOSYSTEM", "events": events}],
                "ecosystem_specific": {
                    "binaries": [{"binary_name": "private-bin", "binary_version": "3"}]
                },
            }
        ],
    }


def archive(folder, *docs):
    path = folder / "osv.tar.xz"
    with tarfile.open(path, "w:xz") as tar:
        for doc in docs:
            data = json.dumps(doc).encode()
            entry = tarfile.TarInfo("osv/cve/2000/UBUNTU-" + KEY + ".json")
            entry.size = len(data)
            tar.addfile(entry, BytesIO(data))
    return path


def example(folder, monkeypatch):
    archive(folder, record(True))
    catalog = {"count": 1, "dateReleased": NOW.isoformat(), "vulnerabilities": [{"cveID": KEY}]}
    (folder / "kev.json").write_text(json.dumps(catalog))
    text = "Package: private-bin\nArchitecture: amd64\nSource: private-source\nVersion: 3\n"
    metadata = {"date": NOW.strftime("%a, %d %b %Y %H:%M:%S UTC"), "release_sha256": "a" * 64}
    monkeypatch.setattr(ci.audit, "signed_index", lambda *args: (text, metadata))
    rows = {"squashed": [ROW], "all-layers": [ROW, dict(ROW, version="1")]}
    views = {}
    for scope, items in rows.items():
        content = "\n".join(sorted(json.dumps(r, sort_keys=True) for r in items))
        views[scope] = {
            "matches": len(items),
            "inventory_sha256": ci.audit.digest(content.encode()),
        }
    meta = {"distro": "ubuntu", "image": IMAGE, "database_built": NOW.isoformat(), "scopes": views}
    return {"details": rows, "evidence": meta}


def test_counts_distinct_ids_and_binary_versions(tmp_path, monkeypatch, capsys):
    (tmp_path / "scan.json").write_text(json.dumps(example(tmp_path, monkeypatch)))
    monkeypatch.setattr(sys, "argv", ["triage", str(tmp_path), IMAGE])
    ci.main()
    log = capsys.readouterr().out
    assert KEY not in log and "private-" not in log
    result = json.loads(log.split("Advisory evidence ")[1])
    assert result["release_approved"] is False
    assert result["scopes"]["squashed"]["matches"] == 1
    history = result["scopes"]["all-layers"]
    assert history["kev_ids"] == history["distinct_ids"] == 1
    assert history["ubuntu_priority_ids"] == {"high": 1}
    assert history["package_matches"] == {
        "compare_fix": 1,
        "binary_fix_matches": 1,
        "open": 0,
        "manual": 0,
    }


def test_open_and_unmapped_stay_unresolved():
    doc = record()
    assert ci.classify(ROW, "private-source", doc) == "open"
    assert ci.classify(ROW, "other", doc) == "manual"
    assert ci.classify(ROW, "private-source", dict(doc, withdrawn="date")) == "manual"
    doc["affected"][0]["package"]["ecosystem"] = "Ubuntu:Pro:24.04:LTS"
    assert ci.classify(ROW, "private-source", doc) == "manual"
    counts = ci.summarize([ROW], {}, {}, set())
    assert counts["missing_osv_ids"] == counts["package_matches"]["manual"] == 1


@pytest.mark.parametrize("change", ["missing", "duplicate", "substituted"])
def test_inconsistent_archive_rejected(tmp_path, change):
    docs = {"missing": [], "duplicate": [record(), record()], "substituted": [{"id": "unrelated"}]}
    with pytest.raises(ValueError):
        ci.read_osv(archive(tmp_path, *docs[change]), {KEY})


@pytest.mark.parametrize("change", ["old", "future", "wrong_image", "tamper", "stale_index"])
def test_reject_inconsistent_evidence(tmp_path, monkeypatch, change):
    report = example(tmp_path, monkeypatch)
    now = NOW
    if change == "old":
        now += timedelta(days=31)
    elif change == "future":
        now -= timedelta(days=1)
    elif change == "stale_index":
        now += timedelta(days=8)
    elif change == "wrong_image":
        report["evidence"]["image"] = "sha256:" + "f" * 64
    else:
        report["details"]["all-layers"].pop()
    with pytest.raises(ValueError):
        ci.triage(report, IMAGE, tmp_path, now)


def test_error_does_not_publish_private_data(tmp_path, monkeypatch, capsys):
    (tmp_path / "scan.json").write_text(json.dumps({"evidence": {"image": "private-detail"}}))
    monkeypatch.setattr(sys, "argv", ["triage", str(tmp_path), IMAGE])
    with pytest.raises(SystemExit, match="incomplete") as error:
        ci.main()
    assert "private-detail" not in str(error.value) + capsys.readouterr().out


def test_export_filename_variants_and_missing_affected(tmp_path):
    path = tmp_path / "osv.tar.xz"
    with tarfile.open(path, "w:xz") as tar:
        data = json.dumps({"id": "UBUNTU-" + KEY, "severity": None}).encode()
        entry = tarfile.TarInfo("osv/ubuntu-" + KEY.lower() + ".osv.json")
        entry.size = len(data)
        tar.addfile(entry, BytesIO(data))
    docs = ci.read_osv(path, {KEY})
    counts = ci.summarize([ROW], {"private-bin": "private-source"}, docs, set())
    assert counts["package_matches"]["manual"] == 1
    assert counts["ubuntu_priority_ids"] == {"unknown": 1}


@pytest.mark.parametrize("limit", ["MAX_EXPANDED", "MAX_SELECTED"])
def test_osv_limits_apply_before_materialization(tmp_path, monkeypatch, limit):
    path = archive(tmp_path, record())
    monkeypatch.setattr(ci, limit, 16)
    with pytest.raises(ValueError):
        ci.read_osv(path, {KEY})


def test_linked_notice_requires_source_release_binary_and_reverse_link(tmp_path):
    from copy import deepcopy

    doc = record(True)
    notice_key = "USN-1000-1"
    doc["related"] = [notice_key]
    notice = dict(record(True), id=notice_key, upstream=[doc["id"]])
    path = tmp_path / "notices.tar.xz"
    with tarfile.open(path, "w:xz") as tar:
        data = json.dumps(notice).encode()
        entry = tarfile.TarInfo("osv/usn/" + notice_key + ".json")
        entry.size = len(data)
        tar.addfile(entry, BytesIO(data))
    matched = ci.read_osv(path, ci.linked_notices(doc), notices=True)
    assert ci.corroborated(ROW, "private-source", doc, matched)
    for field in ("source", "ecosystem", "binary", "upstream", "withdrawn", "fix"):
        bad = deepcopy(notice)
        entry = bad["affected"][0]
        if field == "source":
            entry["package"]["name"] = "other"
        elif field == "ecosystem":
            entry["package"]["ecosystem"] = "Ubuntu:22.04:LTS"
        elif field == "binary":
            entry["ecosystem_specific"]["binaries"][0]["binary_version"] = "4"
        elif field == "fix":
            entry["ranges"][0]["events"][1]["fixed"] = "4"
        elif field == "withdrawn":
            bad["withdrawn"] = "example"
        else:
            bad["upstream"] = []
        assert not ci.corroborated(ROW, "private-source", doc, {notice_key: bad})
    counts = ci.summarize(
        [ROW, dict(ROW, version="1")], {"private-bin": "private-source"}, {KEY: doc}, set(), matched
    )
    assert counts["notice_corroborated_matches"] == 1
    assert counts["pending_cvss_v3_ids"] == {"unknown": 1}


@pytest.mark.parametrize(
    ("vector", "score"),
    [
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H", 98),
        ("CVSS:3.0/AV:N/AC:L/PR:N/UI:N/S:C/C:H/I:H/A:H", 100),
        ("CVSS:3.1/AV:L/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H", 78),
        ("CVSS:3.1/AV:N/AC:L/PR:L/UI:R/S:C/C:L/I:L/A:N", 54),
        ("CVSS:3.1/AV:N/AC:L/PR:N/UI:R/S:U/C:N/I:N/A:N", 0),
        ("CVSS:3.1/AV:L/AC:L/PR:L/UI:N/S:U/C:H/I:H/I:L", None),
        ("CVSS:3.1/AV:P/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:X", None),
        ("CVSS:4.0/AV:N", None),
    ],
)
def test_base_vectors(vector, score):
    from scripts.advisory_priority import base_tenths

    assert base_tenths(vector) == score


def test_priorities_are_distinct_from_base_score_and_kev():
    doc = record()
    doc["severity"].append(
        {"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"}
    )
    args = ([ROW, ROW], {"private-bin": "private-source"}, {KEY: doc}, set())
    counts = ci.summarize(*args)
    assert counts["ubuntu_priority_ids"] == {"high": 1}
    assert counts["cvss_v3_ids"] == counts["pending_cvss_v3_ids"] == {"critical": 1}
    assert counts["kev_ids"] == 0
    doc["severity"].append({"type": "CVSS_V3", "score": "unknown"})
    assert ci.summarize(*args)["cvss_v3_ids"] == {"unknown": 1}
