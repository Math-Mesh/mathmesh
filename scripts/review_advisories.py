"""Offline Ubuntu 24.04 amd64 triage. Findings never imply permission to release."""

import argparse
from collections import defaultdict
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import subprocess

SIGNER = "F6ECB3762474EDA9D21B7022871920D1991BC93C"
POCKETS = ("noble", "noble-updates", "noble-security")
SCOPES = ("squashed", "all-layers")


def require(ok):
    if not ok:
        raise ValueError("Missing, ambiguous or inconsistent advisory evidence")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def signed_index(folder, pocket):
    """Verify the exact signed bytes used for the package index lookup."""
    release = (folder / f"{pocket}-Release").read_bytes()
    verified = subprocess.run(
        [
            "gpgv",
            "--keyring",
            str((folder / "archive.gpg").resolve()),
            "--status-fd",
            "2",
            "--output",
            "-",
            "-",
        ],
        input=release,
        capture_output=True,
        check=True,
        timeout=20,
    )
    signatures = [
        line.split()[2]
        for line in verified.stderr.decode().splitlines()
        if line.startswith("[GNUPG:] VALIDSIG ")
    ]
    require(signatures == [SIGNER])
    text = verified.stdout.decode()
    require(f"Suite: {pocket}" in text.splitlines() and "Codename: noble" in text.splitlines())
    hashes = re.findall(r"^ ([a-f0-9]{64}) +([0-9]+) main/binary-amd64/Packages\.xz$", text, re.M)
    data = (folder / f"{pocket}.xz").read_bytes()
    require(hashes == [(digest(data), str(len(data)))])
    return lzma.decompress(data).decode(), {
        "sha256": digest(data),
        "release_sha256": digest(release),
        "date": re.search(r"^Date: (.+)$", text, re.M)[1],
    }


def packages(text, names):
    for stanza in text.split("\n\n"):
        fields = dict(
            line.split(": ", 1)
            for line in stanza.splitlines()
            if ": " in line and not line.startswith(" ")
        )
        name = fields.get("Package")
        if name in names:
            require(fields["Architecture"] in ("amd64", "all"))
            yield name, fields.get("Source", name).split()[0], fields["Version"]


def scan_rows(report):
    meta = report["evidence"]
    require(meta["distro"] == "ubuntu" and re.fullmatch(r"sha256:[a-f0-9]{64}", meta["image"]))
    for scope in SCOPES:
        items = report["details"][scope]
        info = meta["scopes"][scope]
        fingerprint = digest(
            "\n".join(sorted(json.dumps(r, sort_keys=True) for r in items)).encode()
        )
        require(info["inventory_sha256"] == fingerprint and info["matches"] == len(items))
        for row in items:
            require(row["type"] == "deb" and row["namespace"] == "ubuntu:distro:ubuntu:24.04")
            require(re.fullmatch(r"CVE-[0-9]{4}-[0-9]{4,}", row["id"]))
            require(row["version"] and row["package"])
            yield scope, row


def kev_ids(catalogue):
    rows = catalogue["vulnerabilities"]
    ids = {r["cveID"] for r in rows}
    require(len(ids) == len(rows) == catalogue["count"] and len(ids) > 0)
    return ids


def assess(row, source, doc, kev):
    require(doc["id"] == row["id"])
    statuses = [
        v
        for pkg in doc["packages"]
        if pkg["name"] == source
        for v in pkg["statuses"]
        if v["release_codename"] == "noble"
    ]
    require(len(statuses) == 1)
    entry = statuses[0]
    status = entry["status"]
    note = entry.get("description") or ""
    if status == "released" and note == row["version"]:
        action = "exact-fix-match"
    elif status == "not-affected":
        action = "vendor-not-affected"
    elif status == "released":
        action = "compare-release"
    else:
        action = "open"
    return {
        "id": row["id"],
        "package": row["package"],
        "version": row["version"],
        "source": source,
        "status": status,
        "vendor_note": note,
        "priority": doc["priority"],
        "updated": doc["updated_at"],
        "cvss3": doc.get("cvss3"),
        "kev": row["id"] in kev,
        "action": action,
        "severity": row["severity"],
        "notices": doc.get("notices_ids", []),
    }


def review(report, folder):
    items = list(scan_rows(report))
    names = {r["package"] for _, r in items}
    sources = defaultdict(set)
    versions = defaultdict(dict)
    indexes = {}
    for pocket in POCKETS:
        text, indexes[pocket] = signed_index(folder, pocket)
        for name, source, version in packages(text, names):
            sources[name].add(source)
            require(pocket not in versions[name])
            versions[name][pocket] = version
    require(set(sources) == names and all(len(s) == 1 for s in sources.values()))
    raw = (folder / "kev.json").read_bytes()
    catalog = json.loads(raw)
    kev = kev_ids(catalog)
    docs = {}
    hashes = {}
    rows = []
    for scope, row in items:
        key = row["id"]
        if key not in docs:
            data = (folder / (key + ".json")).read_bytes()
            hashes[key] = digest(data)
            docs[key] = json.loads(data)
        result = assess(row, next(iter(sources[row["package"]])), docs[key], kev)
        published = versions[row["package"]]
        result.update(
            scope=scope, versions=published, index_match=row["version"] in published.values()
        )
        rows.append(result)
    return {
        "release_approved": False,
        "image": report["evidence"]["image"],
        "release_indexes": indexes,
        "kev": {
            "version": catalog["catalogVersion"],
            "date": catalog["dateReleased"],
            "sha256": digest(raw),
        },
        "ubuntu_sha256": hashes,
        "rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scan", type=Path)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        result = review(json.loads(args.scan.read_bytes()), args.folder)
        with os.fdopen(os.open(args.output, os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600), "w") as f:
            json.dump(result, f, indent=2)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        subprocess.SubprocessError,
        lzma.LZMAError,
    ):
        raise SystemExit(
            "Review incomplete. Check the scan, signed inputs and unused output path."
        ) from None
    print("Private triage saved. Release remains blocked.")


if __name__ == "__main__":
    main()
