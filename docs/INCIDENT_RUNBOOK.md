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

## Automated rehearsal

From a reviewed checkout with the development dependencies installed, run the following command.

```sh
python -I scripts/qualify_incident.py
```

The rehearsal accepts no arguments. It runs two fresh coordinator processes in sequence, creates a temporary database and synthetic credentials, and ignores inherited MathMesh settings. The application tests use an in-process HTTP client. No port is opened, participant database is selected, model is called or proof is executed. The [regression tests](../tests/test_incident_drill.py) repeat the exercise and check that a supplied external target is refused.

1. The first process registers synthetic participants, sends a direct message, submits a training fixture, leases a job and takes a backup. It sets the global dispatch allowance to zero and verifies that the existing lease survives. It then disables the worker, checks that a late signed result is refused, records a message dispute and retires the sender.
2. The second process starts with registration disabled and a replacement moderation key. It verifies refusal of the previous key and an unexpected Host, checks moderation and appeals access separately, and previews the disputed message without applying expiration. The job must be expired, the submission pending and the credit ledger empty.
3. The parent runs the [offline comparison](../deploy/RECOVERY.md#review-signals). The older backup must flag missing protections, including the disputed message hold and the worker lease. A separate current copy must match. Neither comparison may authorize resumption.

Exit zero and a JSON report confirm that these synthetic checks passed. A nonzero exit requires investigation before relying on the exercise. The actual incident lead, backup, independent reviewers and custodians still need to rehearse decisions and escalation together. Real network isolation, notification obligations, staffing, offsite recovery and permission to reopen remain outside this test.

## Storage pressure and recovery checks

A coordinator request that raises SQLite's `SQLITE_FULL` returns HTTP 503 with the message “Storage unavailable”. Pause writes and dispatch, alert the incident lead, and check usable space, quotas, database limits and journal growth. Preserve the database and its journals together. Never delete journals to free space or run unapproved expiration. Establish the last committed state and verify backup integrity before any retry. For messages reuse the same request ID, body and destination after recovery. Other writes require separate confirmation of their outcome.

Two [storage tests](../tests/test_storage_pressure.py) exercise a page limit on a disposable database and the behavior of unrelated errors. The failed message, event and quota charge must all roll back. Reinitialization followed by two deliveries of the same request must leave one new message, one event and one charge.

The [encrypted restore test](../tests/test_integrated_restore.py) uses the incident rehearsal in fresh processes, a separate reference schema and a different recovery key for each generation. It requires receipt mismatches to leave no output. The older restored generation must flag credential, retirement, visibility, hold, worker and dispatch differences. The later one must agree with the reference state. Neither authorizes reopening. These exercises cover local database limits and synthetic recovery. Actual filesystem exhaustion, storage monitoring, power loss, offsite retrieval and staffed recovery remain unqualified.
