"""Synthetic release and advisory fixtures. No network, local keys or operational data."""

import json
import lzma
from types import SimpleNamespace
import pytest
from scripts import review_advisories as review

CVE = "CVE-2000-0000"
ROW = {
    "id": CVE,
    "type": "deb",
    "package": "demo-bin",
    "version": "2",
    "severity": "High",
    "namespace": "ubuntu:distro:ubuntu:24.04",
}
STANZA = "Package: demo-bin\nArchitecture: amd64\nSource: demo (2)\nVersion: 2\n"
KEV = {
    "catalogVersion": "demo",
    "dateReleased": "demo",
    "count": 1,
    "vulnerabilities": [{"cveID": CVE}],
}


def record(status="needed", version=""):
    return {
        "id": CVE,
        "priority": "medium",
        "updated_at": "demo",
        "packages": [
            {
                "name": "demo",
                "statuses": [
                    {"release_codename": "jammy", "status": "not-affected"},
                    {"release_codename": "noble", "status": status, "description": version},
                ],
            }
        ],
    }


def report(row=ROW):
    return {
        "evidence": {
            "image": "sha256:" + "1" * 64,
            "distro": "ubuntu",
            "scopes": {
                s: {
                    "matches": 1,
                    "inventory_sha256": review.digest(json.dumps(row, sort_keys=True).encode()),
                }
                for s in review.SCOPES
            },
        },
        "details": {s: [row] for s in review.SCOPES},
    }


@pytest.mark.parametrize(
    ("status", "version", "expected"),
    [
        ("ignored", "", "open"),
        ("needs-triage", "", "open"),
        ("deferred", "", "open"),
        ("unknown", "", "open"),
        ("needed", "", "open"),
        ("not-affected", "", "vendor-not-affected"),
        ("released", "2", "exact-fix-match"),
        ("released", "3", "compare-release"),
        ("released", "1", "compare-release"),
    ],
)
def test_vendor_status_does_not_assume_version_order(status, version, expected):
    result = review.assess(ROW, "demo", record(status, version), {CVE})
    assert result["action"] == expected and result["kev"]


def test_ambiguous_or_unrelated_records_refused():
    doc = record()
    for incorrect in [
        dict(doc, id="other"),
        dict(doc, packages=[]),
        dict(doc, packages=doc["packages"] * 2),
    ]:
        with pytest.raises(ValueError):
            review.assess(ROW, "demo", incorrect, set())


@pytest.mark.parametrize(
    "row",
    [
        dict(ROW, id="../outside"),
        dict(ROW, type="python"),
        dict(ROW, namespace="other"),
        dict(ROW, version=""),
    ],
)
def test_wrong_inventory_rejected(row):
    with pytest.raises(ValueError):
        list(review.scan_rows(report(row)))


def test_checked_inventory_for_both_views():
    example = report()
    example["details"]["all-layers"] = [dict(ROW, version="1")]
    with pytest.raises(ValueError):
        list(review.scan_rows(example))


@pytest.mark.parametrize(
    "catalog",
    [
        dict(KEV, count=2),
        dict(KEV, count=0, vulnerabilities=[]),
        dict(KEV, count=2, vulnerabilities=KEV["vulnerabilities"] * 2),
    ],
)
def test_incomplete_catalog_refused(catalog):
    with pytest.raises(ValueError):
        review.kev_ids(catalog)


@pytest.mark.parametrize("bad", [None, "signer", "suite", "digest", "size"])
def test_verify_index(monkeypatch, tmp_path, bad):
    data = lzma.compress(STANZA.encode())
    (tmp_path / "noble.xz").write_bytes(data)
    (tmp_path / "noble-Release").write_bytes(b"opaque")
    payload = f"Suite: {'other' if bad == 'suite' else 'noble'}\nCodename: noble\nDate: example\n {review.digest(data if bad != 'digest' else b'')} {len(data) + int(bad == 'size')} main/binary-amd64/Packages.xz\n"

    def verify(cmd, **kw):
        assert cmd[0] == "gpgv" and kw["input"] == b"opaque" and kw["check"]
        return SimpleNamespace(
            stderr=(
                "[GNUPG:] VALIDSIG " + ("wrong" if bad == "signer" else review.SIGNER)
            ).encode(),
            stdout=payload.encode(),
        )

    monkeypatch.setattr(review.subprocess, "run", verify)
    if bad:
        with pytest.raises(ValueError):
            review.signed_index(tmp_path, "noble")
    else:
        assert review.signed_index(tmp_path, "noble")[0] == STANZA


def test_full_review_keeps_layers_and_blocks_release(tmp_path, monkeypatch):
    monkeypatch.setattr(review, "signed_index", lambda *args: (STANZA, {}))
    (tmp_path / "kev.json").write_text(json.dumps(KEV))
    (tmp_path / (CVE + ".json")).write_text(json.dumps(record()))
    output = review.review(report(), tmp_path)
    assert not output["release_approved"]
    assert [r["scope"] for r in output["rows"]] == list(review.SCOPES)
    assert all(r["kev"] and r["source"] == "demo" and r["index_match"] for r in output["rows"])
