"""Review packets are deterministic, private, fail closed and never mutate data."""

import hashlib
import json
import sqlite3
import subprocess
import sys

import pytest

import privacy_preflight as review
from privacy_inventory import InventoryError, _SCOPE
from tests.test_account_lifecycle import linked, owner
from tests.test_privacy_inventory import snapshot
from tests.test_research_protocol import send


def test_preflight_classifies_every_inventory_table():
    assert review._classification().keys() == _SCOPE.keys()


def test_review_packet_binds_snapshot_policy_and_subject(client, tmp_path):
    first, first_headers = owner(client)
    second, _ = owner(client)
    path = snapshot(tmp_path)
    before = path.read_bytes(), path.stat().st_mtime_ns, set(tmp_path.iterdir())
    a = review.preflight(path, first["owner_id"])
    b = review.preflight(path, second["owner_id"])
    assert a["inventory"]["rows"] == b["inventory"]["rows"]
    assert a["review_packet_sha256"] != b["review_packet_sha256"]
    assert a == review.preflight(path, first["owner_id"])
    assert a["snapshot_sha256"] == hashlib.sha256(before[0]).hexdigest()
    assert a["draft_policy_sha256"] == hashlib.sha256(review.POLICY_PATH.read_bytes()).hexdigest()
    assert not any(
        a[k]
        for k in (
            "policy_approved",
            "mutation_authorized",
            "erasure_complete",
            "record_level_plan_complete",
        )
    )
    assert before == (path.read_bytes(), path.stat().st_mtime_ns, set(tmp_path.iterdir()))
    _, headers = linked(client, first_headers)
    assert send(client, headers, "review", "Sensitive synthetic message").is_success
    changed = snapshot(tmp_path, "changed.db")
    c = review.preflight(changed, first["owner_id"])
    assert c["review_packet_sha256"] != a["review_packet_sha256"]
    assert c["review_queues"]["message_and_receipt"]["rows_by_table"]["research_messages"] == 1
    for private in (*first.values(), "Sensitive synthetic message", str(path), str(changed)):
        assert private not in json.dumps(c)
    flattened = {
        table: count
        for queue in c["review_queues"].values()
        for table, count in queue["rows_by_table"].items()
    }
    assert flattened == c["inventory"]["rows"]
    assert all(q["disposition"] == "undecided_pending_review" for q in c["review_queues"].values())


def test_preflight_rejects_outdated_mapping(client, tmp_path, monkeypatch):
    person, _ = owner(client)
    path = snapshot(tmp_path)
    monkeypatch.setitem(review.CATEGORIES, "duplicate", "owners")
    with pytest.raises(InventoryError, match="mapping"):
        review.preflight(path, person["owner_id"])


def test_preflight_rejects_unknown_schema_and_unknown_owner(client, tmp_path):
    person, _ = owner(client)
    path = snapshot(tmp_path)
    with pytest.raises(InventoryError, match="Owner absent"):
        review.preflight(path, "missing-owner")
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE unknown_data (body TEXT)")
    with pytest.raises(InventoryError, match="Unknown table"):
        review.preflight(path, person["owner_id"])


def test_preflight_rejects_change_during_inspection(client, tmp_path, monkeypatch):
    person, _ = owner(client)
    path = snapshot(tmp_path)
    original = review._inspect_subject

    def changed(snapshot_path, subject):
        packet = original(snapshot_path, subject)
        with sqlite3.connect(snapshot_path) as c:
            c.execute("UPDATE owners SET name='Changed' WHERE id=?", (subject,))
        return packet

    monkeypatch.setattr(review, "_inspect_subject", changed)
    with pytest.raises(InventoryError, match="changed during preflight"):
        review.preflight(path, person["owner_id"])


def test_preflight_cli_has_no_apply_mode(client, tmp_path):
    person, _ = owner(client)
    path = snapshot(tmp_path)
    root = review.POLICY_PATH.parents[2]
    before = path.read_bytes()
    command = [sys.executable, "-m", "privacy_preflight", str(path)]
    options = dict(
        input=person["owner_id"] + "\n", capture_output=True, text=True, cwd=root, timeout=10
    )
    valid = subprocess.run(command, **options)
    assert valid.returncode == 0 and not valid.stderr
    assert json.loads(valid.stdout) == review.preflight(path, person["owner_id"])
    denied = subprocess.run(command + ["--apply"], **options)
    assert denied.returncode != 0 and not denied.stdout
    assert path.read_bytes() == before


def test_packet_preserves_binding_and_keeps_identifiers_private(client, tmp_path):
    person, _ = owner(client)
    path = snapshot(tmp_path)
    subject = person["owner_id"]
    result = review.preflight(path, subject)
    receipt = result.pop("review_packet_sha256")
    canonical = review._canonical({"subject": subject, "packet": result})
    assert receipt == hashlib.sha256(canonical).hexdigest()
    assert subject not in json.dumps(result)
    assert subject not in json.dumps(result["inventory"])


def test_isolated_preflight_refuses_unknown_input_without_echo(client, tmp_path):
    person, _ = owner(client)
    path = snapshot(tmp_path)
    command = [sys.executable, "-I", review.__file__, str(path)]
    options = dict(capture_output=True, text=True, cwd=tmp_path, timeout=10)
    missing = "unregistered-synthetic-owner"
    denied = subprocess.run(command, input=missing + "\n", **options)
    assert denied.returncode == 2 and not denied.stdout and missing not in denied.stderr
    subject = person["owner_id"]
    valid = subprocess.run(command, input=subject + "\n", **options)
    assert valid.returncode == 0 and not valid.stderr and subject not in valid.stdout
    assert json.loads(valid.stdout) == review.preflight(path, subject)
