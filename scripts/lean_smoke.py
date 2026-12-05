"""Compile only the reviewed repository training fixtures, never remote submissions."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verifier.dependencies import parse_dependencies
from verifier.review import MATHLIB_REVISION, audit, build


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mathlib-dir", type=Path, required=True)
    parser.add_argument("--lake", default="lake")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    directory = args.mathlib_dir.resolve()
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=directory, text=True
    ).strip()
    if revision != MATHLIB_REVISION:
        raise SystemExit("Mathlib revision does not match the reviewed pin.")
    toolchain = (directory / "lean-toolchain").read_text().strip()
    if toolchain != (ROOT / "verification/lean-toolchain").read_text().strip():
        raise SystemExit("Lean toolchain does not match the reviewed pin.")
    version = subprocess.check_output(
        [args.lake, "env", "lean", "--version"], cwd=directory, text=True
    ).strip()
    if "version 4.19.0" not in version:
        raise SystemExit("Unexpected Lean compiler version.")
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
    instrumentation = (ROOT / "verification/direct_dependencies.lean").read_text()
    results = []
    for name, code, expected in cases:
        if expected:
            code += "\n" + instrumentation
        result = subprocess.run(
            [args.lake, "env", "lean", "--stdin"],
            input=code,
            cwd=directory,
            text=True,
            capture_output=True,
            timeout=120,
        )
        output = result.stdout + result.stderr
        accepted = result.returncode == 0 and audit(output)
        dependencies = None
        dependency_error = None
        if expected and accepted:
            try:
                dependencies = parse_dependencies(output)
            except ValueError as error:
                dependency_error = str(error)
        passed = accepted == expected and dependency_error is None
        if not passed:
            print(f"Trusted fixture {name}: {dependency_error or 'unexpected compiler result'}")
            print(output[-8000:])
        results.append(
            {
                "case": name,
                "expected_acceptance": expected,
                "accepted": accepted,
                "passed": passed,
                "returncode": result.returncode,
                "source_sha256": hashlib.sha256(code.encode()).hexdigest(),
                "diagnostics": output,
                "direct_dependencies": dependencies,
                "dependency_error": dependency_error,
            }
        )
        print(
            f"{name}: {'PASS' if passed else 'FAIL'} (accepted={accepted}, compiler_exit={result.returncode})"
        )
    report = {
        "toolchain": toolchain,
        "compiler": version,
        "mathlib_revision": revision,
        "results": results,
        "scope": "Trusted fixtures compiled locally; not Docker isolation or a production submission service.",
    }
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n")
    if not all(item["passed"] for item in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
