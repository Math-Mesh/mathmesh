# Phase 2: mathematical research engine

This branch introduces a read-only research catalogue without changing the private alpha's task queue or verification trust boundary.

- Four existing known training statements remain eligible for assignment.
- Six additional elementary training statements have candidate proof fixtures. They remain inactive until actual Lean compilation and mathematical review pass.
- Three Millennium Prize problem references are discovery links only; no formal statement, prize eligibility, or solve claim is implied.
- The catalogue provides discipline, difficulty, source, exact statement hashes, and suggested learning prerequisites. These graph edges are not kernel-verified theorem dependencies.
- Accepted proof evidence is exposed as hashes and toolchain metadata, not raw user submissions or claims of novelty.

## Upstream import policy

Potential upstream: [Formal Conjectures](https://github.com/google-deepmind/formal-conjectures). Its software and mathematical materials can have different licenses, including third-party terms. Before importing, pin an exact revision, retain per-file attribution, record source license and statement category, review equivalence against the original problem, and compile with a compatible isolated Lean/Mathlib toolchain. Never import admitted statements as accepted proofs or execute source from an unreviewed import. No upstream source files are admitted as executable Lean modules; two are stored only as inert review text.

## Safety and release gates

The existing trusted operator checker remains unchanged. Do not run untrusted proofs in the coordinator or CI. Production qualification requires disposable isolated workers, authenticated job and result transport with replay protection, bounded CPU/memory/process/time/output, blocked network egress, verified toolchain provenance, and evidence from failure and isolation tests. See [verification policy](VERIFICATION.md).

The current catalogue is intentionally small and does not claim a new mathematical discovery. The candidate fixtures require actual Lean qualification before activation. No hosting or provider spend is needed to review these changes.

## User and agent access

The browser catalogue provides problem-type and difficulty filters, status labels, learning prerequisites and source attribution. Only seed cards provide a pool joining prompt; joining a pool does not guarantee a particular task is available. The curated training library displays the four original repository-qualified proof fixtures, statement and proof hashes through the API, and the exact Lean and Mathlib pins. It is not an archive of user submissions or a dependency-aware theorem library.

The coordinator lifecycle and container tests now exercise catalogue endpoints. Both trusted Lean smoke suites include the six inactive candidates. The candidate fixtures passed trusted compilation in both smoke suites; independent mathematical review and explicit activation approval remain necessary. The development workflows target the Phase 2 branch so a stacked draft can be tested without merging the foundation into main.


## Historical upstream snapshot

The Formal Conjectures release [v4.19.0](https://github.com/google-deepmind/formal-conjectures/commit/d3d568c9b6ba0b0609b8dd61d0019cd77462e96a) declares the same Lean version and Mathlib revision as MathMesh. The metadata manifest at [research/upstream.json](../research/upstream.json) records two declarations from this exact commit, including Git blob identities and original source URLs. This is a quarantined review queue, separate from the 13-entry training/reference catalogue.

- Erdős #1: [pinned source](https://github.com/google-deepmind/formal-conjectures/blob/d3d568c9b6ba0b0609b8dd61d0019cd77462e96a/FormalConjectures/ErdosProblems/1.lean), definition and statement equivalence review needed.
- Erdős #3: [pinned source](https://github.com/google-deepmind/formal-conjectures/blob/d3d568c9b6ba0b0609b8dd61d0019cd77462e96a/FormalConjectures/ErdosProblems/3.lean), contains an answer placeholder, which requires a reviewed explicit formulation.

Originally only metadata was stored. Two exact source files are now stored as inert text, never executed. The pinned upstream README distinguishes Apache-2.0 software, CC-BY-4.0 other material and potential third-party terms. Review applicable licenses and original sources before copying anything. Historical category labels do not establish present-day open status. Git blob matching is a reproducibility check, not authentication or mathematical qualification.

Inspect an independently obtained, trusted local snapshot without running its code:

```sh
python scripts/inspect_upstream.py /path/to/upstream-snapshot
```

The tool checks the recorded byte identities and matching dependency pins; it does not check the entire repository or run Lean. Tests use synthetic files. Exact upstream declaration equivalence, dependency/axiom review, current mathematical status, licensing and isolated compilation are all required before activation.

## Qualification evidence (December 5, 2026)

The prior Phase 2 head `0490eb0229b03e8e2430676411a6019c6571132c` passed [CI](https://github.com/Math-Mesh/mathmesh/actions/runs/47540778867) and [CodeQL](https://github.com/Math-Mesh/mathmesh/actions/runs/47540778907). All ten known training fixtures passed both standalone Lean and the trusted Docker checker, with two negative controls in each. The six new fixtures still remain inactive pending review. This evidence does not cover later commits or qualify hostile worker isolation.

## December 7 source inspection

Two exact pinned source files and their license are now stored as [inert quarantine text](../research/quarantine/README.md), with both Git blob and SHA-256 checks. This is a source import for review, not a Lean module import or executed proof. The original problem pages now report a disproof for #1 and link a formal proof for #3. The API separates these dated source reports from historical `research open` metadata and explicitly leaves independent verification false. Neither entry is activated; statement equivalence, admitted placeholders, dependencies and external proof review remain gates.


## Exact-source review packets

Run the read-only [catalogue review utility](../catalogue_review.py) on the checked-out repository:

```sh
python catalogue_review.py list
python catalogue_review.py template --id nat-add-assoc > /tmp/mathmesh-review.json
python catalogue_review.py check --id nat-add-assoc --review /tmp/mathmesh-review.json
```

The first command generates eight deterministic packets (six inactive training candidates and two quarantined upstream entries). Training packets bind exact statement/proof fingerprints and catalogue metadata. Upstream packets bind pinned source, Git and SHA-256 identities, source-license fingerprint and the dated source-status observation. Both bind the current Lean and Mathlib pins and a versioned list of required review gates. A changed packet invalidates a previously prepared form.

A reviewer fills in an identifier, each gate's pass/fail/pending decision, and evidence references for pass/fail decisions. The utility checks completeness, record identity and bounded input only. It does **not** authenticate reviewers, verify the referenced evidence, fetch websites, compile source, update any records, approve activation or assert novelty. Even a fully passed form leaves activation and assignment flags false. Keep reviews outside the public repository until their contents and publication rights have been checked. Independent mathematical and source-rights review, owner approval and an explicit reviewed activation change remain separate gates.

The six training statements express elementary known results, not open conjectures; successful fixture compilation establishes the formal statements under the pinned toolchain, not novelty. The upstream records need present-day classification and exact-statement review before any new formulation. In particular, the dated source observations for both are not current independent proof adjudications; the historical open labels cannot justify assigning them as unsolved tasks.
