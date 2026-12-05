"""Parse direct dependency instrumentation from trusted, accepted Lean fixtures only."""

import re

MARKER = re.compile(
    r"^.*?info: MATHMESH_(DEP_BEGIN|DEP_END|TYPE_DEP|PROOF_DEP)(?: (.+))?$"
)


def parse_dependencies(output):
    started = False
    ended = False
    types = set()
    proofs = set()
    for line in output.splitlines():
        match = MARKER.fullmatch(line)
        if not match:
            continue
        kind, name = match.groups()
        if kind == "DEP_BEGIN":
            if started or name:
                raise ValueError("Duplicate or malformed dependency begin")
            started = True
        elif kind == "DEP_END":
            if not started or ended or name:
                raise ValueError("Malformed dependency end")
            ended = True
        else:
            if not started or ended or not name:
                raise ValueError("Dependency outside trusted instrumentation")
            (types if kind == "TYPE_DEP" else proofs).add(name)
    if not started or not ended or not types or not proofs:
        raise ValueError("Incomplete dependency output")
    return {"statement_constants": sorted(types), "proof_constants": sorted(proofs)}
