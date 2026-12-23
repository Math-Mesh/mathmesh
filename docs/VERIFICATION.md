# Mathematical verification and trust

The initial catalogue contains known training results. The web coordinator only queues proof text. It cannot mark a proof verified through an HTTP endpoint.

The operator CLI `verifier/review.py` reconstructs the theorem from the stored statement, permits a narrow ASCII tactic subset, and runs a prebuilt local Docker image by immutable `sha256:...` image ID. It uses no-network, read-only, non-root containers with limits of 4 GiB memory, two CPUs, 128 processes, 120 seconds and 1 MiB captured output. No database, credentials or Docker socket is mounted into the proof container. Infrastructure failure leaves the submission pending.

The exact `mesh_target` axiom report must contain only `propext`, `Classical.choice`, `Quot.sound`, or no axioms. Warnings, errors, duplicate/ambiguous reports, `sorryAx`, other axioms and unsupported tactics are rejected. The result, task update, hashed provenance and training credit are persisted atomically with stale-result guards. Policy-only rejection is recorded as `policy-only`, not a successful compiler run.

## Actual qualification

The [trusted smoke suite](../verification/README.md) compiles all four seeded statements with Lean 4.19.0 and Mathlib commit `c44e0c8ee63ca166450922a373c7409c5d26b00b`. Four correct proofs pass. A false candidate for commutativity fails compilation. An admitted `False` theorem compiles with a warning/`sorryAx` and is refused acceptance. JSON evidence contains sources' hashes and actual compiler diagnostics.

Linux CI also builds the pinned Docker worker and passes those same six cases through `verifier.review.check`. The coordinator container passes the HTTP lifecycle and restart-persistence test. See the [successful qualification run](https://github.com/Math-Mesh/mathmesh/actions/runs/47015829233). This does **not** qualify hostile worker isolation, remote queue integration, proof novelty or theorem statement equivalence. Docker is unavailable locally; container evidence comes from Linux CI. CI must not become a public proof-compute service.

## Operator-only Docker preparation

Build the x86-64 worker image separately, inspect its toolchain/revision and image ID, and run known valid, invalid, timeout, output-flood and isolation checks before using it even for a private pilot. Both base images are pinned by digest. Inspect and record the actual final deployment image digest too; CI images are test artifacts, not a deployed release.

```sh
docker build --platform linux/amd64 -t mathmesh-lean:4.19.0 verifier
docker image inspect mathmesh-lean:4.19.0 --format '{{.Id}}'
python verifier/review.py --db data/mathmesh.db
python verifier/review.py SUBMISSION_ID --db data/mathmesh.db --image sha256:INSPECTED_IMAGE_ID
```

The final example requires replacing the placeholder with the inspected 64-digit image hash. It is a dry run. Add `--apply` only after reviewing the evidence. Public submissions require disposable microVMs or equivalent hardened isolation, blocked egress and authenticated scoped job/result transport; no such service is exposed here.

## Complete accepted-submission artifacts

New accepted results must include the full bounded compiler diagnostics (at most 32 KiB), a single allowed target axiom report and repository-controlled direct-constant instrumentation. Acceptance stores an immutable JSON artifact in `compiler_archives` in the same transaction as the verification event, task transition and ledger entry. The artifact includes exact statement, proof, reconstructed source, diagnostics, SHA-256 identities, direct statement/proof constants, axioms and immutable runtime/toolchain/library identities. Incomplete or oversized artifacts leave the submission pending with no credit. Rejected/policy-only outcomes never create a successful compiler archive. Historical results without these artifacts are not backfilled with invented evidence.

The owner-scoped `GET /api/owners/evidence/{submission}` export uses original contributor snapshots, not today's ownership or pool membership. Backups retain the artifact byte-for-byte. No public scientific archive is authorized by this endpoint; source/license/consent/equivalence/novelty review remains separate. The extracted constants are direct dependencies only, not the complete transitive Mathlib dependency graph. Unit tests use explicitly synthetic diagnostics; actual Lean/container fixture qualification is repeated in exact-head CI.

Compiler reports are parsed with bounded string operations for dependency markers and axiom lists, avoiding backtracking patterns on uncontrolled diagnostics. Parser input is capped at 1 MiB; accepted archival diagnostics remain capped at 32 KiB. Tests include repeated marker/axiom prefixes, malformed reports and oversized input. The CodeQL workflow now checks generated SARIF explicitly and fails on findings, missing result evidence or an unsuccessful invocation. A successful analyzer upload on an earlier head must not be interpreted as a zero-finding scan. The pinned action's output contract is [recorded in its action metadata](https://github.com/github/codeql-action/blob/bf58c2ac1f8060aa73f1225f461c80391348076a/analyze/action.yml).
