"""Fail closed on CodeQL SARIF findings; analysis completion alone is not a clean scan."""

import argparse
import json
from pathlib import Path

MAX_SARIF = 20 * 1024 * 1024


def check(document):
    if (
        type(document) is not dict
        or document.get("version") != "2.1.0"
        or type(document.get("runs")) is not list
        or not document["runs"]
    ):
        raise ValueError("Missing valid SARIF runs")
    count = 0
    for run in document["runs"]:
        if (
            type(run) is not dict
            or run.get("tool", {}).get("driver", {}).get("name") != "CodeQL"
            or type(run.get("results")) is not list
        ):
            raise ValueError("Missing CodeQL result evidence")
        if any(
            invocation.get("executionSuccessful") is False
            for invocation in run.get("invocations", [])
        ):
            raise ValueError("Unsuccessful CodeQL invocation")
        count += len(run["results"])
    if count:
        raise ValueError(
            f"CodeQL reported {count} findings; inspect and resolve them before qualification"
        )
    return len(document["runs"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    files = sorted(args.directory.glob("*.sarif"))
    if not files:
        raise SystemExit("No CodeQL SARIF files; refusing a clean-scan claim")
    runs = 0
    try:
        for path in files:
            if path.stat().st_size > MAX_SARIF:
                raise ValueError("SARIF size limit")
            runs += check(json.loads(path.read_text()))
    except (ValueError, TypeError, AttributeError, OSError):
        raise SystemExit(
            "CodeQL result gate failed: findings, missing evidence or unsuccessful analysis; inspect the analysis output"
        ) from None
    print(f"CodeQL result gate passed: 0 findings in {len(files)} SARIF files / {runs} runs.")


if __name__ == "__main__":
    main()
