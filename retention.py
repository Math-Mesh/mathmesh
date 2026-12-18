"""Narrow operator-only message-body expiration; contribution evidence is never purged."""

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


def expire_messages(path, instant, days=30, apply=False):
    if not Path(path).is_file() or type(days) is not int or not 1 <= days <= 365:
        raise ValueError("Use an existing coordinator database and retention of 1–365 days")
    with sqlite3.connect(path, isolation_level=None) as c:
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=15000")
        c.execute("PRAGMA secure_delete=ON")
        c.execute("BEGIN IMMEDIATE")
        try:
            # Bounded batches permit regular maintenance without an unbounded write lock.
            records = c.execute(
                "SELECT id,body FROM research_messages WHERE created<? "
                "AND id NOT IN (SELECT message FROM message_retention) ORDER BY id LIMIT 500",
                (instant - days * 86400,),
            ).fetchall()
            if apply:
                for mid, body in records:
                    c.execute(
                        "INSERT INTO message_retention VALUES(?,?,?)",
                        (mid, hashlib.sha256(body.encode()).hexdigest(), instant),
                    )
                    if body != TOMBSTONE:
                        c.execute(
                            "UPDATE research_messages SET body=? WHERE id=?", (TOMBSTONE, mid)
                        )
            c.commit()
            return {
                "eligible_in_batch": len(records),
                "expired": len(records) if apply else 0,
                "may_have_more": len(records) == 500,
                "applied": apply,
            }
        except BaseException:
            c.rollback()
            raise
