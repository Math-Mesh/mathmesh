"""Tests for the direct-constant report parser; no Lean execution here."""

import pytest

from verifier.dependencies import parse_dependencies


def test_complete_report():
    report = "\n".join(
        [
            "info: MATHMESH_DEP_BEGIN",
            "file:1:1: info: MATHMESH_TYPE_DEP Nat",
            "info: MATHMESH_PROOF_DEP Nat.add_comm",
            "info: MATHMESH_PROOF_DEP Nat.add_comm",
            "info: MATHMESH_DEP_END",
        ]
    )
    assert parse_dependencies(report) == {
        "statement_constants": ["Nat"],
        "proof_constants": ["Nat.add_comm"],
    }


@pytest.mark.parametrize(
    "report",
    [
        "info: MATHMESH_PROOF_DEP Nat.add_comm",
        "info: MATHMESH_DEP_BEGIN\ninfo: MATHMESH_DEP_END",
        "info: MATHMESH_DEP_BEGIN\ninfo: MATHMESH_DEP_BEGIN",
    ],
)
def test_incomplete_or_invalid_report(report):
    with pytest.raises(ValueError):
        parse_dependencies(report)
