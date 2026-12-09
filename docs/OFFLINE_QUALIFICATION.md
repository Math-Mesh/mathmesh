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
