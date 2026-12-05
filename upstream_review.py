"""Quarantined upstream metadata. Never import or execute remote Lean code."""

import hashlib
import json
from pathlib import Path
import re

MANIFEST = Path(__file__).resolve().parent / "research" / "upstream.json"
UPSTREAM = "https://github.com/google-deepmind/formal-conjectures"
TOOLCHAIN = "leanprover/lean4:v4.19.0"
MATHLIB = "c44e0c8ee63ca166450922a373c7409c5d26b00b"


def git_blob(data):
    # Git uses SHA-1 object IDs here; this is identification, not a security signature.
    return hashlib.sha1(
        b"blob " + str(len(data)).encode() + b"\0" + data, usedforsecurity=False
    ).hexdigest()


def validate(data):
    if data["repository"] != UPSTREAM:
        raise ValueError("Unapproved upstream repository")
    for key in ("revision", "toolchain_blob", "manifest_blob"):
        if not re.fullmatch(r"[0-9a-f]{40}", data[key]):
            raise ValueError("Upstream source must have immutable Git object identifiers")
    if data["lean_toolchain"] != TOOLCHAIN or data["mathlib_revision"] != MATHLIB:
        raise ValueError("Incompatible upstream toolchain")
    seen = set()
    for item in data["records"]:
        if not re.fullmatch(r"fc-erdos-[0-9]+", item["id"]) or item["id"] in seen:
            raise ValueError("Invalid or duplicate upstream ID")
        number = item["id"].rsplit("-", 1)[1]
        if item["path"] != f"FormalConjectures/ErdosProblems/{number}.lean":
            raise ValueError("Unexpected upstream source path")
        if item["original_source"] != f"https://www.erdosproblems.com/{number}":
            raise ValueError("Unexpected original-source link")
        if not re.fullmatch(r"[0-9a-f]{40}", item["blob_sha"]):
            raise ValueError("Missing source blob identity")
        if not re.fullmatch(r"[A-Za-z0-9_.]+", item["declaration"]):
            raise ValueError("Invalid declaration name")
        if item["upstream_category"] != "research open" or not item["review_notes"]:
            raise ValueError("Unexpected historical category or absent review notes")
        seen.add(item["id"])
    return data


def load():
    return validate(json.loads(MANIFEST.read_text(encoding="utf-8")))


def public_records():
    data = load()
    return [
        {
            "id": item["id"],
            "title": item["title"],
            "declaration": item["declaration"],
            "historical_category": item["upstream_category"],
            "source_url": f"{UPSTREAM}/blob/{data['revision']}/{item['path']}",
            "source_blob_sha": item["blob_sha"],
            "source_revision": data["revision"],
            "original_source": item["original_source"],
            "review_notes": item["review_notes"],
            "stage": "quarantined",
            "eligible_for_assignment": False,
            "statement_verified": False,
        }
        for item in data["records"]
    ]


def inspect_checkout(directory, data=None):
    """Check source bytes and dependency pins only. This is not a Lean build."""
    data = load() if data is None else validate(data)
    directory = Path(directory).resolve()
    targets = {
        "lean-toolchain": data["toolchain_blob"],
        "lake-manifest.json": data["manifest_blob"],
        **{item["path"]: item["blob_sha"] for item in data["records"]},
    }
    for relative, expected in targets.items():
        path = (directory / relative).resolve()
        if not path.is_relative_to(directory) or not path.is_file():
            raise ValueError(f"Missing or unsafe upstream path: {relative}")
        if git_blob(path.read_bytes()) != expected:
            raise ValueError(f"Upstream source hash mismatch: {relative}")
    if (directory / "lean-toolchain").read_text().strip() != TOOLCHAIN:
        raise ValueError("Lean toolchain mismatch")
    manifest = json.loads((directory / "lake-manifest.json").read_text())
    revisions = [p["rev"] for p in manifest["packages"] if p["name"] == "mathlib"]
    if revisions != [MATHLIB]:
        raise ValueError("Mathlib dependency mismatch")
    return {"checked_files": len(targets), "source_bytes_match": True}
