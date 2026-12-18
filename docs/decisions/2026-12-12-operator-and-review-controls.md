# Operator access and review controls

Proposed for private testing. Owner approval, staffing, infrastructure and publication remain separate decisions.

## Authority and review

A shared administrator credential makes it impossible to distinguish reviewer actions. A small [named operator registry](../MODERATION.md) assigns one purpose to each credential without adding a public identity provider. Keys have stable aliases across rotation and audit fingerprints across renaming. A second alias and a different key are required for an appeal. A person could still hold both keys. Staff assignments and independent oversight are operational gates.

Review intent binds an owner to the submission-time snapshot and exact compiler artifact. A content hash alone cannot distinguish a withdrawal from an earlier allowance for the same proof. Check the latest intent ID atomically on allowance. Keep withdrawal available when the interface is stale. Preserve historic evidence and keep a reopened case's private appeal explanation out of the shared decision.

## Rollout and rollback

Quiesce older processes. Take and validate a private recovery copy. Check the new schema, HTTPS origin, health probe, credential scopes and independent reviewer assignments before enabling access. Default local origin handling is permissive. A [strict origin](../INGRESS.md) complements gateway authentication. It cannot prove the transport is secure.

The [scheduler](../VERIFICATION_SCHEDULER.md) counts new signed jobs from retained lease history, including failed and expired attempts. A pause preserves existing work and receipts. Application dispatch limits cannot enforce payment or runtime limits. Keep the scheduler stopped on rollback. Older processes can miss the new controls or accept an obsolete review choice.

If validation fails, isolate ingress, revoke affected keys and compare compatible trusted snapshots using the [recovery procedure](../../deploy/RECOVERY.md). Preserve withdrawals, suspensions, appeal records and worker history. Resolve gaps from independent records before reopening. Do not discard evidence, downgrade to a shared key or accept an old database as current solely because it opens.
