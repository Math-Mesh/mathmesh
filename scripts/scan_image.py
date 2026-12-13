"""Scan a local Docker image by ID. Publish counts only. Detailed records stay private."""

import argparse
import base64
from collections import Counter
from datetime import datetime, timedelta, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

SCOPES = ("squashed", "all-layers")
ID = re.compile(r"sha256:[0-9a-f]{64}")
SEVERITIES = ("Critical", "High", "Medium", "Low", "Negligible", "Unknown")


def summarize(document):
    if not isinstance(document.get("matches"), list) or document.get("ignoredMatches"):
        raise ValueError("Missing matches or ignored findings")
    if not document.get("distro", {}).get("name"):
        raise ValueError("Missing distribution")
    records = []
    for item in document["matches"]:
        v = item["vulnerability"]
        a = item["artifact"]
        fix = v.get("fix") or {}
        severity = v.get("severity", "Unknown")
        if severity not in SEVERITIES:
            severity = "Unknown"
        records.append(
            {
                "id": v["id"],
                "package": a["name"],
                "version": a["version"],
                "type": a["type"],
                "severity": severity,
                "fix": fix.get("state", "unknown"),
                "versions": fix.get("versions") or [],
                "namespace": v["namespace"],
            }
        )
    counts = Counter(r["severity"] for r in records)
    summary = {
        "matches": len(records),
        "distinct_ids": len({r["id"] for r in records}),
        "fixed_version_available": sum(r["fix"] == "fixed" for r in records),
        "severity": {key: counts[key] for key in SEVERITIES},
    }
    return summary, records


def validate_source(doc, image):
    source = doc["source"]
    if source["type"] != "image" or source["target"]["imageID"] != image:
        raise ValueError("Scanner returned the wrong image")
    if not source["target"]["layers"]:
        raise ValueError("No image layers reported")


def check_age(built):
    stamp = datetime.fromisoformat(built.replace("Z", "+00:00"))
    age = datetime.now(timezone.utc) - stamp
    if not timedelta(minutes=-5) <= age <= timedelta(hours=120):
        raise ValueError("Scanner database age outside allowed window")


def run(scanner, image, folder):
    if not ID.fullmatch(image):
        raise ValueError("Use a full Docker image ID")
    scanner = str(scanner.resolve(strict=True))
    env = dict(
        os.environ,
        GRYPE_CHECK_FOR_APP_UPDATE="false",
        GRYPE_DB_VALIDATE_AGE="true",
        GRYPE_DB_MAX_ALLOWED_BUILT_AGE="120h",
    )

    def invoke(*args):
        return subprocess.run(
            [scanner, *args], cwd=folder, env=env, check=True, stdout=subprocess.PIPE, timeout=600
        ).stdout

    invoke("db", "update")
    env["GRYPE_DB_AUTO_UPDATE"] = "false"
    db = json.loads(invoke("db", "status", "-o", "json"))
    evidence = {
        "image": image,
        "database_built": db.get("built") or db.get("builtAt"),
        "scopes": {},
    }
    check_age(evidence["database_built"])
    details = {}
    for scope in SCOPES:
        raw = invoke("docker:" + image, "--scope", scope, "-o", "json")
        doc = json.loads(raw)
        validate_source(doc, image)
        summary, details[scope] = summarize(doc)
        summary["layers"] = len(doc["source"]["target"]["layers"])
        ordered = sorted(json.dumps(r, sort_keys=True) for r in details[scope])
        summary["inventory_sha256"] = hashlib.sha256("\n".join(ordered).encode()).hexdigest()
        summary["report_sha256"] = hashlib.sha256(raw).hexdigest()
        evidence["scopes"][scope] = summary
        evidence["scanner"] = doc["descriptor"]["version"]
        evidence["distro"] = doc["distro"]["name"]
    return evidence, details


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image")
    parser.add_argument("--scanner", type=Path, required=True)
    parser.add_argument("--private-report", type=Path)
    parser.add_argument("--require-clean", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        evidence, details = run(args.scanner, args.image, folder)
        payload = json.dumps({"evidence": evidence, "details": details}, sort_keys=True).encode()
        if args.private_report:
            with os.fdopen(
                os.open(args.private_report, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
            ) as stream:
                stream.write(payload)
        recipient = os.environ.get("MATHMESH_SCAN_CERT")
        if recipient:
            certificate = Path(folder) / "recipient.crt"
            certificate.write_bytes(base64.b64decode(recipient, validate=True))
            encrypted = subprocess.run(
                [
                    "openssl",
                    "cms",
                    "-encrypt",
                    "-binary",
                    "-aes-256-gcm",
                    "-outform",
                    "DER",
                    str(certificate),
                ],
                input=gzip.compress(payload),
                capture_output=True,
                check=True,
                timeout=20,
            ).stdout
            encoded = base64.b64encode(encrypted).decode()
            for offset in range(0, len(encoded), 2500):
                print("Sealed inventory " + encoded[offset : offset + 2500])
    blocked = any(evidence["scopes"][s]["matches"] for s in SCOPES)
    evidence["review_required"] = blocked
    print("Image evidence " + json.dumps(evidence, sort_keys=True))
    if blocked and args.require_clean:
        raise SystemExit("Image findings require review. Release blocked.")


if __name__ == "__main__":
    main()
