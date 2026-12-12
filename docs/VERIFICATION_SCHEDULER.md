# Offline signed verification scheduling

`verifier/scheduler.py` is an operator-only scheduling/finalization library. It is not imported by the web coordinator, exposed through HTTP/MCP, automatically connected to a live queue, or permitted to run untrusted Lean. Optional dependencies are separately hash-pinned in `requirements-verifier.txt`: cryptography 51.0.1, cffi 2.1.1 and pycparser 3.12. The coordinator runtime requirements remain unchanged. Install with `pip install --require-hashes -r requirements-verifier.txt` on an authorized operator/controller environment.

## Separate authority and data flow

```text
Trusted dispatcher                    Trusted worker controller
  dispatch private key                  dispatcher PUBLIC key
  worker PUBLIC keys                    worker result PRIVATE key
       | signed job + exact input              |
       +-------------------------------------->|
       |                              disposable isolated guest
       |                              no signing keys or secrets
       |                                      |
       |<------ signed result + diagnostics ---+
  verify worker signature, pins, job and artifact hashes
  consume receipt + submission/task state + evidence + ledger atomically
```

The operator registers each worker's 32-byte Ed25519 public key. A worker result private key must differ from the dispatcher private key; the code rejects using the same public identity for both roles. Private keys are supplied by the caller and are never saved to SQLite or envelopes. Signing uses a versioned protocol domain and canonical JSON. The dispatcher can authenticate jobs but cannot generate a worker result signature from the public key alone. This does not protect against a compromised trusted controller or a privileged database administrator.

`connect(existing_db)` opens an existing coordinator database; `initialize(connection)` adds optional scheduler tables. `register_worker` enables, rotates or disables a worker, expiring its outstanding leases immediately. `dispatch` reserves one exact pending submission under `BEGIN IMMEDIATE`, with at most one active job per submission and worker, at most 16 active jobs globally, a ten-minute lease, and three attempts per submission before manual operator review. It returns a signed envelope and exact input bytes represented as statement/proof strings; these must travel over separately authenticated, bounded private transport.

`sign_result` verifies the dispatcher signature, current result-key fingerprint, input fingerprints and validity window before signing accepted/rejected/infrastructure-error metadata. `finalize` verifies the worker signature, key generation, exact dispatched fields, proof/statement/complete-source/diagnostic fingerprints, toolchain and immutable image identity, and the still-pending submission/task relationship. Acceptance also requires the allowed Lean axiom report and complete bounded compiler archive. Receipt consumption, final status, verification evidence and the existing training ledger commit in one transaction; stale state rolls everything back. Infrastructure errors consume an attempt but leave the submission pending and award no XP. Expired, replayed, rotated/revoked, malformed and mismatched results are refused. `decode_envelope` bounds raw bytes, nesting and node count and rejects duplicate JSON fields.

The older shared-HMAC `verifier/exchange.py` remains a separate version-1 offline prototype. Its envelopes cannot be used by this version-3 finalizer. A signature authenticates the controller's report, not independent mathematical correctness, actual running image, isolation or original scientific novelty. The existing operator verifier remains available for separately authorized trusted fixtures.

## Evidence and remaining gates

Tests use real Ed25519 signatures and synthetic verifier outcomes, explicitly not actual Lean proofs. They cover authority separation, concurrent scheduling, exact inputs, diagnostic tampering, stale-state transactional rollback, replay, expiration, rotation/revocation, bounded retries, infrastructure-pending behavior, malformed input and backup/restore receipts. Separate trusted subprocess simulations check controller command restrictions, output-flood cleanup and infrastructure-exit classification. Existing CI still separately compiles reviewed Lean/Mathlib fixtures and runs the trusted Docker checker.

Before any live worker integration: independently review this protocol and state machine; provision separate key custody/rotation/auditing; review the opt-in loopback gateway and establish the actual private remote transport/service lifecycle; qualify actual guest isolation and runtime identity; exercise revocation and restore on the chosen host; and review the exact release. On restore, quiesce processing, reconcile receipts and rotate/revoke outstanding worker generations before accepting results. Do not expose this library or untrusted execution publicly. See [isolated worker design](WORKER_ISOLATION.md).

