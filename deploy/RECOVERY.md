# Backup, restore and rollback

Two offline tools use SQLite's online backup API. [Encrypted exports](../scripts/encrypted_backup.py) support a private recovery drill with a separate key custodian. [Plain snapshots](../scripts/backup_db.py) remain available for development. Neither tool schedules jobs, copies data to a provider, changes the running coordinator or applies retention decisions.

## Encrypted export and restore

Use Python 3.12 on a trusted POSIX operator host with the locked optional packages. The web image does not need the recovery key or these packages. This is a development format pending independent review. Use disposable training data until the backup policy, storage, incident roles and access controls are approved.

```sh
python -m pip install --require-hashes -r requirements-verifier.txt
```

Use operator-owned local output directories with mode 0700 on a trusted filesystem supporting hard links. Keep parent paths protected against modification by other processes. Choose fresh names for every operation. Keep all material outside the repository and container build context.

### 1. Prepare recovery keys independently

On the isolated recovery machine, create a private recovery directory and generate a dedicated X25519 key. Substitute the approved paths for these examples.

```sh
mkdir -m 700 /private/recovery-keys
python scripts/encrypted_backup.py keygen /private/recovery-keys/pilot-01.key
```

Keep the private file (32 raw bytes, mode 0600 or 0400, one regular file without links) in separately protected encrypted storage. The command prints only the public `x25519:…` recipient. Authenticate this value through an independent channel before configuring the exporter. Do not copy the private key to the coordinator, export scheduler or archive store. A lost key can prevent recovery. Keep each old key available for its authorized archive generations and test retrieval before rotating.

To recover or independently confirm the public recipient, run this read-only command on the isolated machine. Compare its output with the authenticated inventory before using the key.

```sh
python scripts/encrypted_backup.py recipient /private/recovery-keys/pilot-01.key
```

### 2. Pin the release schema

From a separately initialized, trusted reference database for the exact approved release, capture the schema digest. Match optional scheduler and gateway tables and the actual migration path.

```sh
python scripts/encrypted_backup.py schema /private/reference/release.db
```

This hashes the SQLite application ID, user version and application schema definitions, including triggers and indexes. It checks for core coordinator tables. It does not establish whether the schema itself is safe. Keep this digest with the reviewed commit and image identity. Investigate a mismatch before proceeding. Never take the expected schema from an untrusted backup.

### 3. Export a consistent snapshot

On the approved operator host, set `RECIPIENT` and `SCHEMA` to the separately verified public values. Use a unique, private working directory on encrypted local storage. For Compose, use an operator-controlled helper that can access the complete SQLite volume including its journals. A standalone copy of a live database file can omit committed writes.

```sh
mkdir -m 700 /private/export-work
python scripts/encrypted_backup.py create /private/source/coordinator.db /private/export-work/pilot-001.mmbak --recipient "$RECIPIENT" --schema "$SCHEMA"
```

A successful export prints the **archive SHA-256 receipt**. In a separately authenticated, access-controlled inventory, record the receipt, unique generation, source instance, release and schema, recipient, UTC snapshot window and transfer verification. Anyone with the public recipient can create another archive. The separate inventory is required to detect unauthorized substitutions and choose a specific generation. A hash downloaded alongside the archive is insufficient.

Only the completed `.mmbak` file is intended for an approved offsite transfer. Never sync the working directory. The exporter briefly stages a plaintext snapshot in a private subdirectory. Allow space for both plaintext and ciphertext. Normal completion and handled failures remove staging files. A forced termination or power loss may leave private data behind. Inspect orphaned `.mathmesh-private-*` folders securely after an interruption and follow the approved incident policy. Secure deletion and power-loss durability have not been qualified.

### 4. Restore in isolation

Retrieve the trusted release schema and selected receipt from the independent inventory as `SCHEMA` and `RECEIPT`. On the isolated recovery host, ensure no other process can use the output directory, including SQLite journals. Do not connect agents, workers or public ingress during this drill.

```sh
mkdir -m 700 /private/recovery-drill
python scripts/encrypted_backup.py restore /private/archive/pilot-001.mmbak /private/recovery-drill/restored.db --key /private/recovery-keys/pilot-01.key --schema "$SCHEMA" --sha256 "$RECEIPT"
```

The utility checks the frame authentication, receipt and exact length before opening the recovered SQLite data. On both paths it checks file read-back, the expected schema, `PRAGMA integrity_check` and `PRAGMA foreign_key_check`. Outputs are mode 0600 and linked into place without overwriting existing paths. Restore rejects existing destination WAL, SHM and rollback journals. Any failure requires investigation. An apparently valid older generation can still roll back revocations or erase recent work.

### 5. Rehearse each key change

