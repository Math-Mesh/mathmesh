"""Catalogue integrity tests; no network or Lean installation is needed."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from research_catalogue import catalogue, graph, load, validate


def test_seed_statements_match_existing_trusted_fixtures():
    fixtures = json.loads(
        (Path(__file__).resolve().parents[1] / "verification/training.json").read_text()
    )
    seeds = {entry["id"]: entry["statement"] for entry in catalogue() if entry["stage"] == "seed"}
    assert seeds == {fixture["id"]: fixture["statement"] for fixture in fixtures}


def test_only_seed_tasks_are_eligible():
    items = catalogue()
    assert len(items) == 13
    assert sum(item["eligible_for_assignment"] for item in items) == 4
    assert len(catalogue(kind="open-reference")) == 3
    assert all("reference_proof" not in item for item in items)
    assert all(item["statement_sha256"] is None for item in catalogue(kind="open-reference"))


def test_graph_distinguishes_learning_from_proof_dependencies():
    result = graph()
    assert result["edge_type"] == "suggested_learning_prerequisite"
    assert {"from": "square", "to": "cube-expand"} in result["edges"]


@pytest.mark.parametrize("problem", ["missing", "cycle", "duplicate"])
def test_invalid_catalogues_fail_closed(problem):
    items = deepcopy(list(load().values()))
    if problem == "missing":
        items[0]["prerequisites"] = ["missing-id"]
    elif problem == "cycle":
        items[0]["prerequisites"] = [items[0]["id"]]
    else:
        items.append(items[0])
    with pytest.raises(ValueError):
        validate(items)
