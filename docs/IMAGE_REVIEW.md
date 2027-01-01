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

## Bulk advisory comparison in CI

Both container jobs now run [the offline comparison for CI](../scripts/triage_ci.py) after Grype. The [runner](../scripts/scan_ci.sh) collects the [Canonical OSV archive](https://security-metadata.canonical.com/osv/), [CISA KEV mirror](https://github.com/cisagov/kev-data) and Ubuntu indexes for the three Noble pockets above. All requests use public feed addresses and public index hashes. No request contains a finding, package identity or image ID. The private report stays in a restricted temporary directory on the disposable runner. The exit trap removes that directory on normal completion or command failure. There is no report upload.

Read the two JSON lines from the **same job**. Match the image ID and both inventory hashes in `Image evidence` and `Advisory evidence`. Keep the OSV and KEV hashes, catalog date and signed release hashes with the job URL. The archive signer check applies only to Ubuntu package indexes. OSV and KEV use HTTPS and snapshot hashes. Verify their freshness and provenance independently for release. KEV dates older than 30 days and mutable index dates older than seven days fail this comparison. These are stale-input checks for CI, separate from release policy.

Each view reports distinct CVE counts for KEV membership and Ubuntu priority. A zero KEV count means no catalog match in that snapshot. Each package-advisory match also has one of four outcomes under [Canonical's OSV semantics](https://documentation.ubuntu.com/security/security-updates/osv/).

| Outcome | Review action |
| --- | --- |
| `open` | Canonical lists the Noble source with no fixed event. Check vendor status, reachability, remediation and isolation privately. |
| `binary_fix_matches` | The record lists a fix and the exact installed binary version. Confirm the notice and source mapping independently. |
| `compare_fix` | A fixed event exists. Check binary availability and Debian version ordering before making a decision. |
| `manual` | Missing, withdrawn, ambiguous or unsupported evidence. Investigate privately. Absence from OSV cannot establish that a package is unaffected. |

Start with any KEV match, critical or high priority, and missing or ambiguous evidence. Revisit all remaining rows, including older layers. Feed or integrity failures stop the job. A successful comparison never removes Grype findings, approves an exception or changes the separate clean-image requirement. Use the private process above for individual dispositions. Before release repeat on the immutable candidate, record exposure and mitigation evidence, and obtain independent review.

The CI reader uses the Linux `xz` index to check the declared size before reading the tar stream. The Ubuntu archive contains many unrelated public records. The process accepts at most 64 GiB expanded in sequence, 500,000 entries, 16 MiB per selected record and 64 MiB of selected JSON in total. It has a 1 GiB address-space limit and a 180-second CPU soft limit. A limit failure requires investigation. The archive is never extracted to disk.

### Security notices and severity

For each exact binary version match, CI reads related Ubuntu Security Notices from the same [OSV feed](https://documentation.ubuntu.com/security/security-updates/osv/) in a second bounded pass. It checks that the notice links back to the CVE, both records are active, and both specify the same Noble source, fixed source version and exact installed binary name and version. The `notice_corroborated_matches` count is a subset of `binary_fix_matches`. Both records are from Canonical. This checks consistency within one vendor's data. It does not independently attest the image or clear a finding.

The [priority helper](../scripts/advisory_priority.py) groups distinct IDs by the highest supported CVSS v3 base score in Canonical's OSV record, using the [FIRST base equations and rounding](https://www.first.org/cvss/v3.1/specification-document). Missing, withdrawn, malformed and unsupported vectors count as unknown. `pending_cvss_v3_ids` includes an ID whenever at least one package match in that view lacks notice corroboration. An ID can have more than one affected binary. The score describes general severity. Ubuntu priority, CISA catalog membership and actual reachability in the configured service answer different questions. Keep all four considerations separate in the private review.

Prioritize known exploitation, Critical and High base scores and missing evidence for investigation. Retain a private disposition per package, version and view with the affected component, usage, mitigation, vendor source, review date, accountable reviewer and next check. Do not infer reachability from severity or treat a missing patch as permission to release.

### Runtime observations and available upgrades

The [runtime package check](../scripts/runtime_packages.py) runs only on the disposable CI machines. It uses the exact image ID for each scan. A separate no-network, read-only container lists installed Debian packages, versions and file ownership. The web check verifies the running Compose service's image ID before reading executable mappings from PID 1 after the synthetic restart exercise. The worker check observes the dynamic loader while Lean imports Mathlib and checks the built-in natural number type in a fixed local fixture. It accepts no submitted code. No report, memory map, environment, participant data or package list is uploaded.

For the runtime view, CI counts distinct pending advisory IDs by CVSS band for each of two overlapping groups.

- `pending_ids_with_observed_package` means a package at the exact installed version owned at least one observed path. Review those packages first alongside known exploitation, high scores and missing vendor information. A package can contain multiple libraries. This sample cannot establish which functions ran. It misses later loads, code linked into other binaries and interpreted source.
- `pending_ids_with_newer_binary` means at least one signed Noble main index includes a newer version of the binary according to Debian version ordering. Verify availability for the selected machine and check the security notice before scheduling an update. A newer package may leave the advisory unresolved.

A missing or ambiguous signed mapping is counted separately. The sample must match the expected image and include a uniquely mapped C runtime. A scanned pending package version that differs from the installed package stops the check. Unowned paths stay visible as a count. No absence of evidence, package match or version comparison can dismiss a finding. Earlier layers still require separate review. Keep the deployment blocked until independent review of the exact release candidate.
