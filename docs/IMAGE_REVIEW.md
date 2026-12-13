# Container vulnerability review

The private coordinator and trusted worker jobs build Linux amd64 images. Each job scans the local Docker image after its existing lifecycle or Lean fixture checks. The tests use synthetic data and reviewed examples. Images are never pushed to a registry by these jobs.

## How to interpret a job

The [runner](../scripts/scan_ci.sh) checks the Grype release archive against its pinned SHA-256 before extraction. The [scan script](../scripts/scan_image.py) requests a database update, checks the build timestamp and disables automatic updates between passes. It rejects malformed evidence, missing distribution data, ignored matches, mismatched image IDs and empty layer lists.

Each image has two overlapping views. The `squashed` view checks the filesystem available in the running container. The `all-layers` view also sees content deleted or replaced in subsequent layers of the final image. A multi-stage build's discarded builder is outside that final layer history. Never sum these views or subtract their totals to infer how many packages are exploitable.

The job prints an `Image evidence` JSON record. Counts describe package and advisory matches. The same advisory can affect several packages. A listed fix can require a different upstream release or distribution. A scanner finding still needs applicability review. The raw report checksum identifies the individual run. The inventory checksum covers sorted normalized matching records and supports comparison between runs.

## Review a candidate privately

Use an authorized isolated Linux host with Docker and the verified scanner. Select the image used for qualification by its complete local ID. Do not take an image reference, executable path or certificate from submitted research.

```sh
umask 077
python3 scripts/scan_image.py "$image_id" --scanner "$verified_grype" \
  --private-report "$private_directory/findings.json" --require-clean
```

Choose a new output file. It contains normalized findings for both views. Keep it outside the repository in a private operator directory. Follow [security reporting](../SECURITY.md) for triage. Rebuild with reviewed updates and repeat all tests and scans. Changing a scanner exclusion to pass a release check is not a remediation.

## Release boundary

CI requires completed scans. Findings produce a review flag even when CI passes. The separate `--require-clean` check exits unsuccessfully on any unresolved match in either view after writing private evidence. No exception or release approval is automatic. Preserve the reviewed digest, source commit, database timestamp, match counts, remediation record and operator review for each candidate.

This workflow evaluates known vulnerabilities in catalogued software. It cannot establish exploitability, discover every embedded dependency, prove proof-worker isolation or qualify an external host. A registry release requires independent review and rescanning of the selected immutable artifact.

## Build changes and limits

The coordinator uses distribution-maintained Python 3.12 on the same pinned Ubuntu 24.04 family as the worker. The builder creates a separate virtual environment, installs the hash-locked wheels and removes the installer before copying the environment into the runtime. The runtime check still requires an exact match to the application lock. Verify Python, SQLite and TLS behavior after any base change. Distribution advisories and version backports can differ between distributions. Compare package identities and vendor status before concluding an individual advisory was fixed.

The Lean builder retrieves the pinned toolchain and Mathlib, then resolves the library search path. The final image uses that path with the pinned Lean binary directly. Git, curl and the package bootstrap tools stay in the discarded builder. The reviewed fixtures must still pass inside the resulting container. Scanning the final image cannot validate the build service or make it suitable for hostile input.

For a release candidate, build with a fresh package index and disable cached upgrade steps. The OS repositories can change even when the base digest and Git tree do not. Preserve the exact image and scan it again by digest. If a change breaks the coordinator or trusted proof tests, keep the service offline and return to a reviewed compatible artifact only after rechecking its current findings.
