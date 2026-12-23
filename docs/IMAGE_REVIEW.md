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

## Offline advisory comparison

An authorized reviewer can compare a private Grype report with dated vendor data using [review_advisories.py](../scripts/review_advisories.py). It supports Ubuntu 24.04 main packages on amd64. It performs no network requests. Work in an isolated private directory outside the repository.

1. Verify the scan image ID and both inventory hashes against the CI job for the intended artifact. Keep both views. A package retained in a lower layer may have a different version from the running filesystem.
2. Obtain the Ubuntu archive signing key independently and save the binary public keyring as `archive.gpg`. The tool requires the Ubuntu 2018 archive signer and a trusted local `gpgv`.
3. From the [Ubuntu archive](https://archive.ubuntu.com/ubuntu/dists/) collect `InRelease` and `main/binary-amd64/Packages.xz` for each of `noble`, `noble-updates` and `noble-security`. Save them as `<suite>-Release` and `<suite>.xz`. The tool checks the signed suite, signer, compressed length and SHA-256 before mapping binary names to sources. Use the index's by-hash URL if a mirror changes during download.
4. Save the [CISA catalog](https://www.cisa.gov/known-exploited-vulnerabilities-catalog) as `kev.json` and the [Canonical records](https://ubuntu.com/security/cves/about) as `CVE-YYYY-NNNN.json` using each complete ID. The Canonical endpoint is `https://ubuntu.com/security/cves/<ID>.json`. Use an approved feed mirror if queries could disclose private inventory. Check dates and provenance separately. These JSON snapshots are hashed, not authenticated by the Ubuntu archive signature.

```sh
umask 077
python3 scripts/review_advisories.py "$private_scan" "$input_directory" "$new_report"
```

An exact version match means that the installed string equals the vendor's released version. Confirm the binary version in the corresponding security notice. Any other version needs manual comparison, including potentially newer builds. An index match only establishes that a version appears in a supplied pocket. Canonical's unaffected assessment concerns a particular source and suite. Review ambiguous mappings, high CVSS scores, missing scores and known exploitation independently. No KEV entry does not rule out exploitation. Deferred, ignored and untriaged entries remain open. The tool never suppresses the original findings, changes an image or grants release approval.
