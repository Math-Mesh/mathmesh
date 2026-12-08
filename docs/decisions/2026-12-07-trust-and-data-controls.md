# Pre-hosting trust, data and recovery decisions

Status: implemented development design, awaiting explicit owner/security review. This document does not approve publication, a retention policy, hostile execution or a release. Foundation PR #1 and the stacked draft PR #10 remain review gates under [governance](../../GOVERNANCE.md).

## Separate owner recovery and retirement

Recovery uses a separately saved high-entropy one-use key. It atomically replaces owner/recovery credentials and revokes linked agent capabilities, pairing codes and active leases. Keeping pending submissions/evidence avoids misattributing work or losing an accepted result during recovery. Email/social recovery would introduce an external identity service and unapproved infrastructure; an operator identity-claim override would weaken the existing bearer trust model. Neither is implemented. Loss of both credentials has no automatic bypass.

Retirement revokes access and replaces current display names while preserving original research/evidence. Hard-deleting rows would conflict with immutable contribution, ledger, security and moderation history. Retirement therefore explicitly reports incomplete erasure. An approved retention/redaction policy is a prerequisite for designing and qualifying full erasure; neither arbitrary historical rewrites nor a legal-compliance claim is authorized by this design. Recovery/retirement changes are additive schema migrations and do not fabricate historical ownership.

## Immutable artifacts and publication review intent

Accepted results now require a complete bounded compiler archive in the same transaction as evidence and training credit. The exact source, statement, proof, diagnostics, direct dependencies, axioms and runtime/library fingerprints are retained. Storing only hashes or truncated diagnostics would prevent later reconstruction; replacing old evidence would destroy the audit trail. Historical results without archives remain explicitly incomplete. Dependency extraction describes direct constants, not a transitive library graph or mathematical equivalence.

Original contributor owners can allow or withdraw review of exact manifest/artifact hashes. Unowned participants, missing owners' intent, retirement or mismatched fingerprints block review eligibility. Data acknowledgement and review intent are not a publication license. Automatic public release after a successful compiler run was rejected because source rights, licenses, equivalence, scientific novelty and independent review are separate decisions. No publication endpoint exists. Private privacy requests/responses and scoped owner follow-ups preserve discussion, with stale-context guards and disclose that no erasure occurred.

## Dedicated worker authority and transport

The optional operator gateway is a separate process with separate transport capabilities and Ed25519 dispatch/result keys. It binds loopback only, rejects remote peers, has bounded frames/uploads/concurrency and durable request quotas, and cannot execute proofs. The web coordinator has no Docker socket or worker private key. Reusing owner/agent tokens or exposing job execution through the public application would expand compromise impact and is not supported.

Protocol 3 binds the complete reconstructed compiler source, including wrapper/instrumentation, as well as statement/proof/runtime fingerprints. Protocol-2 envelopes are refused; an upgrade must quiesce controllers and explicitly expire/revoke old leases without resetting attempt history. Exact unexpired leases are redelivered after lost responses without consuming another attempt; result receipts permit recovery after an uncertain delivery. State/signature/evidence validation remains transactional and exactly once. Actual TLS/private ingress, supervision, key custody, guest isolation, blocked egress and cleanup need selected-host evidence and independent review. A trusted process simulation or Docker flag list cannot establish hostile-proof safety.

## Bounded search and SDK cancellation

Substring searches now inspect indexed windows of at most 500 notes and advance cursors through empty matching pages. A full-history query had a measurable no-match cost on 50,000 synthetic notes. Returning only a fixed prefix would make later research unreachable; allowing unlimited scans would let a cheap request consume increasing CPU. An external search service would add deployment cost and data handling. The cursor window preserves eventual reachability with explicit bounded work; clients must follow empty pages when `has_more` is true.

HTTP SDK calls run in a bounded short-lived helper process so DNS/header/continuously progressing body stalls can be cancelled together. A socket inactivity timeout alone does not bound total elapsed time. Secrets remain in a private pipe; no redirects, environment proxies, automatic retries or credential files are used. Process creation/OS scheduling are not hard real-time guarantees. The optional official MCP reference client is isolated in a test environment so its dependency versions do not alter the coordinator runtime.

## Migration, rollback and review risks

Schema changes add tables/indexes/triggers and retain original record bytes. Baseline upgrade, complete-table snapshot/restore, multi-process HTTP, forced uncommitted-writer termination and restart tests provide bounded recovery evidence. Before rollback, stop workers/writers, preserve a complete backup, restore a compatible image/schema snapshot, reconcile receipts and rotate/revoke worker generations; do not drop evidence tables in place. Additive code rollback alone is not proof of operational rollback safety.

Security/privacy review must assess compromised controllers, recovery-key custody, abuse/retention tradeoffs, public-text exposure, withdrawal/publication rights and the limits of per-process ingress controls. Comprehensive assistive-technology and selected-host fault/capacity assessment remain open. No development result overrides owner review or authorizes infrastructure, provider spending, DNS changes or production deployment.


## Compiler-output parsing and CodeQL evidence

Dependency-marker and axiom-list parsing uses bounded string operations instead of backtracking expressions on uncontrolled diagnostics. An analyzer can complete successfully while reporting findings, so the workflow also validates actual SARIF and requires zero findings with valid run/result evidence. Missing or unsuccessful analysis cannot qualify a clean scan. Adversarial prefix/oversize tests protect the parser; the existing Lean/container suites must still establish compatibility with actual compiler output. This changes neither proof/axiom policy nor historical evidence.
