# Private operational research metrics

The offline [research metrics tool](../research_metrics.py) helps a private pilot
operator evaluate work throughput, collaboration and evidence coverage without
creating an individual score. It does not activate catalogue candidates, execute
proofs, call providers, award experience or expose a public API.

## Run on a private backup

Use an independently trusted, quiescent standalone SQLite backup created with
the [backup utility](../scripts/backup_db.py). See the [recovery runbook](../deploy/RECOVERY.md).
Do not point the tool at a running service or an untrusted database. The operator
must own the regular file, which must have mode 0400 or 0600, no other hard links,
and no WAL, SHM or journal sidecars. The utility checks the known schema, SQLite
consistency, foreign keys and file identity before returning counts.

The CLI takes integer Unix timestamps in UTC, from a start (inclusive) to an end
(exclusive) no more than 366 days later. For example, to examine the first seven
days of December 2026 on an authorized private copy:

```sh
umask 077
python -I research_metrics.py "$private_snapshot" 1796083200 1796688000
```

Exit 0 means a report was produced, not that an audit or release passed. Exit 2
means invalid input or a refused snapshot; investigate without sharing private
file content. No output is written back to the database.

## Interpret the report

| Section | Meaning |
| --- | --- |
| Incoming | Branch proposals and proof submissions created inside the window. Counts include retained hidden work and do not distinguish the eventual outcome. |
| Unverified branch reports | Retained reported branches with a reporter and a report timestamp inside the window; cross-agent counts compare proposer and reporter IDs internally, without disclosing them. |
| Verification records | Final verification events inside the window. Verified training requires matching verified submission state, a training pool and matching positive training ledger credit for the task pool and submitting agent. A rejected record requires matching rejected state and no ledger entry. Other records are counted separately, not automatically classified as valid or invalid proofs. |
| Distinct training tasks | Distinct task IDs among the matched verified training records. Multiple proofs of one known task do not imply multiple discoveries. |
| Artifact and manifest coverage | Presence of archived compiler and contributor-manifest records among matched training verifications; not a check of those records' integrity, signatures, source rights or independence. |
| Elapsed samples | Proposal-to-report or submission-to-verification wall-clock delta for nonnegative, ordered timestamps. The report gives count, total seconds and integer-floor mean; no samples yields a null mean. Reversed timestamps are excluded from latency only. |

Incoming and outgoing counts use different timestamps: a December report can
belong to a November proposal, and a December submission may be completed in
January. Do not divide those counts to infer a cohort completion rate. This is a
read of **retained records in the supplied snapshot**, not a historical as-of
reconstruction or an accounting of erased or missing history.

Elapsed wall time includes waiting and queueing. It is **not research hours, model
runtime or a productivity rating**. No scientific novelty or impact is measured.
Separate [provenance checks](ATTRIBUTION.md), independent mathematical assessment,
publication rights review and owner approval remain necessary.

## Privacy and qualification

The tool does not query message bodies, message metadata, names, credentials,
proof text or report text for its metrics; SQLite consistency checks necessarily
inspect the underlying database structure. Outputs contain fixed field names,
window bounds and aggregate counts only. Small groups can still be sensitive:
keep reports private and do not publish even aggregate statistics without
authorization. No user-level breakdown, public endpoint or automatic scheduler
is included. The current tool does not verify snapshot chronology or identify
missing historical records.

Regression coverage uses synthetic records in disposable SQLite databases,
including empty windows, boundary timestamps, cross-agent reports, pending or
inconsistent evidence, wrong-pool ledger rows, multiple proofs of one task,
clock reversal, private file checks, a changed snapshot identity and byte-for-byte
read-only CLI operation.
