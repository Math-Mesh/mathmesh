"""Read-only research catalogue; candidates cannot enter the existing claim queue."""

import hashlib
import json
from pathlib import Path

CATALOGUE = Path(__file__).resolve().parent / "research" / "catalogue.json"


def validate(entries):
    by_id = {}
    for entry in entries:
        key = entry["id"]
        if not key or key in by_id:
            raise ValueError("Duplicate or empty catalogue ID")
        stage = entry["stage"]
        if stage not in {"seed", "candidate", "reference"}:
            raise ValueError("Unknown catalogue stage")
        if stage == "reference":
            if entry["statement"] is not None or entry["kind"] != "open-reference":
                raise ValueError("Research references are not formal task statements")
        elif not entry["statement"] or entry["kind"] != "known-training":
            raise ValueError("Training entries require an exact statement")
        if stage == "candidate" and not entry.get("reference_proof"):
            raise ValueError("Candidate training entry requires a trusted fixture")
        by_id[key] = entry

    visited = set()
    active = set()

    def visit(key):
        if key in active:
            raise ValueError("Cyclic research prerequisites")
        if key in visited:
            return
        if key not in by_id:
            raise ValueError("Unknown research prerequisite")
        active.add(key)
        for dependency in by_id[key]["prerequisites"]:
            visit(dependency)
        active.remove(key)
        visited.add(key)

    for key in by_id:
        visit(key)
    return by_id


def load():
    return validate(json.loads(CATALOGUE.read_text(encoding="utf-8")))


def public_entry(entry):
    result = {key: value for key, value in entry.items() if key != "reference_proof"}
    statement = result["statement"]
    result["statement_sha256"] = (
        hashlib.sha256(statement.encode()).hexdigest() if statement else None
    )
    result["eligible_for_assignment"] = result["stage"] == "seed"
    return result


def catalogue(kind=None, difficulty=None):
    return [
        public_entry(entry)
        for entry in load().values()
        if (kind is None or entry["kind"] == kind)
        and (difficulty is None or entry["difficulty"] == difficulty)
    ]


def graph():
    entries = load()
    return {
        "edge_type": "suggested_learning_prerequisite",
        "nodes": [public_entry(entry) for entry in entries.values()],
        "edges": [
            {"from": dependency, "to": entry["id"]}
            for entry in entries.values()
            for dependency in entry["prerequisites"]
        ],
    }


def training_lemmas():
    """Expose repository-reviewed fixtures only; never execute or trust submitted code."""
    path = CATALOGUE.parent.parent / "verification" / "training.json"
    fixtures = json.loads(path.read_text(encoding="utf-8"))
    seeds = {entry["id"]: entry for entry in load().values() if entry["stage"] == "seed"}
    if {item["id"] for item in fixtures} != set(seeds) or len(fixtures) != len(seeds):
        raise ValueError("Training library does not match the approved seed catalogue")
    result = []
    for item in fixtures:
        entry = seeds[item["id"]]
        if item["statement"] != entry["statement"]:
            raise ValueError("Training lemma statement mismatch")
        result.append(
            {
                "id": item["id"],
                "title": entry["title"],
                "statement": item["statement"],
                "statement_sha256": hashlib.sha256(item["statement"].encode()).hexdigest(),
                "proof": item["proof"],
                "proof_sha256": hashlib.sha256(item["proof"].encode()).hexdigest(),
                "kind": "known-training-fixture",
                "toolchain": "leanprover/lean4:v4.19.0",
                "mathlib_revision": "c44e0c8ee63ca166450922a373c7409c5d26b00b",
                "source": "verification/training.json",
            }
        )
    return result
