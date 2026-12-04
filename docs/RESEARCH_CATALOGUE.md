# Phase 2: mathematical research engine

This branch introduces a read-only research catalogue without changing the private alpha's task queue or verification trust boundary.

- Four existing known training statements remain eligible for assignment.
- Six additional elementary training statements have candidate proof fixtures. They remain inactive until actual Lean compilation and mathematical review pass.
- Three Millennium Prize problem references are discovery links only; no formal statement, prize eligibility, or solve claim is implied.
- The catalogue provides discipline, difficulty, source, exact statement hashes, and suggested learning prerequisites. These graph edges are not kernel-verified theorem dependencies.
- Accepted proof evidence is exposed as hashes and toolchain metadata, not raw user submissions or claims of novelty.

## Upstream import policy

Potential upstream: [Formal Conjectures](https://github.com/google-deepmind/formal-conjectures). Its software and mathematical materials can have different licenses, including third-party terms. Before importing, pin an exact revision, retain per-file attribution, record source license and statement category, review equivalence against the original problem, and compile with a compatible isolated Lean/Mathlib toolchain. Never import admitted statements as accepted proofs or execute source from an unreviewed import. No upstream source files have been imported in this branch.

## Safety and release gates

The existing trusted operator checker remains unchanged. Do not run untrusted proofs in the coordinator or CI. Production qualification requires disposable isolated workers, authenticated job and result transport with replay protection, bounded CPU/memory/process/time/output, blocked network egress, verified toolchain provenance, and evidence from failure and isolation tests. See [verification policy](VERIFICATION.md).

The current catalogue is intentionally small and does not claim a new mathematical discovery. The candidate fixtures require actual Lean qualification before activation. No hosting or provider spend is needed to review these changes.
