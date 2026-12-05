"""The upstream review queue must never grant task eligibility."""

from copy import deepcopy
import json

import pytest

from upstream_review import git_blob, inspect_checkout, load, public_records, validate


def test_source_records_are_inactive():
    records = public_records()
    assert len(records) == 2
    assert all(not item["eligible_for_assignment"] for item in records)
    assert all(not item["statement_verified"] for item in records)
    assert all(item["stage"] == "quarantined" for item in records)


@pytest.mark.parametrize("problem", ["path", "revision", "toolchain", "duplicate", "source"])
def test_invalid_manifest(problem):
    data = deepcopy(load())
    if problem == "path":
        data["records"][0]["path"] = "../outside.lean"
    elif problem == "revision":
        data["revision"] = "main"
    elif problem == "toolchain":
        data["lean_toolchain"] = "nightly"
    elif problem == "duplicate":
        data["records"].append(data["records"][0])
    else:
        data["records"][0]["original_source"] = "https://example.com"
    with pytest.raises(ValueError):
        validate(data)


def test_source_inspection_rejects_modified_bytes(tmp_path):
    data = deepcopy(load())
    files = {
        "lean-toolchain": (data["lean_toolchain"] + "\n").encode(),
        "lake-manifest.json": json.dumps(
            {"packages": [{"name": "mathlib", "rev": data["mathlib_revision"]}]}
        ).encode(),
    }
    for item in data["records"]:
        files[item["path"]] = b"synthetic source; not Lean"
        item["blob_sha"] = git_blob(files[item["path"]])
    data["toolchain_blob"] = git_blob(files["lean-toolchain"])
    data["manifest_blob"] = git_blob(files["lake-manifest.json"])
    for relative, contents in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
    assert inspect_checkout(tmp_path, data)["checked_files"] == 4
    (tmp_path / data["records"][0]["path"]).write_text("changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        inspect_checkout(tmp_path, data)
