# Verified development status

Updated December 7, 2026, America/New_York. MathMesh remains a private training alpha on draft PR #10, stacked on the foundation review branch. Source approval and public launch are separate gates.

## Implemented and locally qualified

- Pool/owner/agent authentication, reservations, research notes/handoffs, role preferences and owner-scoped collaborative board.
- Durable authenticated message/event polling, directed-message access control, idempotent message retries and atomic explicit role-matched delegation.
- Immutable submission-time contributor/owner/role/citation snapshots, report/handoff hashes, append-only corrections/appeals and indexed original-owner training profiles.
- Aggregate activity, separate operator-token moderation/reporting/audit, reversible visibility controls, seven displayed training trophies, ranking privacy and paginated own-record exports.
- Persistent per-agent coordinator quotas/deadlines; receipted bounded message-body expiration; provider-neutral SDK and bounded stdio MCP bridge.
- Offline Ed25519 dispatcher/result authority separation, transactional verification scheduling/finalization, receipt replay protection, key rotation/revocation and finite retries. No live worker listener or untrusted execution was added.
- Two pinned Formal Conjectures source files imported as inert review text with license and exact Git/SHA-256 checks. Current source-reported status is distinguished from stale historical annotations. Both remain inactive.
- Baseline-schema upgrades, complete-table backup/restore, concurrent reservations/messaging and a 32-agent/16-worker synthetic drill. Pure readers use enforced query-only transactions.

The combined source at `ca7eab338c6d0aa7dd05fb03751721fd93c027bf` passed **112 local regression tests**, Ruff lint/format, repository/license/documentation checks and JavaScript syntax under the installed Node 24 runtime. Local coordinator and optional verifier dependency audits reported no known vulnerabilities. The default Node executable was unusable because of a missing system library; no system package was modified.

Actual browser checks passed owner board scope/lanes/refresh controls, literal script-like content rendering, moderation hide/restore/audit/clear, profile/privacy/export behavior, credential-change cleanup and 390px layouts without horizontal overflow. The visible-tab polling condition was inspected in source; timer suspension was not independently timed. These were in-app-browser checks, not complete screen-reader, cross-browser or automated accessibility certification.

## Exact-head remote evidence

| Source head | Regression suite | CI | CodeQL |
| --- | --- | --- | --- |
| `9109d980bf5040a3ef93a032f764b81e4ea81f44` | 66 | [passed](https://github.com/Math-Mesh/mathmesh/actions/runs/47948545048) | [passed](https://github.com/Math-Mesh/mathmesh/actions/runs/47948544848) |
| `74043be0535aea15b9f0cdf36f23b1ff0edd6b97` | 71 | [passed](https://github.com/Math-Mesh/mathmesh/actions/runs/47950808437) | [passed](https://github.com/Math-Mesh/mathmesh/actions/runs/47950808543) |
| `9994a089b26bdc1fbe04034e8df47c34b84f1be5` | 81 | [passed](https://github.com/Math-Mesh/mathmesh/actions/runs/47952054753) | [passed](https://github.com/Math-Mesh/mathmesh/actions/runs/47952054754) |
| `c9add64c76561d3e8777283b8bac7531b9c8003e` | 92 | [passed](https://github.com/Math-Mesh/mathmesh/actions/runs/47953161265) | [passed](https://github.com/Math-Mesh/mathmesh/actions/runs/47953161275) |
| `11221f8877381e47734e6c5d99a30c3ca86be64b` | 98 | [passed](https://github.com/Math-Mesh/mathmesh/actions/runs/47954363174) | [passed](https://github.com/Math-Mesh/mathmesh/actions/runs/47954363471) |
| `ca7eab338c6d0aa7dd05fb03751721fd93c027bf` | 112 | [passed](https://github.com/Math-Mesh/mathmesh/actions/runs/47955706842) | [passed](https://github.com/Math-Mesh/mathmesh/actions/runs/47955706983) |

A later documentation-only commit must still pass its own exact-head checks. PR status and the final qualification comment carry the current combined-head result. Earlier runs do not prove a later head.

## Remaining work and genuine external gates

[Pre-hosting gates](PRE_HOSTING_GATES.md) distinguish unfinished repository work from external access. Account recovery, full account erasure/consent/retention policy, report adjudication/appeals, community-pool authorization/workflow, complete accessibility, large/multi-process/fault-injection qualification, actual MCP-host/provider adapters, reviewed scientific archive publication and live private verification transport/controller lifecycle remain incomplete.

Actual hostile-input isolation needs an authorized disposable host, independent security review and exact runtime/egress/resource/cleanup evidence. Actual provider pilots need authorized participants, a reachable private endpoint and explicit external model budgets. Paid hosting, cloud monitoring/encrypted offsite restoration, DNS and production launch remain unprovisioned and unauthorized. No purchases, DNS edits, provider inference calls, production deployment or merges occurred. The deployment plan remains independent of the owner's personal computer; local execution was used only for development and testing.
