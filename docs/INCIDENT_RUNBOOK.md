# Private training pilot incident and escalation runbook (draft)

No active incident response service or named staffing is claimed. This document prepares the operation of [issue #7](https://github.com/Math-Mesh/mathmesh/issues/7) before hosting. It must be reviewed and rehearsed, and custodians must be assigned before any remote participation. Never include credentials, real messages, proof payloads, private identifiers or snapshots in the public issue tracker.

## Roles to authorize before a pilot

| Role | Responsibility | Assignment |
| --- | --- | --- |
| Pilot owner | Approve scope, resources, outage/reopen decisions | Pending confirmation |
| Incident lead and backup | Coordinate triage, containment, timeline and escalation | Pending |
| Infrastructure/key custodian | Private ingress, credential revocation, worker pause/cleanup, backups | Pending |
| Named moderation operator | Review content reports and handle reversible visibility | Pending |
| Independent appeals operator | Review disposition; separate person and credential from original decision | Pending |
| Named privacy operator | Private participant requests, hold assessment, documented response | Pending |
| Audit reviewer / independent security reviewer | Verify evidence, constraints and resumption recommendation | Pending |

Use one-scope named operator credentials and independent human roles as described in [operator access](MODERATION.md); do not use the single local-development administrator token for staffed operation. The privacy operator may review cases but cannot erase records. Distinct keys do not alone establish independence. Confirm an approved private contact channel, escalation fallback, availability expectations and ownership for applicable notification requirements with reviewed counsel; no SLA is set here.

## Triage and containment

1. Open a private incident record: time, affected exact source/release digest and scope, symptom, impact, current authority and who is coordinating. Preserve only necessary evidence with access controls. Keep participant case content private and secrets out of logs. Do not describe an unverified incident as resolved.
2. For unexpected access, disclosure, credential compromise, missing evidence, harmful execution, or inability to determine containment: close gateway participation, disable registration on every coordinator process (empty `MATHMESH_INVITE_TOKEN`, verified restart), stop external/provider participation and pause new proof dispatch using the [global scheduler allowance of zero](VERIFICATION_SCHEDULER.md#daily-dispatch-limits). Zero does not invalidate extant leases; revoke affected workers and stop their guests using the selected infrastructure's reviewed procedure. If authority or containment cannot be established, keep the service offline.
3. Revoke/rotate compromised credentials using their documented flows and verify rejection of stale tokens. Named operator configuration requires restart of all processes. Do not disclose recovery secrets, raw operator keys or proof-worker keys. Do not try to bypass lost owner identity or independent appeal requirements.
4. For privacy or moderation disputes, preserve affected records while the authorized reviewers determine holds/rights. Pause message expiration and other maintenance affecting them. Reversible visibility is not deletion. Do not run an `--apply` retention operation or rewrite immutable histories based on this draft. Escalate undecided/stale appeals and external holds separately.
5. For lost storage, corruption or suspected rollback: quiesce coordinator access and dispatch. Use [encrypted recovery and offline comparison](../deploy/RECOVERY.md) with separately trusted evidence. Recover to a clean isolated target, compare credential/retirement/expiration/appeal/budget/worker state against independent records and resolve differences before restoring access. Do not reconnect a restored old database automatically.
6. For suspected vulnerability report privately via [SECURITY.md](../SECURITY.md). Review notification and preservation obligations with the designated privacy/legal reviewer. Do not publish details or claim compliance based on the tabletop.

## Reopen criteria

- Incident cause/scope, affected version, containment and outstanding uncertainties documented; relevant independent reviewer consulted.
- Required mitigations, current exact-head tests, release image review, ingress and credential-revocation evidence checked. For recovery, compare current controls with independent evidence and record measured recovery objectives on actual infrastructure.
- Relevant privacy and moderation decisions/holds reconciled; no unapproved deletion. Affected participants informed through approved channels when required.
- Incident lead and authorized owner record explicit approval to reopen. Resume in stages with registration and new dispatch still paused until verified, scoped limits set and actual monitoring working. If any gate is not satisfied, keep affected service closed.

## Synthetic tabletop script

Run before provisioning using only disposable fixtures; repeat on the chosen isolated host before participants join. Record expected/observed behavior, exact source, blockers and assigned reviewer privately.

| Scenario | Expected evidence |
| --- | --- |
| Operator credential suspected exposed | Incident lead identifies custodian, rotation steps and restart verification; old key denied; independent appeal review remains separate. |
| Disputed direct message subject to proposed expiration | Existing preview protects unresolved reports/appeals; hold outside tool is escalated; no destructive execution. |
| Worker signs result after revocation / spending cap reached | New dispatch paused; outstanding leases handled explicitly; rejected stale result does not grant training credit; guest stopped separately. |
| Older snapshot would restore retired access or expired content | Offline comparison flags differences; no automatic registration, maintenance or dispatch resumption. |
| Unknown retention or disclosure obligation | Escalation to independent privacy/legal reviewer; no invented authorization or closure. |
| Unexpected public gateway access | All participation shut; selected firewall, proxy, TLS and logs checked in real deployment; no DNS change by this exercise. |

The current tests cover individual application safeguards, not an actual staffed response or external gateway. No exercise is marked as performed by this document.
