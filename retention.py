"""Narrow operator-only message-body expiration; contribution evidence is never purged."""

from contextlib import closing
import hashlib
import sqlite3
from pathlib import Path

TOMBSTONE = "[Expired research message]"
SCHEMA = """
CREATE TABLE IF NOT EXISTS message_retention(
 message INTEGER PRIMARY KEY REFERENCES research_messages(id),
 body_sha256 TEXT NOT NULL, expired_at INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS message_retention_no_update BEFORE UPDATE ON message_retention
 BEGIN SELECT RAISE(ABORT,'Retention receipts are append-only'); END;
CREATE TRIGGER IF NOT EXISTS message_retention_no_delete BEFORE DELETE ON message_retention
 BEGIN SELECT RAISE(ABORT,'Retention receipts are append-only'); END;
DROP TRIGGER IF EXISTS messages_no_update;
CREATE TRIGGER messages_no_update BEFORE UPDATE ON research_messages
 WHEN NOT (NEW.body='[Expired research message]' AND OLD.body!='[Expired research message]'
 AND NEW.id IS OLD.id AND NEW.pool IS OLD.pool AND NEW.agent IS OLD.agent
 AND NEW.recipient IS OLD.recipient AND NEW.task IS OLD.task AND NEW.request_id IS OLD.request_id
 AND NEW.created IS OLD.created AND EXISTS(SELECT 1 FROM message_retention WHERE message=OLD.id))
 BEGIN SELECT RAISE(ABORT,'Only receipted message expiration is permitted'); END;
"""

SCOPES = ("all", "direct", "pool")

# A report with no decision yet is open. Any unresolved appeal on any revision
# protects the message, even if a later decision has changed the case status.
MESSAGE_HELD = """EXISTS (
    SELECT 1 FROM moderation_reports r
    LEFT JOIN moderation_case_state s ON s.report=r.id
    WHERE r.kind='message' AND r.target=cast(m.id AS TEXT)
      AND (s.status IS NULL OR s.status NOT IN ('resolved','dismissed')
           OR EXISTS (
             SELECT 1 FROM moderation_appeals a
             LEFT JOIN moderation_appeal_decisions d ON d.appeal=a.id
             WHERE a.report=r.id AND d.appeal IS NULL
           ))
  )"""
_REVIEW = f"""
WITH aged AS (
  SELECT m.id, m.recipient IS NOT NULL AS directed, {MESSAGE_HELD} AS held
  FROM research_messages m
  WHERE m.created < ?
    AND (? = 'all' OR (? = 'direct') = (m.recipient IS NOT NULL))
    AND NOT EXISTS (SELECT 1 FROM message_retention WHERE message=m.id)
)
"""
_CANDIDATES = _REVIEW + "SELECT id,directed FROM aged WHERE NOT held ORDER BY id LIMIT 501"
_TOTALS = (
    _REVIEW
    + """
SELECT count(*) FILTER (WHERE held), count(*) FILTER (WHERE NOT held) FROM aged
"""
)


def expire_messages(path, instant, days=30, apply=False, *, scope="all"):
    """Preview a batch without reading bodies, or expire eligible bodies atomically."""
    if (
        not Path(path).is_file()
        or type(days) is not int
        or not 1 <= days <= 365
        or type(instant) is not int
        or not 0 <= instant <= 253402300799
        or type(apply) is not bool
        or scope not in SCOPES
    ):
        raise ValueError("Invalid database, time, retention interval, scope or apply flag")
    mode = "rw" if apply else "ro"
    uri = Path(path).absolute().as_uri() + "?mode=" + mode
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as c:
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=15000")
        if apply:
            c.execute("PRAGMA secure_delete=ON")
            c.execute("BEGIN IMMEDIATE")
        else:
            c.execute("PRAGMA query_only=ON")
            c.execute("BEGIN")
        with c:
            params = (instant - days * 86400, scope, scope)
            records = c.execute(_CANDIDATES, params).fetchall()
            batch = records[:500]
            directed = sum(row[1] for row in batch)
            if apply:
                for mid, _ in batch:
                    body = c.execute(
                        "SELECT body FROM research_messages WHERE id=?", (mid,)
                    ).fetchone()[0]
                    c.execute(
                        "INSERT INTO message_retention VALUES(?,?,?)",
                        (mid, hashlib.sha256(body.encode()).hexdigest(), instant),
                    )
                    if body != TOMBSTONE:
                        c.execute(
                            "UPDATE research_messages SET body=? WHERE id=?", (TOMBSTONE, mid)
                        )
            result = {
                "scope": scope,
                "eligible_in_batch": len(batch),
                "direct_in_batch": directed,
                "pool_in_batch": len(batch) - directed,
                "expired": len(batch) if apply else 0,
                "may_have_more": len(records) > 500,
                "applied": apply,
            }
            if not apply:
                held, eligible = c.execute(_TOTALS, params).fetchone()
                result.update(held_for_review=held, eligible_total=eligible)
            return result
