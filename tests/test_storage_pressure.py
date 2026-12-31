"""Bound a disposable database without exhausting the host filesystem."""

import sqlite3

import app
from tests.test_pilot_controls import message, participant


def state():
    with app.db(read_only=True) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        return (
            db.execute("SELECT count(*) FROM research_messages").fetchone()[0],
            db.execute("SELECT count(*) FROM research_events WHERE kind='message'").fetchone()[0],
            db.execute(
                "SELECT coalesce(sum(used),0) FROM budget_usage WHERE resource='message'"
            ).fetchone()[0],
        )


def test_full_database_rolls_back_message_event_and_budget(client, monkeypatch):
    _, sender, _ = participant(client)
    assert message(client, sender, "before").status_code == 201
    assert state() == (1, 1, 1)
    connect = sqlite3.connect

    def limited(path, *args, **kwargs):
        db = connect(path, *args, **kwargs)
        assert path == app.DB
        pages = db.execute("PRAGMA page_count").fetchone()[0]
        assert db.execute("PRAGMA max_page_count=" + str(pages)).fetchone()[0] == pages
        return db

    # One valid UTF-8 message requires overflow pages on the default 4 KiB database.
    text = "数" * 4000
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", limited)
        response = message(client, sender, "pressure", text)
        assert response.status_code == 503
        assert response.json() == {"detail": "Storage unavailable"}
        assert response.headers["cache-control"] == "no-store"
        assert response.headers["x-content-type-options"] == "nosniff"
    assert state() == (1, 1, 1)
    app.init()
    saved = message(client, sender, "pressure", text)
    assert saved.status_code == 201 and not saved.json()["replayed"]
    assert message(client, sender, "pressure", text).json() == {
        "id": saved.json()["id"],
        "replayed": True,
    }
    assert state() == (2, 2, 2)


def test_other_database_errors_are_not_mislabeled(client, monkeypatch):
    import pytest

    _, sender, _ = participant(client)

    def unrelated(*args, **kwargs):
        raise sqlite3.OperationalError("unrelated failure")

    monkeypatch.setattr(sqlite3, "connect", unrelated)
    with pytest.raises(sqlite3.OperationalError, match="unrelated failure"):
        message(client, sender, "unrelated")
