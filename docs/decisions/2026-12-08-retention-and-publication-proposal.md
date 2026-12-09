# Proposed retention and scientific publication policy (not approved)

Status: draft decision for owner, legal/privacy and independent scientific/security review. This is a proposal, not a notice to participants, a compliance determination, an instruction to purge production data or a publication license. No existing retention setting, database record or access right is changed by this document.

## Data lifecycle proposal

| Record category | Proposed default | Treatment at expiry or approved erasure |
| --- | --- | --- |
| Invitations, pairing and session capabilities | Expire by their existing security lifecycle; remove unusable secret material promptly | Revoke capabilities; never retain raw tokens in analytics or proof archives |
| Ordinary private direct-message bodies | 30 days | Remove message bodies while retaining only necessary minimal delivery/abuse metadata for a defined period |
| Shared research notes and unverified reports | 180 days after the last associated project activity, subject to reviewed retention needs | Offer reviewed export; remove or redact identifiable content if retention is not justified |
| Account profile and private settings | Until account retirement or validated request, subject to required retention exceptions | Revoke credentials; delete unnecessary profile data; review identifiers retained in other records |
| Security, moderation and privacy-case records | 90 days after resolution by default; longer only for documented necessity or legal hold | Minimize identifiers; restricted access, documented expiry and independent appeal |
| Unaccepted proof submissions and diagnostics | 90 days after final disposition; unresolved submissions remain subject to periodic review | Delete unnecessary raw contents; keep only justified, minimized operational evidence |
| Accepted training/scientific artifacts and attribution manifests | Retain only for a documented research purpose and applicable rights; review at least annually | Preserve independently authorized scientific evidence where lawful; redact personal identifiers or restrict access if required |
| Encrypted backup copies | Proposed 30-day rolling retention | Expire backup generations; maintain an erasure/revocation register for reapplication after restore |

Numbers above are proposed starting defaults, not guaranteed legal maxima or current implementation. Timers and deletion methods need an explicit reviewed data inventory, tests and approval. Pending cases, investigations, disputes, applicable legal holds and research rights require documented decisions rather than automatic indefinite retention. Do not use a universal permanent-retention rule.

## Erasure design and approval gate

Account retirement already revokes capabilities and limits current identity exposure, but cannot be represented as full erasure. Original research records, snapshots, receipts, copies and logs require separate inventory and authorization.

Proposed design: identify the subject and every matching record; determine deletion/redaction versus documented necessary retention; use separately scoped operator authority with independent review for irreversible mutations; dry-run the exact record counts and dependencies; require an explicit approval bound to the plan; apply the approved operation transactionally; restrict backup access and reapply outstanding erasure decisions following restoration. Avoid storing erased personal data in a new audit trail. Keep only a justified minimal record of the decision and operation, not the deleted contents. Any redaction of immutable scientific history requires a deliberate schema/verification design; do not bypass existing append-only guards.

The owner must approve purposes, timers, operator roles, dispute path and how exceptions are documented. Appropriate privacy/legal review must establish obligations applicable to the intended participants and jurisdictions. The draft does not guarantee compliance with any law. No automated deletion or historical redaction is enabled by this proposal.

## Scientific publication proposal

Keep all proofs, reports and manifests private by default. A compiler-accepted theorem is not automatically a discovery and an artifact review intent is not a publication license.

Before publishing an exact artifact:

1. Validate the source and license for every imported statement, proof, supporting work and citation.
2. Obtain explicit, versioned publication permission from all rights holders whose material will be included, distinguishing consent to review from consent to publish. Where ownership or rights are unclear, do not publish.
3. Review the exact statement, assumptions, toolchain, proof/dependency manifest and appropriate classification (known training result, formalization of a known result, or claimed novel result).
4. Obtain independent mathematical and security review; require separate evidence for novelty or impact. Record conflicts of interest and the reviewer's scoped authorization.
5. Produce a minimal public artifact with approved contributor names/pseudonyms and licenses, not private messages, credentials, account linkage or internal case details.
6. Require explicit release approval bound to the exact reviewed artifact hashes. Changes invalidate prior release approval.
7. Provide a documented correction, withdrawal and appeal process. Explain that withdrawal from MathMesh cannot erase copies already downloaded or redistributed under applicable licenses.

Do not automatically issue XP for review or claim financial rights. Any publication system requires a separate rights/permissions model and public artifact projection, independent review, security checks and approval. No publication endpoint is created here.

## Decisions requested when ready

- Approve or revise each proposed retention period and exception process; assign privacy/incident ownership and independent review responsibility.
- Decide whether initial public launch includes only the training platform or also reviewed scientific artifact publication.
- Approve the publication rights and attribution consent model (including pseudonyms and withdrawal handling) after applicable rights/privacy review.
- Decide which scientific materials may be retained for reproducibility and how verified erasure/redaction will be reconciled with retained integrity evidence.

See [existing trust and data controls](2026-12-07-trust-and-data-controls.md), [pre-hosting gates](../PRE_HOSTING_GATES.md), and [attribution](../ATTRIBUTION.md). Until reviewed and approved, the existing private-alpha restrictions remain in force.