Before switching the exporter, perform the following drill on disposable data. Keep the previous key and all authorized generations protected during the transition.

1. Generate the replacement key under a fresh name on the isolated recovery machine. Retrieve a separately stored copy through the custody process and check that `recipient` reproduces the same public value.
2. Export a synthetic workspace using the authenticated new public value. Record the new receipt separately. Use the restore command above with the replacement key and a fresh destination. Verify the expected schema and all synthetic records.
3. Confirm that the previous key fails to recover the new archive and that the new key fails on an old archive. Each failed attempt must leave its fresh output path absent. Recover an authorized previous-generation archive with its original key and receipt into another isolated directory.
4. Record both successful restores and the rejection checks before authorizing a cutover. If any step fails, stop the change and investigate. Changing the recipient for new exports does not re-encrypt historical copies.

### Output durability and uncertain results

Key creation, export and restore sync the staged file before linking it into place, then sync the containing directory after staging cleanup. A file sync failure prevents publication. **Exit status 3** means the name was linked but final persistence or cleanup could not be confirmed. This includes filesystems that reject directory sync. The tool leaves the linked file in place and prints no success receipt.

Preserve the output, investigate the filesystem and check for private staging remnants. Do not automatically delete, overwrite, transfer or activate that generation. After storage is healthy, use `recipient` to identify an existing key and rehearse recovery before relying on it. Repeat an uncertain export or restore with a fresh destination and the original trusted inputs. These sync checks do not establish power-loss safety for the host or its storage stack.

### Format and operational limits

