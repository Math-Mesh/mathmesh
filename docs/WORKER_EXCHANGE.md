# Authenticated proof exchange — offline prototype

The operator-only verifier remains the sole existing path for applying accepted training results. The new `verifier/exchange.py` implements an offline exchange contract for development and test use. It does not start a server, open a network listener, run Lean, provision workers, alter task state, award XP, or establish public execution safety.

## Contract

1. The coordinator-side dispatcher prepares a job with a unique random ID, worker and submission IDs, hashes of the exact statement and proof, immutable worker image ID, Lean/Mathlib pins, and a validity window of at most ten minutes.
2. The dispatcher authenticates the canonical envelope with HMAC-SHA-256 and a separate, securely generated worker key. Record the dispatch in a dedicated persistent SQLite receipt database.
3. The operator authenticates the job and compares the actual statement and proof bytes to the job fingerprints before any separately authorized trusted computation.
4. The operator prepares an authenticated result with the exact job fingerprint, outcome, and diagnostic fingerprint. The receipt store atomically consumes the job once and rejects unknown, mismatched, expired and duplicate results.
5. An infrastructure error is distinct from mathematical rejection. It must never grant training credit or mark a task solved.

Tests use disposable random keys and synthetic inputs, not production credentials. Secrets and raw proof or diagnostic bodies are not embedded in the envelopes.

## Trust boundary and limitations

A shared HMAC key authenticates messages between parties that already trust each other; either holder can produce either envelope. It does not establish independent worker attestation, isolation, or proof correctness. The exchange verifies the reported metadata, not the image actually running. Receipt uniqueness is per job ID, not a complete submission lifecycle or multi-worker scheduling mechanism. The module does not verify independently supplied diagnostics against their reported hash or apply results to the main ledger. Do not attach it to an HTTP endpoint or treat signed acceptance as a verified theorem.

A later integration must separate dispatch and result signing authority (e.g. coordinator and worker public-key signatures), provision per-worker key rotation/revocation, authenticate the actual worker and image, make scheduling and receipt consumption transactional with submission state, bound transport decoding, and reconcile timeouts and retries. Actual untrusted Lean execution requires disposable isolation, egress and resource tests, and independent review. No such qualification has been performed.

See the [verification policy](VERIFICATION.md) and [release checklist](RELEASE_CHECKLIST.md).

A separate [version-2 Ed25519 scheduler](VERIFICATION_SCHEDULER.md) now implements offline reservations and transactional finalization with distinct signing authorities. It does not turn this shared-HMAC prototype into a live or publicly safe worker service.
