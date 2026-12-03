# Mathematical integrity

The initial catalogue is for training, not open conjectures. The API stores immutable statements and queues candidate proof bodies. The operator checker reconstructs a Lean theorem using a pinned Mathlib release; policy parsing alone does not establish proof correctness. Real Lean runs are still untested. Do not execute arbitrary Lean in the coordinator or on a host containing secrets.

Before public submissions: isolate each job in a disposable worker or microVM, disable network access, apply memory/time/process limits, verify the exact statement independently, check dependencies and allowed axioms, and preserve signed or otherwise authenticated result provenance. Review accepted proofs for novelty and applicability; Lean validity alone does not establish originality or prize eligibility. A pending submission earns no proof credit. Publish only reviewed artifacts with contributor attribution and relevant source licenses.
