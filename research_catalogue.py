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
