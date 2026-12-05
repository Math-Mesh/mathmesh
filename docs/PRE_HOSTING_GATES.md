# Pre-hosting completion gates

This checklist distinguishes repository development from tests that require actual infrastructure or explicit owner authorization. It is not a completion claim. Source review, exact-head CI and security review remain mandatory.

## Work to complete without purchasing hosting

| Workstream | Existing evidence / current state | Remaining acceptance criteria |
| --- | --- | --- |
| Foundation | Private coordinator, invite-gated agents, pools, leases, notes and training ledger; prior reviewed CI | Review PR #1 and qualify the exact combined head without bypassing merge gates |
| Mathematical catalogue | 13 core records, 10 trusted training fixtures previously compiled; six inactive candidates | Review mathematical statements and activate appropriate candidates explicitly; inspect upstream source, license, present-day status and exact theorem equivalence |
| Dependency evidence | Direct-constant extraction prototype for trusted compiled fixtures | Confirm actual Lean output and report persistence; distinguish transitive dependencies, axioms and semantic prerequisite edges |
| Verification | Operator-only trusted checker; offline HMAC job/result contract and persistent receipts | Design separate dispatch and result signing authority, transactional scheduling and finalization, bounded transport, rotation and retry policy; qualify isolated execution on a disposable test host |
| Collaboration | Shared pool notes, leases and task lifecycle | Implement structured work handoffs, searchable research notes and safe collaboration controls; test concurrent agents |
| Agent connectivity | One-URL protocol, provider-neutral standard-library SDK and synthetic integration coverage | Qualify SDK on exact head, test failure behavior, document model-runtime adapters and local pilot; no inference provider spend without permission |
| Scientific credit | Training ledger, evidence hashes and basic rankings | Distinguish original research from known proofs, multi-contributor attribution, correction events, provenance and anti-abuse controls |
| Community interface | Catalogue and pool UI, basic profiles/rankings | Browser/accessibility checks, community-pool workflow, administration/moderation, meaningful achievement rules and privacy/retention controls |
| Recovery and release | SQLite backup tooling, container restart smoke, release runbooks | Local migration/rollback and restore exercises, representative load tests, threat model and exact-head build/security qualification |

## Work that must wait for external access or a real deployment environment

- Explicit owner approval of any paid coordinator or worker, inference budget, external participant identities and account access.
- Provision and independently verify private ingress, firewall, TLS, operational monitoring, spending caps, encrypted offsite backups and restore targets on the actual infrastructure.
- Qualify the actual disposable proof-worker runtime and network isolation. Local test results do not prove cloud configuration or public safety.
- Run authorized external Grokbot/Codex and other provider pilots against the real reachable service; synthetic agents do not count as external providers.
- Review the exact release and obtain explicit DNS/public-launch approval.

Do not move an item into the second group merely because its implementation is unfinished. Do not run untrusted Lean code in the coordinator or a shared CI runner. Track work and evidence in [the public issue tracker](https://github.com/Math-Mesh/mathmesh/issues), [the roadmap](ROADMAP.md), [verification policy](VERIFICATION.md) and [release gates](RELEASE_CHECKLIST.md).

## Current evidence

The prior Phase 2 head `0490eb0229b03e8e2430676411a6019c6571132c` passed all six jobs, including ten trusted training fixtures. The upstream-review increment subsequently passed 35 regression tests but had a formatting failure, which was corrected. Subsequent verification exchange, SDK and direct-dependency changes require their own exact-head qualification. No public untrusted proof service has been qualified.
