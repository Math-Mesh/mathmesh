"""Private operational metrics from one trusted, standalone coordinator snapshot."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from privacy_inventory import InventoryError, _check_schema, _snapshot_identity


class MetricsError(ValueError):
    """Fixed errors only; never include paths or database content."""


MAX_WINDOW = 366 * 86400
MAX_TIMESTAMP = 253402300799

# Do not query private communication, identity names, proof text or credentials.
# A verification record counts only with concordant state and training credit.
_BRANCHES = """
SELECT count(*) AS recorded,
       count(CASE WHEN creator != reporter THEN 1 END) AS cross_agent,
       count(CASE WHEN created >= 0 AND created <= reported_at THEN 1 END)
           AS elapsed_samples,
       coalesce(sum(CASE WHEN created >= 0 AND created <= reported_at
                         THEN reported_at - created END), 0) AS elapsed_total_seconds
FROM research_subgoals
WHERE status='reported' AND reporter IS NOT NULL
  AND reported_at >= :start AND reported_at < :end
"""

_VERIFICATIONS = """
WITH observed AS (
  SELECT s.status, s.created AS submitted_at, v.created AS verified_at,
         v.result, t.id AS task,
         a.submission IS NOT NULL AS archived,
         m.submission IS NOT NULL AS manifested,
         coalesce(s.status='verified' AND v.result='verified'
           AND p.kind='training' AND l.kind='training_proof'
           AND l.agent=s.agent AND l.pool=t.pool AND l.xp>0, 0) AS verified_training,
         s.status='rejected' AND v.result='rejected' AND l.submission IS NULL
           AS rejected
  FROM verification_events v
  JOIN submissions s ON s.id=v.submission
  LEFT JOIN tasks t ON t.id=s.task
  LEFT JOIN pools p ON p.id=t.pool
  LEFT JOIN ledger l ON l.submission=s.id
  LEFT JOIN compiler_archives a ON a.submission=s.id
  LEFT JOIN contribution_manifests m ON m.submission=s.id
  WHERE v.created >= :start AND v.created < :end
)
SELECT count(*) AS events,
       count(CASE WHEN verified_training THEN 1 END) AS verified_training,
       count(DISTINCT CASE WHEN verified_training THEN task END) AS distinct_training_tasks,
       count(CASE WHEN rejected THEN 1 END) AS rejected,
       count(CASE WHEN NOT verified_training AND NOT rejected THEN 1 END)
           AS other_or_inconsistent,
       count(CASE WHEN verified_training AND archived THEN 1 END)
           AS verified_with_archive_record,
       count(CASE WHEN verified_training AND manifested THEN 1 END)
           AS verified_with_manifest_record,
       count(CASE WHEN verified_training AND submitted_at >= 0
                  AND submitted_at <= verified_at THEN 1 END) AS elapsed_samples,
       coalesce(sum(CASE WHEN verified_training AND submitted_at >= 0
                         AND submitted_at <= verified_at
                         THEN verified_at - submitted_at END), 0) AS elapsed_total_seconds
FROM observed
"""


def _window(start, end):
    if (
        type(start) is not int
        or type(end) is not int
        or not 0 <= start < end <= MAX_TIMESTAMP
        or end - start > MAX_WINDOW
    ):
        raise MetricsError("invalid_window")


def _counts(db, query, window):
    result = dict(db.execute(query, window).fetchone())
    if any(type(value) is not int or value < 0 for value in result.values()):
        raise MetricsError("invalid_metric")
    return result


def _elapsed(counts):
    samples = counts["elapsed_samples"]
    total = counts["elapsed_total_seconds"]
    if samples == 0:
        return None
    # Integer floor rather than serializing floating-point estimates.
    return total // samples


def report(snapshot, start, end):
    """Report retained operational activity with UTC half-open timestamp windows."""
    _window(start, end)
    window = {"start": start, "end": end}
    try:
        path = Path(snapshot).absolute()
        identity = _snapshot_identity(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            _check_schema(db)
            if (
                tuple(db.execute("PRAGMA quick_check").fetchone()) != ("ok",)
                or db.execute("PRAGMA foreign_key_check").fetchone() is not None
            ):
                raise MetricsError("snapshot_consistency_failure")
            incoming = _counts(
                db,
                """
                SELECT
                  (SELECT count(*) FROM research_subgoals
                   WHERE created >= :start AND created < :end) AS branch_proposals,
                  (SELECT count(*) FROM submissions
                   WHERE created >= :start AND created < :end) AS proof_submissions
                """,
                window,
            )
            branches = _counts(db, _BRANCHES, window)
            verification = _counts(db, _VERIFICATIONS, window)
        if _snapshot_identity(path) != identity:
            raise MetricsError("snapshot_changed")
    except MetricsError:
        raise
    except (InventoryError, OSError, sqlite3.Error, TypeError, ValueError, OverflowError):
        raise MetricsError("unsafe_unavailable_or_unsupported_snapshot") from None

    branches["elapsed_mean_seconds_floor"] = _elapsed(branches)
    verification["elapsed_mean_seconds_floor"] = _elapsed(verification)
    return {
        "version": 1,
        "scope": "private_retained_operational_activity",
        "window_utc_epoch_seconds": {"start_inclusive": start, "end_exclusive": end},
        "incoming": incoming,
        "unverified_branch_reports": branches,
        "verification_records": verification,
        "read_only": True,
        "scientific_impact_measured": False,
        "research_hours_measured": False,
        "individual_credit_calculated": False,
        "publication_authorized": False,
    }


def main():
    if len(sys.argv) != 4 or any(arg.startswith("-") for arg in sys.argv[1:]):
        print(
            "Usage: python -I research_metrics.py SNAPSHOT START_EPOCH END_EPOCH", file=sys.stderr
        )
        return 2
    try:
        start, end = (int(arg) for arg in sys.argv[2:])
        result = report(sys.argv[1], start, end)
    except MetricsError as error:
        print(str(error), file=sys.stderr)
        return 2
    except ValueError:
        print("invalid_window", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