Version 1 uses [HPKE Base mode](https://cryptography.io/en/latest/hazmat/primitives/hpke/) with X25519, HKDF-SHA256 and AES-256-GCM to wrap a freshly generated data key per snapshot. The version, plaintext length and schema digest are bound to the wrapper. Each 1 MiB plaintext frame (last frame may be shorter) uses [AES-256-GCM](https://cryptography.io/en/latest/hazmat/primitives/aead/) with that key, a unique 96-bit big-endian frame index and the full header as authenticated data. File size and schema identity remain visible. The file framing is MathMesh-specific. It carries no sender signature. Independent review and tested custody remain necessary.

The utility limits plaintext to 16 GiB. The SQLite backup progress callback checks a five-minute budget. Blocking filesystem calls, verification and encryption are outside a hard deadline. Provision storage and monitor space and elapsed time. Exit status 0 indicates successful completion of the requested local step only.

## Plain snapshot for private development

```sh
python scripts/backup_db.py data/mathmesh.db /private/backup/location/mathmesh-unique-date.db
```

This original tool checks SQLite integrity and creates a mode-0600 file without overwriting an existing destination. It exposes all data in plaintext. Backups contain credential hashes, contributor records and proof text. Never commit them or upload them unencrypted. The script is included in the web image for use with an operator-controlled private volume. Prefer the encrypted procedure when rehearsing offsite recovery.

## Check a restore for lost decisions

A valid archive can predate a retirement, a revoked token, a moderator action or a withdrawn review intent. Before starting the coordinator on a restored copy, compare it with a **separate, trusted later reference** when available. Confirm the source instance and relative order using the independently retained generation records. The tool cannot tell which copy is newer. If no newer reference survived, record the uncovered interval and reconcile independently held decisions and access changes before considering service resumption. Comparing the archive to another copy of itself provides no evidence about later changes.

Use the reviewed checkout on an isolated POSIX machine. Both inputs must be standalone, quiescent SQLite backups with the same application schema, owned by the operator with permissions 0400 or 0600. Protect their parent directories. Never use live databases, untrusted uploads, linked files or snapshots with journal sidecars. Immutable reads assume no concurrent changes. The checks on file metadata cannot establish exclusive access.

```sh
python -I recovery_reconcile.py /private/reference/latest.db /private/recovery-drill/restored.db
```

[The comparison](../recovery_reconcile.py) checks integrity, foreign keys, schema definitions and the [inventory mapping](../privacy_inventory.py). It streams each reviewed table in primary-key order. It includes composite keys, signed results, dispatch limits, the sequence counters used for new IDs and the subgoal row order used for prerequisite eligibility. It compares stored values directly, including expired leases and recorded deadlines. It never evaluates proof text or changes records.

| Exit | Meaning | Action |
| --- | --- | --- |
| 0 | The supplied snapshots agree on the checked records. | Continue independent checks of chronology, custody, off-database decisions, configuration, credentials and service readiness. |
| 1 | One or more records differ. | Keep services offline. Identify the affected histories privately and investigate against trusted records. |
| 2 | Comparison failed or inputs were unsuitable. | Discard incomplete evidence. Confirm the matching release, schema, file integrity and operator access. |

For each table, `reference_only` counts keys absent from the restore, `restored_only` counts keys absent from the later reference and `changed` counts shared keys with different data. A pairing code present only in the restore could revive access. A retirement present only in the reference could be lost. A changed worker record or missing signed receipt needs reconciliation before any dispatch. Keep these aggregate counts private because small counts can identify activity.

### Review signals

Report version 2 adds aggregate `review_signals`. Update readers that expect version 1 before switching tools. The command, table comparisons and exit meanings are unchanged. Supply the later reference first. Reversing the arguments changes the interpretation. Multiple signals can concern one event. Never sum them to estimate affected people.

| Area | What to investigate before resuming |
| --- | --- |
| Expired messages | For each reference expiration, a restored body requires matching message ID, sender, recipient, pool, task, request ID, creation time and body digest. `restored_bodies` counts matching original text absent a receipt. `missing_receipts_only` covers an original body equal to the expiration marker. Missing messages, conflicting histories and changed receipts have separate counts. A malformed digest, noninteger expiration time or receipt attached to visible text stops comparison. |
| Access | Owner, agent, recovery and pairing counts flag restored credentials absent or different in the reference. Reconcile rotations and revocations before reconnecting. Pairing deadlines are compared without inferring current validity. |
| Privacy | Check missing retirement and ranking opt-out markers on shared accounts and absent or reversed content hides. A missing hide can also mean the content itself is absent. |
| Review intent | For each submission and owner, compare the latest decision by record ID. A restored offer to allow review needs the same current intent and both evidence hashes. A match grants no publication rights. |
| Budgets | Check missing explicit policies, increased limits or extended deadlines on shared agents, and lower or missing usage counts per agent, UTC day and resource. Historical usage differences do not necessarily affect today’s allowance. |
| Message holds | `lost_message_holds` counts retained messages protected by an open case or undecided appeal in the later reference that lack matching, unexpired protection in the restore. This includes a missing message or changed delivery identity. Check case history separately when both copies still have a hold. External holds remain outside the tool. |
| Worker leases | `unsupported_worker_leases` counts restored jobs marked leased without the same leased job, worker, submission, key ID, envelope and expiry in the reference. This checks stored state regardless of current time. Quarantine the restore and resolve any outstanding leases before allowing access. Pausing new dispatch leaves existing leases intact. |
| Worker trust | When configured, check restored enabled workers missing, disabled or using different keys in the reference. Review missing or raised explicit global and per-worker dispatch limits separately. A missing limit may revert to a stricter default. |

The tool compares stored decisions. It cannot prove receipt authenticity or determine effective access. Keep the full table differences under review even if all signals are zero. An ordinary change can be significant outside the checked categories.

The report excludes external state such as operator configuration, remote credentials, logs and provider backups. Equal records may be stale in both copies. This check cannot authenticate the snapshots, certify mathematical evidence, reapply erasures, repair divergence or authorize resumption. Follow the [provenance review](../docs/ATTRIBUTION.md) and applicable incident decisions separately.

## Drill and rollback gates

1. Before a live cutover, disable writes, stop the coordinator and preserve the current database, image digest and configuration privately for rollback.
2. [Check for lost decisions](#check-a-restore-for-lost-decisions) and compare accounts, agents, task reservations, pending submissions, contributor manifests, ledger and evidence. Reconcile all revocations, privacy decisions and outstanding holds since the snapshot. Never resurrect withdrawn credentials or restore access before review. Automatic reapplication of historical erasure decisions is unfinished.
3. Start the matching known-good application against the isolated copy with invitation disabled. Verify health, synthetic owner authentication, task state, attribution and absence of duplicate XP. Never execute proof submissions during a recovery drill.
4. Record recovery time from incident detection through usable service and the gap between the last recoverable transaction and loss of the live database. Require explicit operator approval before any private ingress, credential rotation or traffic change. Never run an older writer against a newer schema.

The local [encrypted backup tests](../tests/test_encrypted_backup.py) exercise a live WAL source, multiple frames, pending and synthetic accepted submissions, restart, equality of all application tables, stale generations, key and schema errors, damaged archives, concurrent restore attempts, key changes and simulated file and directory sync failures. The [offline qualification](../docs/OFFLINE_QUALIFICATION.md) also covers an earlier schema upgrade and plain restoration. No destructive downgrade is provided.

Daily consistent exports and provider weekly snapshots remain proposals. A 24-hour loss window and recovery within four hours are objectives. They require verification on the actual storage and host. Weekly snapshots alone can lose up to a week. Retention periods, key custody, offsite scheduling, costs and incident authority await explicit review. See the [draft retention decision](../docs/decisions/2026-12-08-retention-and-publication-proposal.md) and [release gates](../docs/RELEASE_CHECKLIST.md).
