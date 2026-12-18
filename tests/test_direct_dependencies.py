"""Tests for the direct-constant report parser; no Lean execution here."""

import pytest

from verifier.dependencies import parse_dependencies


def test_complete_report():
    report = "\n".join(
        [
            "MATHMESH_DEP_BEGIN",
            "file:1:1: info: MATHMESH_TYPE_DEP Nat",
            "MATHMESH_PROOF_DEP Nat.add_comm",
            "info: MATHMESH_PROOF_DEP Nat.add_comm",
            "MATHMESH_DEP_END",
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


def test_repeated_marker_and_axiom_prefix_inputs_are_bounded_and_rejected():
    from verifier.dependencies import parse_axioms, MAX_PARSE_BYTES

    marker = "MATHMESH_DEP_END " + ("info: MATHMESH_DEP_END a" * 20000)
    axioms = "'mesh_target' depends on axioms: [" + ("'mesh_target' depends on axioms: [\\" * 20000)
    for parser, value in [(parse_dependencies, marker), (parse_axioms, axioms)]:
        with pytest.raises(ValueError):
            parser(value)
        with pytest.raises(ValueError, match="bound"):
            parser("x" * (MAX_PARSE_BYTES + 1))
    assert parse_axioms("'mesh_target' depends on axioms: [propext, Classical.choice]") == [
        "Classical.choice",
        "propext",
    ]
    for value in [
        "'mesh_target' depends on axioms: [[propext]]",
        "'mesh_target' depends on axioms: []",
        "prefix 'mesh_target' depends on axioms: [propext]",
    ]:
        with pytest.raises(ValueError):
            parse_axioms(value)
