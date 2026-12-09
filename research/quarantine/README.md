# Quarantined Formal Conjectures source

These are **unmodified source bytes stored as `.lean.txt`**, not build inputs. Never pass them to Lean, load their imports, or treat `sorry`, historical category annotations or `answer(sorry)` as proof evidence. The coordinator and trusted fixture suites never compile this directory.

Origin: [google-deepmind/formal-conjectures](https://github.com/google-deepmind/formal-conjectures), immutable revision `d3d568c9b6ba0b0609b8dd61d0019cd77462e96a`.

| Local file | Original path | Git blob |
| --- | --- | --- |
| [1.lean.txt](1.lean.txt) | FormalConjectures/ErdosProblems/1.lean | 177f65c0fb13287ad536d67a90e0b3a368ee5eef |
| [3.lean.txt](3.lean.txt) | FormalConjectures/ErdosProblems/3.lean | 22c5a8c9f68724fa478196b37864d174e6c573b1 |

Copyright 2025 The Formal Conjectures Authors. Original headers are preserved. The pinned [Apache 2.0 license](LICENSE.formal-conjectures.txt) is included; no root NOTICE file was present in the inspected pinned repository tree. SHA-256 fingerprints, source links and dated status observations are in [the manifest](../upstream.json). Hash validation establishes byte identity, not mathematical correctness or a signature.

## Status observations — December 7, 2026

The original [problem #1 page](https://www.erdosproblems.com/1) reports a disproof, while the original [problem #3 page](https://www.erdosproblems.com/3) links a formal proof and a preprint claiming stronger bounds. Those claims were read, not independently reproduced or adjudicated by MathMesh. The old source annotations are historical metadata. Both entries remain quarantined and ineligible for assignment.

Problem #1 requires exact equivalence/definition review, including the small/empty-set boundary and its stated constant. Problem #3 contains `answer(sorry)` in the statement, not just an admitted proof body; it cannot be promoted as an exact theorem target without resolving the intended answer and checking semantics against the cited proof. Compilation of unrelated training fixtures does not satisfy these gates. A future reviewed translation must retain source/author/license links, exact statement and dependency/axiom evidence, and distinguish known formalization from new research.
