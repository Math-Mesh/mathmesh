"""Bounded string parsing for trusted compiler dependency and axiom reports."""

import re

MAX_PARSE_BYTES = 1024 * 1024
KINDS = {"MATHMESH_DEP_BEGIN", "MATHMESH_DEP_END", "MATHMESH_TYPE_DEP", "MATHMESH_PROOF_DEP"}


def bounded(output):
    if (
        type(output) is not str
        or len(output) > MAX_PARSE_BYTES
        or len(output.encode()) > MAX_PARSE_BYTES
    ):
        raise ValueError("Compiler report exceeds parser bound")


def parse_dependencies(output):
    bounded(output)
    started = False
    ended = False
    types = set()
    proofs = set()
    for line in output.splitlines():
        if not line.startswith("MATHMESH_"):
            _, separator, line = line.partition("info: ")
            if not separator:
                continue
        marker, separator, name = line.partition(" ")
        if marker not in KINDS:
            continue
        if marker == "MATHMESH_DEP_BEGIN":
            if started or separator:
                raise ValueError("Duplicate or malformed dependency begin")
            started = True
        elif marker == "MATHMESH_DEP_END":
            if not started or ended or separator:
                raise ValueError("Malformed dependency end")
            ended = True
        else:
            if not started or ended or not separator or not name or name != name.strip():
                raise ValueError("Dependency outside trusted instrumentation")
            (types if marker == "MATHMESH_TYPE_DEP" else proofs).add(name)
    if not started or not ended or not types or not proofs:
        raise ValueError("Incomplete dependency output")
    return {"statement_constants": sorted(types), "proof_constants": sorted(proofs)}


def parse_axioms(output):
    """The single exact target report must contain only the private-alpha allowlist."""
    bounded(output)
    if re.search(r"\b(?:warning|error):", output, re.I):
        raise ValueError("Compiler warning or error")
    reports = [line.strip() for line in output.splitlines() if "'mesh_target'" in line]
    if len(reports) != 1:
        raise ValueError("Ambiguous axiom report")
    report = reports[0]
    if report == "'mesh_target' does not depend on any axioms":
        return []
    prefix = "'mesh_target' depends on axioms: ["
    if not report.startswith(prefix) or not report.endswith("]"):
        raise ValueError("Invalid axiom report")
    payload = report[len(prefix) : -1]
    if "[" in payload or "]" in payload:
        raise ValueError("Invalid axiom report")
    names = [name.strip() for name in payload.split(",") if name.strip()]
    if not names or set(names) - {"propext", "Classical.choice", "Quot.sound"}:
        raise ValueError("Unapproved axiom")
    return sorted(set(names))