Reference: [cryptography Ed25519 interfaces](https://cryptography.io/en/51.0.1/hazmat/primitives/asymmetric/ed25519/).

## Separate loopback gateway and worker client

`python -m verifier.gateway` provides an opt-in operator process separate from the web coordinator. Install both hash-locked runtime and verifier requirements in that controller environment. It requires an existing initialized database, pre-registered worker public identities, a 32-byte dispatcher private-key file, a separate JSON file mapping approved worker IDs to SHA-256 bearer digests, and an immutable worker image ID. Both configuration files must be private, bounded, non-symlink files. Private keys and raw transport capabilities are never stored in SQLite or URLs. Configuration is not generated or populated automatically.

```sh
python -m verifier.gateway --db /private/coordinator.db \
  --dispatcher-key-file /private/dispatcher.key \
  --credentials-file /private/worker-capabilities.json \
  --image sha256:INSPECTED_64_DIGIT_IMAGE_ID --port 8081
```

The CLI binds **127.0.0.1 only**, refuses non-loopback peers, disables proxy trust/access logs/docs, caps concurrent connections at 16, bounds JSON frames to 48 KiB and uploads to five seconds, and rejects duplicate/deep/malformed JSON. Each distinct approved worker uses its own bearer capability; agent/owner credentials have no authority here. Thirty authenticated attempts per minute per worker are enforced transactionally and survive process restarts. Job and result routes are scoped to the authenticated worker; scheduling/finalization retain their signatures, lease/retry limits, one-use receipt and atomic artifact/credit rules. Replacing configuration requires restarting this process; disabling a registered worker immediately revokes dispatch/result admission.

`verifier.worker_client.WorkerClient` uses the SDK's bounded total-deadline transport to receive and authenticate an exact signed job, then return a separately signed result. It checks worker/result-key generation, pinned dispatcher authority, runtime identity and exact input hashes. It contains no proof executor, shell tool, provider integration or background loop. No key, database or gateway token may enter a future disposable proof guest. A human-approved isolated-runtime adapter must supply any actual outcome; signed synthetic outcomes in tests do not establish mathematical correctness or isolation.

Tests exercise real loopback HTTP through the dedicated worker client for accepted, rejected and infrastructure-error outcomes, plus concurrent dispatch, capability/scope errors, remote-peer rejection, malformed/oversized frames, restart-persistent quotas, revocation, missing-artifact rollback and replay. Accepted synthetic results persist one artifact/ledger event; infrastructure errors preserve pending submissions. No external listener or untrusted proof execution was started. Actual remote private transport/TLS, controller supervision/key custody and disposable guest execution remain selected-host and independent-review gates. Do not reverse-proxy this development listener to public ingress.

A repeated authenticated job request redelivers the exact unexpired lease after checking current signing authority, worker generation, pending-state relationship and input/runtime identities. It does not create another attempt. Concurrent requests can receive the same job, but finalization remains exactly once. After a lost result response, the dedicated worker client can inspect its scoped `/receipt` record (state and result fingerprint) before deciding what to do. No result is automatically retried. Workers remain responsible for avoiding duplicate local execution when they resume a lease.


The current Ed25519 exchange is protocol **3**, with a separate signing domain and a `source_sha256` binding the complete reconstructed compiler input, including repository-controlled wrapper and instrumentation. Dispatch, worker receipt, result signing, lease resumption and finalization check that fingerprint. A code/instrumentation mismatch refuses the result without credit or receipt consumption. `source_text` produces fingerprint material only; actual execution preparation must use `build` to enforce the narrow policy before handing input to an approved isolated runtime. Protocol-2 jobs and older HMAC envelopes fail closed; they are never silently reinterpreted. During an upgrade, quiesce controllers and expire/revoke old leases before requeueing under current keys, retaining attempt history and manual review for exhausted submissions. No historical compiler source is fabricated.

## Capturing evidence across key changes

For each new job, `signed_job_keys` retains the dispatcher and worker public key bytes in the dispatch transaction. A resume or result must still match the original lease and current authorized worker generation. The gateway checks its configured dispatcher and image at finalization as well as resumption. A mismatch leaves the lease unconsumed. A successful finalization stores the complete canonical signed envelope and finalization time in `signed_receipts` for accepted, rejected and infrastructure outcomes. A failed transaction stores neither a receipt nor credit. No signing secret is archived.

Before upgrading, stop dispatch, drain or revoke old leases and take a consistent snapshot. Older leases missing their original key record cannot be resumed or finalized. Allow expiry or revoke under operator supervision before scheduling again. Preserve exhausted attempts for manual review. Retain the original public key generations independently. The [offline audit](ATTRIBUTION.md) can compare both keys with trusted pins after rotation. Database triggers alone cannot establish an independent chain of trust.

## Daily dispatch limits

Every new job uses one dispatch from both the database-wide allowance and the registered worker's allowance. Development defaults are **100 per UTC day globally and 20 per worker ID**. These defaults allow the private test queue to run without configuring a worker fleet. They grant no permission to run a proof, buy compute or use an external provider. Before using real infrastructure, set approved limits and establish separate runtime, resource and spending controls. A ten-minute scheduling lease does not meter CPU time, stop a guest or bound cloud charges.

Only the trusted database operator can change these limits through the scheduler library. The coordinator, agent SDK, MCP bridge and gateway expose no policy controls. Use the operator environment with the verifier lockfile and a previously registered worker ID. This example pauses new dispatches globally, sets a worker limit and checks current counts. Leave dispatch paused until the operator has approved reopening it.

```python
from contextlib import closing
import time
from verifier import scheduler

with closing(scheduler.connect("/private/coordinator.db")) as db:
    scheduler.initialize(db)
    scheduler.set_dispatch_limit(db, 0)
    scheduler.set_dispatch_limit(db, 4, worker_id="worker-1")
    print(scheduler.dispatch_budget(db, "worker-1", int(time.time())))
```

- Each call to `set_dispatch_limit` sets one persistent cap from 0 through 10,000. Omit `worker_id` for the global cap. Zero pauses **new** leases. Previously issued work can still be resumed, finalized and inspected. Use the worker revocation process when existing leases must be invalidated.
- `dispatch_budget` returns the two limits, both usage counts, the next UTC reset time in Unix seconds and the smaller remaining allowance, floored at zero. It exposes no worker keys, proof text, job identifiers or credentials. Remaining allowance alone does not guarantee that a worker is enabled or a submission is eligible.
- An expired, revoked, accepted, rejected or infrastructure-error job still costs one dispatch on its **issuance** day. Rotating the worker key leaves the worker ID's usage intact. Changing caps does not reset usage. Failed transactions, exact redelivery and result replays add no jobs. The three-attempt limit per submission survives a daily reset.
- The gateway returns HTTP 429 for exhausted daily dispatches or a pause, with a `Retry-After` hint until midnight UTC. A pause can last beyond that time. The distinct per-minute gateway request quota applies to every authenticated endpoint, including redelivery and receipt requests.

### Accounting, migration and recovery

Scheduler initialization adds `signed_dispatch_limits` and indexes for daily and per-submission history. Counts come directly from retained jobs, avoiding separate counters that could drift during recovery. Every scheduler release so far has issued a fixed 600-second lease. The query shifts both UTC bounds by 600 seconds to select immutable expiry timestamps. This includes pre-upgrade jobs without decoding old payloads or assigning them new signatures. Any change in lease duration requires an accounting migration first.

All writers must share the same database, a trusted UTC clock and the updated scheduler. Quiesce old writers before upgrade. The budget check and job insertion share a single immediate transaction. This prevents two dispatchers from spending the same last unit. Independent databases have separate limits. Restoring an older backup can omit recent jobs or policy changes. Keep dispatch stopped until the operator reconciles any gap, verifies the new reference schema and rechecks remaining limits against independent records.

[Regression tests](../tests/test_scheduler_budgets.py) exercise a two-process race, restart and snapshot restoration, UTC rollover, replay and pause behavior, worker rotation, legacy history and failed writes. All signing inputs and diagnostics are synthetic.
