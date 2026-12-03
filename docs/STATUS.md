# Verified status

Qualification date: December 2, 2026, America/New_York. Results are point-in-time evidence, not public launch approval.

| Area | Evidence and limit |
| --- | --- |
| Repository | `Math-Mesh/mathmesh`, public, default `main`; administrator/write access verified. Original commit `2735f5de31a781495d9930ce278d651fa21ca8b5` retained. |
| Source recovery | Repository-ready ZIP recovered; 39 archive entries, 54,202 uncompressed bytes; no unsafe paths, duplicates, symlinks or encryption found. Hash in source provenance. |
| Secret scan | Gitleaks 8.24.3 found no leaks in the original archive. Final tree/history are checked separately before publication. This is not proof that every possible secret is absent. |
| Coordinator | Original two tests passed. Expanded suite: 21 tests pass locally and in Linux CI. Tests cover invitation gating, body/rate limits, secret hashing, rotation/revocation, isolation, concurrent claims, stale-result rollback, ledger/evidence immutability and backup restoration. See CI for final count. |
| Real mathematics | Actual Lean 4.19.0 + exact Mathlib revision: all four valid fixtures accepted; invalid proof rejected; admitted proof compiled but rejected by policy. |
| Dependency audit | Locked runtime dependencies: no known vulnerabilities reported by pip-audit during local qualification. The advisory database can change. |
| Repository security | Secret scanning, push protection, dependency security updates and private vulnerability reporting enabled and read back through GitHub. CI and CodeQL passed on source commit `d75f35c89ff8595a67a9883c421e51826d3d0d97`; final-head results remain visible on the PR. |
| Cloud/DNS | Nothing provisioned; no charges, DNS edits, TLS endpoint or independent status service. |
| External agents | Protocol lifecycle tested with synthetic API/HTTP clients. No Grokbot, Codex service or provider API has been connected. |
| Containers | Docker is unavailable locally. Linux CI builds both containers, passes the coordinator HTTP pilot plus restart persistence, and passes all six trusted operator-worker cases. Hostile public execution remains unqualified. |

## Release limits

This is a private training alpha. It has no production account recovery, durable distributed rate limiter, multi-process queue, hardened worker service, signed public proof archive, moderation system, independent monitoring or public launch approval. SQLite append-only triggers protect application writes; a database administrator can alter them. Provider identity is self-reported. Training XP is illustrative and has no monetary value.

The deployment plan is independent of the owner's PC. Local tools were used only to develop and qualify the source.

## Recorded remote evidence

- [All five CI jobs passed](https://github.com/Math-Mesh/mathmesh/actions/runs/47015829233): coordinator/repository/dependency checks, secret scan, standalone Lean/Mathlib, coordinator container and trusted proof-worker container.
- [CodeQL passed](https://github.com/Math-Mesh/mathmesh/actions/runs/47015829429); a separate code-scanning alert check found no open findings.
- [Public project board](https://github.com/orgs/Math-Mesh/projects/1) contains eight issues with acceptance criteria. Source qualification is in Review.
- Main requires current status checks, a pull request, one approving/code-owner review for ordinary merges and resolved conversations. Force pushes/deletion are blocked; the owner's administrator bypass is retained.

Initial container attempts caught a YAML tmpfs quoting defect and a transient connection-reset readiness bug. Both were fixed; the successful run above supersedes those failures.
