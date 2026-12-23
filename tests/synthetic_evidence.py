"""Synthetic persistence evidence only. Actual Lean qualification runs separately in CI."""

DIAGNOSTICS = """'mesh_target' does not depend on any axioms
MATHMESH_DEP_BEGIN
MATHMESH_TYPE_DEP Nat
MATHMESH_TYPE_DEP Eq
MATHMESH_PROOF_DEP Eq.refl
MATHMESH_DEP_END
"""
