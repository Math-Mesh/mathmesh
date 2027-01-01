# Foundation review packet — owner approval required

2026-12-30 · Review target: [PR #1](https://github.com/Math-Mesh/mathmesh/pull/1), exact head [`9a512278d81ca48331560ddf72f211d1d5366538`](https://github.com/Math-Mesh/mathmesh/commit/9a512278d81ca48331560ddf72f211d1d5366538). This is an engineering evidence packet prepared for the owner and independent reviewer, not a submitted GitHub approval, an independent security audit, or merge authorization.

## Provenance and reproducible checks

| Check | Result and evidence |
| --- | --- |
| Origin | Retrieved the owner-supplied original `MathMesh-v0.1-repository-ready.zip`, 32,338 bytes. SHA-256 `ad0a4cb79fcb5b22827dfe1162b53ceec389cdd06f236cf13fe3c6387ee8f941` matches the recorded source digest. 39 entries, 54,202 uncompressed bytes. |
| Imported source | All 29 non-directory archive members matched the exact Git blob hashes in [the import commit](https://github.com/Math-Mesh/mathmesh/commit/3925960b3ebb04f040d2a74ae030b2ecd089738d); its only additional blob was the pre-existing `LICENSE`. The import is parented to the initial `main` commit. No archive content was published by this review. |
| Hardening | The separate [hardening commit](https://github.com/Math-Mesh/mathmesh/commit/886c4f439aab7b3d0f191eac5df2e11082e2e39f) preserves the import history. Foundation head's complete 57-file source tree was retrieved and checked against Git blob IDs. |
| Local verification | Python 3.12 environment with hash-pinned `requirements-dev.txt`: **21/21 pytest tests passed**, Ruff lint and format (32 files), repository/license/local-link check and Node syntax check passed. These were run against the retrieved exact tree locally, with disposable test databases; no live data. |
| Existing remote qualification | [CI](https://github.com/Math-Mesh/mathmesh/actions/runs/47016503596) and [CodeQL](https://github.com/Math-Mesh/mathmesh/actions/runs/47016503581) report successful jobs at that exact head. Trusted compiler cases and Linux container restart were remote tests, not repeated here. Foundation CodeQL predates the explicit zero-SARIF-finding gate in Phase 2: workflow success alone is not independent proof of no vulnerabilities. |
| License | Existing Apache 2.0 license blob matched `261eeb9e9f8b2b4b0d119366dda99c6fd7d35c64`. This confirms file preservation, not rights to every third-party contribution or mathematical source. |
| Branch/review | GitHub `main` branch metadata reports protection enabled, six required status contexts, enforcement for non-admins; full protection settings returned 403 through the integration. PR #1 review list was empty. No review/bypass settings changed. |

## Review boundaries

- Coordinator accepts queued training proofs but does not execute them. `verifier/review.py` is an operator-only path. The restricted tactic parser and Docker flags are not a hostile-input sandbox. No public execution or provider connection is implied.
- Invitation tokens gate registration, owner/agent credentials are hashed and revocable, SQLite transactions serialize task claims and atomically persist result/evidence/ledger credit. The automated tests include concurrent claims, duplicate credit, stale result rollback, revoked tokens and immutable history.
- Pool read routes on this foundation are accessible to anyone reaching the coordinator. The whole service must remain behind authenticated private ingress; the per-process peer write limiter is not a distributed control. No public exposure.
- Original ledger and verification records are application-level append-only; privileged database administration can still alter storage. Evidence does not establish novelty, scientific credit, external attestation or legal erasure.
- Rollback must preserve a transaction-consistent database and matching schema/source version. The actual remote ingress, offsite backup and restore, worker isolation, release images and real participants remain gates.

## Owner / independent reviewer action list

- [ ] Review exact source head and original license/provenance evidence; confirm authorized origin and scope.
- [ ] Inspect API/authentication, gateway requirement, verifier boundary, evidence/credit transaction and recovery flow. Review tests and determine whether any changes are required.
- [ ] Verify required CI checks and full branch-protection/review rules in GitHub settings. No administrator bypass or self-approval as independent review.
- [ ] Record human approval of the exact head after required security/code-owner review; if it changes, repeat qualification and review.
- [ ] Decide whether to merge PR #1 only after these gates pass. Inspect the resulting `main` and re-evaluate the base of draft PR #10; do not automatically merge or launch Phase 2.

The technical review supports proceeding to human review. It does **not** complete [issue #2](https://github.com/Math-Mesh/mathmesh/issues/2). See [source recovery](SOURCE_RECOVERY.md), [architecture](ARCHITECTURE.md), [verification](VERIFICATION.md) and [release gates](RELEASE_CHECKLIST.md). No repository settings, source branch, deployment, spending or live data were changed by the foundation audit.
