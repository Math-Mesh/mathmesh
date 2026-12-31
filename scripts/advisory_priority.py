"""Defensive triage of Canonical OSV CVSS v3 base vectors. No release decisions."""

import math


def base_tenths(vector):
    """FIRST CVSS v3.0/v3.1 base equations and v3.1 Appendix A rounding."""
    if not isinstance(vector, str):
        return None
    version, *metrics = vector.split("/")
    if version not in ("CVSS:3.0", "CVSS:3.1") or len(metrics) != 8:
        return None
    try:
        m = dict(part.split(":") for part in metrics)
        changed = {"C": True, "U": False}[m["S"]]
        value = {"N": 0, "L": 0.22, "H": 0.56}
        fraction = 1 - math.prod(1 - value[m[k]] for k in ("C", "I", "A"))
        impact = 6.42 * fraction
        if changed:
            impact = 7.52 * (fraction - 0.029) - 3.25 * (fraction - 0.02) ** 15
        access = {"N": 0.85, "A": 0.62, "L": 0.55, "P": 0.2}[m["AV"]]
        complexity = {"L": 0.77, "H": 0.44}[m["AC"]]
        privileges = {"N": 0.85, "L": 0.68 if changed else 0.62, "H": 0.5 if changed else 0.27}[
            m["PR"]
        ]
        interaction = {"N": 0.85, "R": 0.62}[m["UI"]]
    except (ValueError, KeyError):
        return None
    if impact <= 0:
        return 0
    combined = impact + 8.22 * access * complexity * privileges * interaction
    score = min(10, combined * (1.08 if changed else 1))
    return (round(score * 100_000) + 9999) // 10_000


def band(doc):
    values = [
        base_tenths(s["score"]) for s in (doc.get("severity") or []) if s["type"] == "CVSS_V3"
    ]
    if not values or None in values or doc.get("withdrawn"):
        return "unknown"
    peak = max(values)
    for minimum, label in ((90, "critical"), (70, "high"), (40, "medium"), (1, "low")):
        if peak >= minimum:
            return label
    return "none"
