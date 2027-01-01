"""Run reviewed training fixtures in the operator Docker checker, without a database."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verifier.review import build, check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    args = parser.parse_args()
    fixtures = json.loads((ROOT / "verification/training.json").read_text())
    cases = [(item["id"], build(item["statement"], item["proof"]), True) for item in fixtures]
    candidates = json.loads((ROOT / "research/catalogue.json").read_text())
    cases.extend(
        (item["id"], build(item["statement"], item["reference_proof"]), True)
        for item in candidates
        if item["stage"] == "candidate"
    )
    cases.append(
        ("invalid-proof", build(fixtures[0]["statement"], "by\n  intro a b\n  rfl"), False)
    )
    cases.append(
        (
            "admitted-proof",
            "import Mathlib\ntheorem mesh_target : False := by sorry\n#print axioms mesh_target\n",
            False,
        )
    )
    for name, source, expected in cases:
        accepted, detail = check(source, args.image)
        if accepted != expected:
            raise SystemExit(f"{name}: FAIL\n{detail}")
        print(f"{name}: PASS (accepted={accepted})")
    print(
        "Trusted Docker fixture qualification passed; hostile-worker isolation remains a separate gate."
    )


if __name__ == "__main__":
    main()
