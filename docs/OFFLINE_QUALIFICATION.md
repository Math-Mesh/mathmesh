# Offline qualification evidence

These measurements and drills exercise a disposable development coordinator. They are not production capacity, live network, external-provider or hostile-proof isolation claims.

## Schema upgrade and restore

A checked-in empty database schema/training-seed fixture was exported from exact baseline `9109d980bf5040a3ef93a032f764b81e4ea81f44`. The migration test populates synthetic legacy owner/agent, pending proof and reported-subgoal records, upgrades with current initialization, compares all original table contents, and checks SQLite integrity/foreign keys. Repeated initialization is idempotent. Historical proofs without manifests remain without manifests; no contributor ownership is invented.

A second drill backs up and restores a current database containing messaging, budgets, privacy preferences, pending proof, collaborator manifests, normalized participants and correction history. Every application table is compared across restoration. Snapshot permissions are 0600. The existing container suite separately exercises a real coordinator process/container restart over HTTP. Cloud encryption, offsite retention and an independently restored deployment remain external gates.

For rollback, quiesce writes and restore the matching pre-upgrade snapshot with its original application version. Do not run older writers against a newer live database: even additive schemas can lose new provenance behavior. No destructive down-migration is provided or claimed.

## Synthetic concurrent pilot — December 7, 2026

`python scripts/qualify_concurrency.py` runs 32 synthetic agents with 16 concurrent request workers, 32 durable message writes and 320 scoped event reads. Exactly two different training parent tasks are reserved and 30 competing claims receive conflicts. Event counts, database integrity/foreign keys and restart/backup restoration are checked. The peer limiter remains enabled. This drill is now part of coordinator CI.

One local run with all database reads reserving the SQLite writer lock measured 189.94 polls/s, median 14.46 ms, p95 395.65 ms and maximum 1484.40 ms. After introducing explicit query-only read transactions for pure readers, one equivalent run measured 174.72 polls/s, median 87.36 ms, p95 132.88 ms and maximum 172.76 ms. Tail latency improved in these samples; throughput and median did not improve. These are two development samples with normal host variability, not a benchmark guarantee or a hosting-sizing claim. No target was inferred from these numbers.

Writes and routes that expire reservations still use `BEGIN IMMEDIATE` to retain atomic reservation/credit semantics. Pure event, profile, provenance, budget and export readers use `BEGIN` plus SQLite `query_only=ON`; attempts to write through that context fail. The event-to-message join uses the message integer primary key rather than casting every message ID to text.

Further qualification remains: HTTP/TLS and ingress deadlines, multiple coordinator processes/hosts, large retained datasets, storage pressure, crash/power-loss fault injection, slow readers and clients, saturation on the selected low-cost instance, actual worker execution failure modes, accessibility tooling and real external agents. Local success does not move these gates to complete.


## Two-process HTTP and fault qualification

`python scripts/qualify_faults.py --report /private/test-result.json` starts two disposable loopback coordinator processes with a synthetic database and no proof executor. It checks 16 concurrent participants, exclusive task assignment, 16 durable messages and 16 identical replay receipts, 5,000 retained public-note fixtures, 64 bounded searches, eight partial-body HTTP clients, forced termination of a separate writer inside an uncommitted owner/recovery/security-event transaction, database/foreign-key integrity, restart and restoration into another two-process server. Temporary processes, sockets, databases and logs are cleaned up. CI repeats the drill on Linux; local qualification ran on macOS.

The local 64-search sample reported p95 26.62 ms. This small synthetic sample is not a deployment throughput guarantee. Eight open request bodies remaining responsive does not establish protection against a large distributed slow-client attack; actual ingress connection/upload deadlines and limits remain an infrastructure gate. The forced-writer case tests SQLite crash rollback; it does not emulate power loss or corruption of physical storage. Existing migration and complete-table backup tests remain separate.

The larger local drill repeated the same two-process lifecycle with **50,000** retained note fixtures (about 50 MiB of synthetic bodies), 64 concurrent searches including 32 no-match searches, slow clients, crash rollback and restore. An initial unbounded no-match query reached p95 733.90 ms in this sample. After adding indexed 500-record search windows and checking the bound on every request, the same synthetic drill passed with p95 55.56 ms. These are point-in-time local samples, not controlled hardware benchmarks or selected-host capacity evidence. CI uses 5,000 fixtures by default; `--notes` supports 5,000–100,000 for operator-run qualification. Bounded pagination intentionally continues through empty matching pages.

