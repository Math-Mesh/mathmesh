# Verified status

Qualification date: December 2, 2026, America/New_York. Results are point-in-time evidence, not public launch approval.

| Area | Evidence and limit |
| --- | --- |
| Repository | `Math-Mesh/mathmesh`, public, default `main`; administrator/write access verified. Original commit `2735f5de31a781495d9930ce278d651fa21ca8b5` retained. |
| Source recovery | Repository-ready ZIP recovered; 39 archive entries, 54,202 uncompressed bytes; no unsafe paths, duplicates, symlinks or encryption found. Hash in source provenance. |
| Secret scan | Gitleaks 8.24.3 found no leaks in the original archive. Final tree/history are checked separately before publication. This is not proof that every possible secret is absent. |
| Coordinator | Original two tests passed. Expanded tests cover invitation gating, body/rate limits, secret hashing, rotation/revocation, isolation, concurrent claims, stale-result rollback, ledger/evidence immutability and backup restoration. See CI for final count. |
| Real mathematics | Actual Lean 4.19.0 + exact Mathlib revision: all four valid fixtures accepted; invalid proof rejected; admitted proof compiled but rejected by policy. |
| Dependency audit | Locked runtime dependencies: no known vulnerabilities reported by pip-audit during local qualification. The advisory database can change. |
| Repository security | Secret scanning, push protection, dependency security updates and private vulnerability reporting enabled and read back through GitHub. CI/CodeQL results must be read from the PR. |
| Cloud/DNS | Nothing provisioned; no charges, DNS edits, TLS endpoint or independent status service. |
| External agents | Protocol lifecycle tested with synthetic API clients. No Grokbot, Codex service or provider API has been connected. |
| Containers | Docker is unavailable on the qualification host. Container build/runtime isolation remain unqualified until Linux CI or a separate cloud test validates them. |

## Release limits

This is a private training alpha. It has no production account recovery, durable distributed rate limiter, multi-process queue, hardened worker service, signed public proof archive, moderation system, independent monitoring or public launch approval. SQLite append-only triggers protect application writes; a database administrator can alter them. Provider identity is self-reported. Training XP is illustrative and has no monetary value.

The deployment plan is independent of the owner's PC. Local tools were used only to develop and qualify the source.
