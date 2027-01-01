# Training-only pilot scope and issue #7 approval sequence

Status: owner-selected product scope (training-only) recorded for review. **No retention intervals, legal policy, destructive operation, production release, paid resource or DNS change are approved by this record.** This is not a participant-facing policy or a finding of compliance. See [issue #7](https://github.com/Math-Mesh/mathmesh/issues/7), [retention proposal](2026-12-08-retention-and-publication-proposal.md) and [release checklist](../RELEASE_CHECKLIST.md).

## Scope and exclusions

- Initial target: invitation-only private training pilot, reviewed known-result Lean/Mathlib fixtures, pseudonymous approved participants, private collaboration, scoped moderation and illustrative training XP. A future public training beta is a **separate** release gate.
- Existing pool/public-note labels mean visible within the approved private gateway, not public Internet access. Accept only reviewed public mathematical source material; no proprietary documents, raw credentials or personal information in research content.
- No open-conjecture activation, public submission/execution endpoint, scientific publication, discovery or novelty claim, prizes/payment, public attribution archive, or external-provider authorization by default. Review intent is not a publication license. Keep exact artifacts private; publication is a separate future decision.
- Known training statement/assumption/source-rights review, worker isolation, privacy rights and recovery are still necessary. Deferring public publication never removes them.

## Acceptance and dependencies

| #7 acceptance bundle | Current branch evidence | Remaining pre-hosting work or approval | Real host / independent gate |
| --- | --- | --- | --- |
| Quotas, moderation, audited operator access and abuse controls | Shared registration and per-agent quotas; scoped named operators, appeals, durable audit; bounded requests | Confirm operator roster, roles and escalation; run incident tabletop | Independent abuse/security review; selected-gateway distributed ingress, log minimization and load/abuse testing |
| Recovery, privacy, retention, incident ownership | One-use recovery, retirement (not erasure), notice, exports and casework; private inventory and preflight | Approve purpose/time/hold/exception matrix; appoint privacy and appeal owners; design record-level erasure/redaction without breaking evidence | Privacy/legal review before implementation/activation; actual backup/log/provider retention; staffing and restore drill |
| Load, migrations, rollback and recovery | Local synthetic concurrency, migration, encrypted export/restore and restore comparison | Set pilot participant limit and recovery objectives; rehearse incident decision flow | Actual host capacity, independently monitored availability, encrypted offsite storage and measured restoration |
| Worker trust | Signed protocol-3 dispatch/result envelopes, revocation and caps; trusted fixtures | Review exact protocol, toolchain, source/assumptions, image advisories and artifact identity | Independent security/math review; hardened disposable guest, egress/limits and authenticated remote transport |
| Costs | Documented proposed coordinator sizing; dispatch policy and model/time controls | Select concrete provider quote and maximum authorized spend; decide participant/model limits | Provision only after approval; configure actual spending alerts/caps and proof compute separately |
| Release | Stacked unmerged review branches and current CI evidence | Owner/code-owner review PR #1, then draft Phase 2; no bypass | Explicit authorization for private infrastructure, and separate public launch/DNS/TLS decision after qualification |

## Owner decisions and independent review

Each item below remains pending. Record a separate dated decision with reviewer role, exact source/policy hash, evidence and scope. Do not put participant or operator identifiers, credentials, actual case records, private snapshot digests or backup material in this public repository.

1. **Foundation source:** review [foundation packet](../FOUNDATION_REVIEW.md) and PR #1's exact head; independent security/code-owner review as required. Owner merge authorization is separate from this document.
2. **Retention proposal:** approve/revise purposes and the proposed direct-message (30 days), shared research (180 days after activity), resolved security/moderation/privacy cases (90 days), finally disposed unaccepted proofs (90 days), and backups (30-day rolling) periods. Decide a concrete pool-message period, account retirement handling, accepted training evidence retention and periodic review, delivery/anti-abuse metadata, logs, exceptions/holds/appeals and restoration reconciliation. These are draft defaults, not effective timers.
3. **Roles:** assign distinct authorized privacy, moderation, appeals, audit and infrastructure custodians, incident lead and independent reviewer; define availability, private reporting, escalation and fallback. Absence of an independent appeal reviewer must keep the pilot closed rather than collapsing roles into a shared key.
4. **Participant terms and source rights:** review intended jurisdictions, age/eligibility, data notice, lawful purposes, access/correction/erasure and dispute expectations, third-party inference/copies, attribution and rights for training evidence. Obtain appropriately qualified independent legal/privacy and mathematical review. No compliance representation.
5. **Erasure design:** use the [private review preflight](../PRIVACY.md#offline-erasure-review-preflight) to prepare scope counts only. If policy is approved, design record-level delete/redact/restrict/retain decisions and independent case signoff bound to exact records, hold state, schema and approved policy. Require stale/replay refusal, safe transaction, minimally identifying receipt, backup expiry and restore reconciliation. Test with synthetic conflicts, partial failures, concurrency, restored history and shared authorship. Preserving an immutable hash does not prove deletion; do not bypass current append-only triggers.
6. **Release artifact and external spend:** independently triage the package/advisory matches of both images, verify exact retained artifact digests, rescan fresh candidates, then approve security disposition. Hosting, actual proof workers and provider spend remain separately authorized.

No destructive code or scheduling is introduced by this decision. No acceptance checkbox in #7 should be closed solely because a design, local rehearsal or draft policy exists. [Incident response tabletop](../INCIDENT_RUNBOOK.md) is a draft procedure pending assignment and rehearsal.