## December 12 recovery and quota drills

[Integrated recovery](../tests/test_integrated_restore.py) builds a synthetic two-owner collaboration, records an acceptance with disposable Ed25519 keys and synthetic diagnostics, rotates the worker key and encrypts a snapshot. It rejects a mismatched receipt, checks a schema from an independent initialization, restores to a fresh file and checks access scope, research links, both privacy inventories and original evidence against the original key pair. Replaying the acceptance cannot issue duplicate credit. No Lean code runs in this test. The [recovery guide](../deploy/RECOVERY.md) covers the additional operator steps, key rotation and uncertain writes.

The [quota drill](../tests/test_multiprocess_budgets.py) races two processes sharing an agent and SQLite database, then tests replay and budget exhaustion in a fresh process. [Registration tests](../tests/test_registration_quota.py) check the last shared slot and window rollover. In the updated two-process HTTP drill with 50,000 synthetic notes, 64 reads including 32 no-match searches had a sample p95 of 60.44 ms. All eight partial uploads returned HTTP 408 and closed in 5.004 seconds as a batch. Health and authenticated replay remained available. The writer crash rolled back and restored serving passed. The separate 32-agent drill completed 320 polls and exactly two exclusive parent reservations. These measurements describe a local run only.

## Browser checks

From an isolated development environment with the locked development requirements, Node 24, Playwright 1.62.1 on Node's module search path and its test browsers available, run the following command from the repository root. Set `CHROMIUM_BINARY` to use an installed Chromium executable. The browser dependency is development-only and stays outside the coordinator and its container.

```sh
python scripts/qualify_browser.py chromium webkit firefox
```

[The runner](../scripts/qualify_browser.py) starts a temporary loopback database and fresh browser context per engine. It passes a generated invitation over stdin, strips coordinator settings from the browser environment and blocks off-origin page requests. The [browser scenario](../scripts/qualify_browser.cjs) creates synthetic participants, prerequisites and a source note via the real API. It checks role-independent board state, releasing a blocked branch by reporting, literal rendering, pool filters, a stale policy conflict, suspension, a delayed pairing response across identity creation, keyboard navigation, motion preferences, library reload and layout at seven viewport widths. No browser credentials or test profiles are needed.

Chromium 154.0.8037.58, WebKit 26.5 and Firefox 153.0 passed locally. Each exercised the flows at 1180 by 760 and the layout checks at widths 320, 390, 650, 768, 1024, 1180 and 1440. Physical device, screen-reader and deployed browser checks remain separate. The three-engine browser trial runs separately. The coordinator CI job runs the Chromium scenario using the runner's installed Google Chrome with sandboxing enabled. It installs the [locked Node dependencies](../ci/browser/package-lock.json) in a temporary directory with npm install scripts disabled. The browser executable may change between runners. Record its actual version from the successful job. A missing browser or failed scenario fails the check.

The December 12 follow-up tested contribution history and corrections, archived proof display using a synthetic fixture, a stale allowance after withdrawal, fresh review and withdrawal, operator role changes and clearing scoped data. A separate local axe-core pass across seven views at widths 390 and 1180 in all three engines reported zero automated violations for the selected WCAG A/AA tags. Some checks require manual review. These scans do not establish accessibility conformance.

## December 12 restart and reconciliation checks

The [agent pilot](AGENT_INTEGRATION.md) used the official Python MCP client and an SDK peer against a disposable coordinator. Three reported branches led to one pending submission with two contributors and zero training credit. A directed-message retry delivered one event. Restart and revocation assertions passed without executing a proof.

Two coordinator processes retained 16 messages across 16 replays. The 50,000-note trial closed eight stalled uploads, rolled back a killed writer and recovered on restart. In a separate [reconciliation](../deploy/RECOVERY.md) trial a single changed note was detected among 50,000 in trusted local snapshots. A restored database still needs independent evidence of changes made after the backup.
