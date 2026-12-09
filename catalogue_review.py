"""Offline, read-only catalogue review packets; never activate tasks or execute Lean."""

import argparse
import hashlib
import json
from pathlib import Path

import research_catalogue
import upstream_review

SCHEMA = 1
MAX_REVIEW_BYTES = 65536
TRAINING_GATES = (
    "statement_equivalence",
    "known_result_classification",
    "fixture_compilation_evidence",
    "dependency_and_axiom_review",
    "source_rights",
)
UPSTREAM_GATES = (
    "current_mathematical_status",
    "statement_equivalence",
    "explicit_answer_and_no_admitted_target",
    "dependency_and_axiom_review",
    "isolated_compilation_evidence",
    "source_rights",
)


def fingerprint(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def text_hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def packet(record, gates):
    subject = {
        "schema": SCHEMA,
        "record": record,
        "required_gates": list(gates),
        "toolchain": upstream_review.TOOLCHAIN,
        "mathlib_revision": upstream_review.MATHLIB,
    }
    return {
        **subject,
        "packet_sha256": fingerprint(subject),
        "eligible_for_assignment": False,
        "independent_review_complete": False,
        "activation_authorized": False,
    }


def packets():
    """Bind the reviewed record to its exact current repository metadata and bytes."""
    result = []
    for item in research_catalogue.load().values():
        if item["stage"] != "candidate":
            continue
        record = {
            "id": item["id"],
            "stage": "candidate",
            "title": item["title"],
            "pool": item["pool"],
            "statement": item["statement"],
            "statement_sha256": text_hash(item["statement"]),
            "reference_proof_sha256": text_hash(item["reference_proof"]),
            "catalogue_record_sha256": fingerprint(item),
        }
        result.append(packet(record, TRAINING_GATES))
    for item in upstream_review.public_records():
        record = {
            **item,
            "stage": "quarantined",
            "source_license_sha256": upstream_review.load()["license"]["sha256"],
        }
        result.append(packet(record, UPSTREAM_GATES))
    return result


def template(item):
    return {
        "schema": SCHEMA,
        "packet_sha256": item["packet_sha256"],
        "reviewer": "",
        "checks": {
            gate: {"decision": "pending", "evidence": ""} for gate in item["required_gates"]
        },
    }


def validate_review(review, item):
    """Validate a self-declared review record, not its truth or reviewer identity."""
    if not isinstance(review, dict):
        raise ValueError("Review must be an object")
    if set(review) != {"schema", "packet_sha256", "reviewer", "checks"}:
        raise ValueError("Unexpected review fields")
    if type(review["schema"]) is not int or review["schema"] != SCHEMA:
        raise ValueError("Unsupported review schema")
    if review["packet_sha256"] != item["packet_sha256"]:
        raise ValueError("Review is stale or for a different packet")
    reviewer = review["reviewer"]
    if not isinstance(reviewer, str) or len(reviewer.strip()) not in range(1, 121):
        raise ValueError("A reviewer identifier is required")
    checks = review["checks"]
    if not isinstance(checks, dict) or set(checks) != set(item["required_gates"]):
        raise ValueError("Review must cover every required gate exactly")
    complete = True
    for check in checks.values():
        if not isinstance(check, dict) or set(check) != {"decision", "evidence"}:
            raise ValueError("Unexpected check fields")
        decision = check["decision"]
        evidence = check["evidence"]
        if decision not in ("pending", "pass", "fail"):
            raise ValueError("Unsupported gate decision")
        if not isinstance(evidence, str) or len(evidence) > 2000:
            raise ValueError("Invalid evidence reference")
        if decision != "pending" and not evidence.strip():
            raise ValueError("A decision requires evidence")
        complete = complete and decision == "pass"
    return {
        "packet_sha256": item["packet_sha256"],
        "all_checks_marked_pass": complete,
        "reviewer_identity_verified": False,
        "evidence_independently_verified": False,
        "activation_authorized": False,
        "eligible_for_assignment": False,
    }


def read_review(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_REVIEW_BYTES + 1)
    if len(raw) > MAX_REVIEW_BYTES:
        raise ValueError("Review exceeds byte limit")
    return json.loads(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("list", "template", "check"))
    parser.add_argument("--id")
    parser.add_argument("--review", type=Path)
    args = parser.parse_args()
    entries = packets()
    if args.mode == "list":
        if args.id or args.review:
            parser.error("list takes no ID or review file")
        result = entries
    else:
        item = next((entry for entry in entries if entry["record"]["id"] == args.id), None)
        if item is None:
            parser.error("Select an existing inactive candidate or quarantined source")
        if args.mode == "template":
            if args.review:
                parser.error("template does not accept a review file")
            result = template(item)
        else:
            if args.review is None:
                parser.error("check requires --review")
            try:
                result = validate_review(read_review(args.review), item)
            except (ValueError, OSError) as error:
                parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
