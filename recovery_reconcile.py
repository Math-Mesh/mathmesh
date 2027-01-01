"""Compare a restored private coordinator snapshot with a later trusted standalone copy."""

from contextlib import closing, contextmanager
import hashlib
import json
import re
from pathlib import Path
import sqlite3
import sys

if __name__ == "__main__" and sys.flags.isolated:
    # In isolated mode load the reviewed sibling module from this checkout only.
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from retention import MESSAGE_HELD, TOMBSTONE
from privacy_inventory import (
    _check_schema,
    _COLUMNS,
    _OPTIONAL,
    _snapshot_identity,
)


class ReconciliationError(ValueError):
    """Only fixed reason codes may reach an operator report."""


@contextmanager
def _snapshot(path):
    uri = path.as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        tables = _check_schema(db)
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ReconciliationError("integrity_failure")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ReconciliationError("foreign_key_failure")
        yield db, tables


def _schema(db):
    # Compare DDL (including triggers, views and indexes) independently of page layout.
    return (
        db.execute("PRAGMA application_id").fetchone(),
        db.execute("PRAGMA user_version").fetchone(),
        db.execute("PRAGMA encoding").fetchone(),
        tuple(db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name")),
    )


def _key(db, table):
    if table == "sqlite_sequence":
        # The high-water mark affects the next ID even when all current rows match.
        return [(0, str)]
    fields = db.execute(
        "SELECT cid,type FROM pragma_table_xinfo(?) WHERE pk>0 ORDER BY pk", (table,)
    )
    types = {"INTEGER": int, "TEXT": str}
    key = [(index, types[kind]) for index, kind in fields]
    if not key:
        raise ReconciliationError("missing_primary_key")
    return key


def _rows(db, table, key):
    # Table names come from the reviewed application mapping. Use column positions
    # for the sort, never identifiers or expressions from a database string.
    order = ",".join(str(index + 1) for index, _ in key)
    # The proposal dependency trigger uses insertion order for this table.
    extra = ",rowid" if table == "research_subgoals" else ""
    cursor = db.execute(f'SELECT *{extra} FROM "{table}" ORDER BY {order}')
    previous = None
    for row in cursor:
        if not all(type(row[index]) is kind for index, kind in key):
            raise ReconciliationError("invalid_record_key")
        identity = tuple(row[index] for index, _ in key)
        if previous is not None and identity <= previous:
            raise ReconciliationError("ambiguous_record_order")
        previous = identity
        yield identity, row


def _compare(reference, restored, table):
    key = _key(reference, table)
    left = _rows(reference, table, key)
    right = _rows(restored, table, key)
    counts = {"reference_only": 0, "restored_only": 0, "changed": 0, "unchanged": 0}
    for a, b in _merge(left, right):
        if b is None:
            counts["reference_only"] += 1
        elif a is None:
            counts["restored_only"] += 1
        else:
            same = all(type(x) is type(y) and x == y for x, y in zip(a, b, strict=True))
            counts["unchanged" if same else "changed"] += 1
    return counts


def _aligned(reference, restored, query, width=1):
    """Merge two ordered projections without retaining account or message lists."""

    def ordered(db):
        previous = None
        for row in db.execute(query):
            key = row[:width]
            if previous is not None and key <= previous:
                raise ReconciliationError("ambiguous_record_order")
            previous = key
            yield key, row[width:]

    left, right = ordered(reference), ordered(restored)
    yield from _merge(left, right)


def _merge(left, right):
    a, b = next(left, None), next(right, None)
    while a is not None or b is not None:
        if b is None or (a is not None and a[0] < b[0]):
            yield a[1], None
            a = next(left, None)
        elif a is None or b[0] < a[0]:
            yield None, b[1]
            b = next(right, None)
        else:
            yield a[1], b[1]
            a, b = next(left, None), next(right, None)


def _expiry_signals(reference, restored):
    counts = dict(
        missing_messages=0,
        restored_bodies=0,
        conflicting_messages=0,
        missing_receipts_only=0,
        changed_receipts=0,
    )
    query = """
        SELECT m.id,m.pool,m.agent,m.recipient,m.task,m.request_id,m.created,m.body,
               r.body_sha256,r.expired_at
        FROM research_messages m LEFT JOIN message_retention r ON r.message=m.id
        ORDER BY m.id
    """
    for current, old in _aligned(reference, restored, query):
        for row in (current, old):
            if (
                row
                and row[-2] is not None
                and (
                    row[-3] != TOMBSTONE
                    or not isinstance(row[-2], str)
                    or not re.fullmatch("[0-9a-f]{64}", row[-2])
                    or type(row[-1]) is not int
                )
            ):
                raise ReconciliationError("invalid_expiration_receipt")
        if not current or current[-2] is None:
            continue
        if not old:
            counts["missing_messages"] += 1
        elif current[:-3] != old[:-3]:
            counts["conflicting_messages"] += 1
        elif old[-2] is not None:
            counts["changed_receipts"] += current[-2:] != old[-2:]
        elif (
            not isinstance(old[-3], str)
            or hashlib.sha256(old[-3].encode()).hexdigest() != current[-2]
        ):
            counts["conflicting_messages"] += 1
        elif old[-3] == TOMBSTONE:
            # A participant can send the exact marker as ordinary text.
            counts["missing_receipts_only"] += 1
        else:
            counts["restored_bodies"] += 1
    return counts


def _review_signals(reference, restored, tables):
    """Directional indicators for manual review, independent of the wall clock."""

    def pairs(query, width=1):
        return _aligned(reference, restored, query, width)

    flags = _expiry_signals(reference, restored)
    # Compare retained, protected message identities independently of the age cutoff.
    held = f"""
        SELECT m.id,m.agent,m.pool,m.recipient,m.task,m.request_id,m.created
        FROM research_messages m
        WHERE {MESSAGE_HELD}
          AND NOT EXISTS (SELECT 1 FROM message_retention WHERE message=m.id)
        ORDER BY m.id
    """
    flags["lost_message_holds"] = sum(
        current is not None and current != old for current, old in pairs(held)
    )
    for name, query in (
        ("owner_credentials", "SELECT id,secret FROM owners ORDER BY id"),
        ("agent_credentials", "SELECT id,secret FROM agents ORDER BY id"),
        (
            "recovery_credentials",
            "SELECT owner,secret,generation FROM owner_recovery ORDER BY owner",
        ),
        ("pairing_records", "SELECT code,owner,expires FROM pairs ORDER BY code"),
    ):
        flags[name] = sum(old is not None and old != current for current, old in pairs(query))

    owners = """
        SELECT o.id, t.owner IS NOT NULL, coalesce(p.hide_rankings,0)
        FROM owners o LEFT JOIN owner_retirements t ON t.owner=o.id
        LEFT JOIN owner_privacy p ON p.owner=o.id ORDER BY o.id
    """
    flags.update(lost_retirements=0, lost_ranking_opt_outs=0)
    for current, old in pairs(owners):
        if current and old:
            flags["lost_retirements"] += current[0] == 1 and old[0] == 0
            flags["lost_ranking_opt_outs"] += current[1] == 1 and old[1] == 0

    controls = "SELECT kind,target,hidden FROM content_controls ORDER BY kind,target"
    flags["lost_hides"] = sum(
        current == (1,) and old in (None, (0,)) for current, old in pairs(controls, 2)
    )
    budgets = """
        SELECT a.id,b.message_limit,b.submission_limit,b.expires_at
        FROM agents a LEFT JOIN agent_budgets b ON b.agent=a.id ORDER BY a.id
    """
    flags["looser_budgets"] = sum(
        current is not None
        and old is not None
        and current[2] is not None
        and (old[2] is None or any(x > y for x, y in zip(old, current, strict=True)))
        for current, old in pairs(budgets)
    )
    intents = """
        SELECT i.submission,i.owner,i.intent,i.manifest_sha256,i.artifact_sha256
        FROM publication_intents i WHERE i.id=(
          SELECT max(j.id) FROM publication_intents j
          WHERE j.submission=i.submission AND j.owner=i.owner
        ) ORDER BY i.submission,i.owner
    """
    flags["unsupported_review_intents"] = sum(
        old is not None and old[0] == "allow_review" and old != current
        for current, old in pairs(intents, 2)
    )
    usage = "SELECT agent,day,resource,used FROM budget_usage ORDER BY agent,day,resource"
    flags["lower_usage_counters"] = sum(
        current is not None and current[0] > (old[0] if old else 0)
        for current, old in pairs(usage, 3)
    )
    if "signed_workers" in tables:
        # A zero dispatch cap blocks new jobs but cannot invalidate a revived lease.
        leases = """
            SELECT id,submission,worker,key_id,envelope,expires
            FROM signed_jobs WHERE state='leased' ORDER BY id
        """
        flags["unsupported_worker_leases"] = sum(
            old is not None and old != current for current, old in pairs(leases)
        )
        workers = "SELECT id,enabled,public_key FROM signed_workers ORDER BY id"
        flags["unsupported_enabled_workers"] = sum(
            old is not None and old[0] == 1 and old != current for current, old in pairs(workers)
        )
    if "signed_dispatch_limits" in tables:
        limits = "SELECT scope,daily_limit FROM signed_dispatch_limits ORDER BY scope"
        flags["missing_or_raised_dispatch_caps"] = sum(
            current is not None and (old is None or old[0] > current[0])
            for current, old in pairs(limits)
        )
    return flags


def reconcile(reference, restored):
    """Compare private offline copies. The caller establishes trust, chronology and custody."""
    try:
        paths = (Path(reference).absolute(), Path(restored).absolute())
        identities = tuple(_snapshot_identity(path) for path in paths)
        if identities[0][:2] == identities[1][:2]:
            raise ReconciliationError("separate_snapshots_required")
        with _snapshot(paths[0]) as (left, tables), _snapshot(paths[1]) as (right, other):
            if tables != other or _schema(left) != _schema(right):
                raise ReconciliationError("schema_mismatch")
            names = sorted(name for name in _COLUMNS | _OPTIONAL if name in tables)
            counts = {name: _compare(left, right, name) for name in names}
            counts["sqlite_sequence"] = _compare(left, right, "sqlite_sequence")
            flags = _review_signals(left, right, tables)
        if identities != tuple(_snapshot_identity(path) for path in paths):
            raise ReconciliationError("snapshot_changed")
    except ReconciliationError:
        raise
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, OverflowError):
        raise ReconciliationError("unsafe_unavailable_or_unsupported_snapshot") from None
    different = any(
        row["reference_only"] or row["restored_only"] or row["changed"] for row in counts.values()
    )
    return {
        "version": 2,
        "review_signals": flags,
        "scope": "supplied_snapshots_only",
        "read_only": True,
        "resumption_authorized": False,
        "comparison": "different" if different else "equal",
        "tables": counts,
    }


def main():
    if len(sys.argv) != 3 or any(arg.startswith("-") for arg in sys.argv[1:]):
        print(
            "Usage: python -I recovery_reconcile.py TRUSTED_LATER.db RESTORED.db", file=sys.stderr
        )
        return 2
    try:
        result = reconcile(*sys.argv[1:])
    except ReconciliationError as error:
        print(str(error), file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return int(result["comparison"] != "equal")


if __name__ == "__main__":
    raise SystemExit(main())
