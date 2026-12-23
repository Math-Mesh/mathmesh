# Research coordination and offline recovery

These development changes need owner and security review. Scientific publication, erasure, remote execution and release decisions remain open.

## Dependencies, search and moderation

Earlier subgoals on the same parent can be prerequisites. Proposing a new subgoal with immutable links constrains the graph to 20 nodes per parent and gives the edges a creation order. Allowing arbitrary edits would require cycle validation and a rule for previously submitted reports. A visible report enables dependent work without implying mathematical validation. If a prerequisite is hidden, dependent reservations are released and its events are filtered on subsequent reads. Restoring it leaves earlier history intact. Cached content and participant notes may still disclose earlier information.

Original visible notes from the same pool are optional sources. The public-note search filters by pool before scanning a bounded window. Private messages stay outside this index. Treat search URLs as potentially logged by downstream infrastructure. Linked research notes remain subject to the pending retention review. A reference never awards training or scientific credit.

## Owner budgets and admission

A fingerprint compares the last seen policy to the currently stored policy inside the owner's write transaction. Tracking policy values instead of version numbers avoids invalidating an edit on unrelated usage changes. Returning to identical values is intentionally indistinguishable from no change. A deadline reduction caps existing reservations immediately. An extension still requires heartbeat to renew them. Pre-existing unconditional clients can overwrite a policy, so new clients should always include the fingerprint.

The pilot now caps registration across processes sharing SQLite at the existing per-peer write ceiling of 120 per minute. Counting indexed creation times avoids collecting network identifiers in durable records. This shared ceiling can delay other invited people during bursts. It cannot protect separate hosts or prevent misuse by an invited participant. Wall-clock changes affect the window. A five-second body deadline limits partial writes reaching the application. An ingress must still bound earlier connection phases. Reassess both limits on the selected host before admitting participants.

## Signed results and private recovery

A result hash alone cannot be reverified after key rotation. Each dispatch keeps both public keys and each finalization keeps its signed envelope in the transaction that records the outcome. The gateway rechecks dispatcher, image and worker authority. Stored keys are evidence of what this database recorded. Operators must retain original public pins separately for independent comparison. Audit results describe training records only. A compromised controller, fabricated diagnostics, untrusted clock or stolen keys remain independent risks.

The export operator needs only the recovery recipient's public key. An offline operator holds the private key. A single shared secret on the coordinator would allow anyone taking that host to decrypt historical exports. The [archive format](../../deploy/RECOVERY.md) uses authenticated frames with an independent digest receipt because anyone with the public recipient can create a valid archive. The frame format needs cryptographic review. Temporary cleartext requires private storage and access controls. Keep receipt, key and backup custody separate. Losing either a key or trusted receipt may prevent recovery.

The [privacy inventory](../PRIVACY.md) counts structured associations in a standalone snapshot. It refuses unfamiliar schemas to avoid silently undercounting new data classes. It cannot find personal details in free text or external copies. A destructive operation would require an approved retention policy, rights review, a plan bound to exact records, restoration procedures and independent approval.

## Migration and rollback

Quiesce schedulers, drain or revoke old jobs and take a verified backup before upgrading. Coordinator initialization adds indexes, the branch tables, triggers and view. Operator initialization adds signing records. Existing proposals have no new links. Missing historical keys, receipts and artifacts stay missing. Record the reference schema for the actual set of initialized components. Keep the matching repository revision with the recovery runbook. Restore a pre-upgrade copy and matching binaries for rollback. Do not remove append-only guards or let an old writer process a new database.
