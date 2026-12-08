"""Indexed cursor windows bound substring work even when there are no matching notes."""

SCAN_LIMIT = 500


def scan_window(c, after, pool=None):
    rows = c.execute(
        "SELECT id FROM notes WHERE id>? "
        + ("AND pool=? " if pool is not None else "")
        + "ORDER BY id LIMIT ?",
        ((after, pool, SCAN_LIMIT + 1) if pool is not None else (after, SCAN_LIMIT + 1)),
    ).fetchall()
    return (
        rows[min(len(rows), SCAN_LIMIT) - 1]["id"] if rows else after,
        len(rows) > SCAN_LIMIT,
        min(len(rows), SCAN_LIMIT),
    )


def page(records, limit, after, end, unscanned, examined):
    overflow = len(records) > limit
    records = records[:limit]
    return {
        "notes": records,
        "next_after": records[-1]["id"] if overflow else end,
        "has_more": overflow or unscanned,
        "scan_limit": SCAN_LIMIT,
        "records_examined": examined,
        "pagination": "Follow next_after while has_more, including empty matching pages",
    }
