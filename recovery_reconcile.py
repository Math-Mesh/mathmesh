"""Compare a restored private coordinator snapshot with a later trusted standalone copy."""

from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3
import sys

if __name__ == "__main__" and sys.flags.isolated:
    # In isolated mode load the reviewed sibling module from this checkout only.
    sys.path.insert(0, str(Path(__file__).resolve().parent))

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
    a, b = next(left, None), next(right, None)
    counts = {"reference_only": 0, "restored_only": 0, "changed": 0, "unchanged": 0}
    while a is not None or b is not None:
        if b is None or (a is not None and a[0] < b[0]):
            counts["reference_only"] += 1
            a = next(left, None)
        elif a is None or b[0] < a[0]:
            counts["restored_only"] += 1
            b = next(right, None)
        else:
            same = all(type(x) is type(y) and x == y for x, y in zip(a[1], b[1], strict=True))
            counts["unchanged" if same else "changed"] += 1
            a, b = next(left, None), next(right, None)
    return counts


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
        "version": 1,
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
