# Backup, restore and rollback

The implemented utility uses SQLite's online backup API and validates `PRAGMA integrity_check`. It creates a mode-0600 snapshot atomically and refuses to overwrite an existing file. Local tests restore an owner record and verify the private mode and overwrite refusal. Offsite encryption, scheduling and real cloud restoration are not yet configured.

## Private snapshot

For a direct installation:

```sh
python scripts/backup_db.py data/mathmesh.db /private/backup/location/mathmesh-unique-date.db
```

Create the private backup directory first. Select a unique destination and encrypt it with an independently held key before copying off-host. Backups contain credential hashes, contributor records and proof text; never commit them. Target daily consistent exports with seven daily and four weekly copies, and provider weekly backups. These are proposed retention targets, not an active schedule.

For Compose, execute the same utility inside `web` with `/app/data/mathmesh.db` as source and a unique `/tmp/backup.db` destination, then copy that snapshot into a private operator-controlled directory and remove the temporary copy. The script is included in the web image. Container runtime qualification is still required.

## Restore drill

1. Disable writes and stop the coordinator. Preserve the current database, image digest and configuration privately for rollback.
2. Decrypt a selected backup into an isolated recovery directory. Validate integrity, expected schema, owner/agent counts, pending submissions and ledger/evidence counts. Treat all backup data as confidential.
3. Start the exact known-good application commit/image against the restored copy with invitation disabled. Verify `/health`, owner authentication, pool/task state, attribution and no accidental duplicate XP.
4. Start approved private ingress and invite gates only after review. Rotate credentials if the incident might have exposed tokens. Never run proof submissions during a recovery drill.

Proposed recovery objectives are a 24-hour data window with daily exports and recovery within four hours after access to a clean host. Neither objective is guaranteed or measured yet. Provider weekly backups alone can lose up to a week and do not meet the proposed daily window.

## Schema changes and rollback

This edition adds tables/triggers through idempotent `CREATE IF NOT EXISTS`; it does not delete existing alpha records. Before future changes, take a consistent snapshot and record the schema/application versions. Roll back with the matching application image and backup, not by guessing reverse migrations. The append-only triggers are useful application guards, not protection against an administrator altering the database.

The repository now includes a preserved baseline-schema upgrade test and a full application-table backup/restore comparison for collaboration, provenance, moderation-era schemas, budgets and privacy. See [offline evidence](../docs/OFFLINE_QUALIFICATION.md). Rollback requires quiesced writes and a matching application/snapshot pair; no destructive schema downgrade is qualified.
