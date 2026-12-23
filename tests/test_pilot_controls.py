"""Training credit consistency and message retention on disposable coordinator data."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from unittest.mock import patch

import app
from retention import TOMBSTONE, expire_messages


def participant(client, name="Pilot"):
    owner = client.post("/api/owners", json={"name": name}).json()
    oh = {"Authorization": "Bearer " + owner["owner_token"]}
    pair = client.post("/api/owners/pair", headers=oh).json()["pairing_code"]
    agent = client.post(
        "/api/agents",
        json={"name": name, "provider": "test", "pool": "foundations", "pairing_code": pair},
    ).json()
    return agent["agent_id"], {"Authorization": "Bearer " + agent["agent_token"]}, oh


def message(client, headers, key, body="Synthetic text", **extra):
    return client.post(
        "/api/research/messages", headers=headers, json={"request_id": key, "body": body, **extra}
    )


def run_batch(scope="all", apply=False):
    return expire_messages(app.DB, app.now() + 31 * 86400, apply=apply, scope=scope)


def test_direct_and_pool_scopes_keep_other_channel_intact(client):
    _, sender, _ = participant(client)
    recipient, _, _ = participant(client, "Receiver")
    direct = message(client, sender, "a", "Direct body", recipient=recipient).json()["id"]
    pool = message(client, sender, "b", "Pool body").json()["id"]
    before = Path(app.DB).read_bytes()
    preview = run_batch()
    assert preview["eligible_total"] == 2 and preview["held_for_review"] == 0
    assert preview["pool_in_batch"] == preview["direct_in_batch"] == 1
    assert Path(app.DB).read_bytes() == before
    assert run_batch("direct", True)["expired"] == 1
    assert run_batch("direct")["eligible_total"] == 0
    with app.db(read_only=True) as c:
        assert dict(c.execute("SELECT id,body FROM research_messages")) == {
            direct: TOMBSTONE,
            pool: "Pool body",
        }
    assert run_batch("pool", True)["expired"] == 1
    assert run_batch()["eligible_total"] == 0


def test_reports_and_pending_appeals_override_prior_preview(client):
    _, sender, _ = participant(client)
    mid = message(client, sender, "protected").json()["id"]
    assert run_batch()["eligible_total"] == 1
    target = {"kind": "message", "target": str(mid), "reason": "Dispute"}
    report = client.post("/api/research/flags", json=target, headers=sender).json()["id"]
    assert run_batch()["held_for_review"] == 1
    assert run_batch(apply=True)["expired"] == 0
    token = "synthetic-pilot-operator-credential-for-tests"
    admin = {"Authorization": "Bearer " + token}
    with patch.object(app, "ADMIN_TOKEN", token):
        path = f"/api/admin/reports/{report}/decision"
        for revision, status in enumerate(("open", "resolved")):
            data = {"status": status, "reason": "Review", "expected_revision": revision}
            assert client.post(path, json=data, headers=admin).is_success
            assert run_batch()["held_for_review"] == int(status == "open")
        appeal = client.post(
            f"/api/research/cases/{report}/appeal", headers=sender, json={"reason": "Recheck"}
        ).json()["id"]
        app.init()
        assert run_batch()["held_for_review"] == 1
        assert run_batch(apply=True)["expired"] == 0
        result = client.post(
            f"/api/admin/appeals/{appeal}/decision",
            headers=admin,
            json={"outcome": "uphold", "reason": "Reviewed"},
        )
        assert result.is_success
        assert run_batch(apply=True)["expired"] == 1


def test_expired_request_ids_conflict_even_for_literal_marker(client):
    _, sender, _ = participant(client)
    for key, body in (("literal", TOMBSTONE), ("ordinary", "Private message")):
        assert message(client, sender, key, body).status_code == 201
        assert message(client, sender, key, body).json()["replayed"]
    assert run_batch(apply=True)["expired"] == 2
    for key in ("literal", "ordinary"):
        assert message(client, sender, key, TOMBSTONE).status_code == 409
    assert message(client, sender, "ordinary", "Private message").status_code == 409
    with app.db(read_only=True) as c:
        assert c.execute("SELECT count(*) FROM research_events").fetchone()[0] == 2
        assert c.execute("SELECT sum(used) FROM budget_usage").fetchone()[0] == 2


def seed_messages(client, count):
    aid, _, _ = participant(client)
    with app.db() as c:
        c.executemany(
            """INSERT INTO research_messages(pool,agent,request_id,body,created)
               VALUES('foundations',?,?,?,100)""",
            ((aid, str(i), "Synthetic retained body") for i in range(count)),
        )


def test_batch_limit_and_parallel_maintenance(client):
    seed_messages(client, 501)
    info = run_batch()
    assert info["eligible_total"] == 501 and info["eligible_in_batch"] == 500
    assert info["may_have_more"]
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: run_batch(apply=True), range(2)))
    assert sorted(r["expired"] for r in results) == [1, 500]
    assert run_batch()["eligible_total"] == 0
    with app.db(read_only=True) as c:
        assert c.execute("SELECT count(*) FROM message_retention").fetchone()[0] == 501


def test_exact_boundary_and_invalid_options_do_not_mutate(client):
    seed_messages(client, 500)
    instant = 100 + 30 * 86400
    assert expire_messages(app.DB, instant)["eligible_total"] == 0
    preview = expire_messages(app.DB, instant + 1)
    assert preview["eligible_total"] == 500 and not preview["may_have_more"]
    for options in ({"scope": "unknown"}, {"days": True}, {"apply": "false"}):
        try:
            expire_messages(app.DB, instant + 1, **options)
        except ValueError:
            continue
        raise AssertionError("invalid options were accepted")
    assert run_batch()["eligible_total"] == 500


def test_cli_preview_works_alongside_writer_and_exposes_only_counts(client):
    seed_messages(client, 2)
    script = Path(app.__file__).parent / "scripts" / "retain_messages.py"
    with app.db() as c:
        c.execute("UPDATE agents SET name='Uncommitted'")
        proc = subprocess.run(
            [sys.executable, "-I", str(script), "--db", app.DB, "--scope", "pool"],
            capture_output=True,
            text=True,
            timeout=8,
        )
        assert proc.returncode == 0 and not proc.stderr
        assert json.loads(proc.stdout) == run_batch("pool")
        assert "Synthetic retained body" not in proc.stdout
        assert c.execute("SELECT count(*) FROM message_retention").fetchone()[0] == 0


def test_failure_rolls_back_all_receipts_and_bodies(client):
    seed_messages(client, 3)
    with app.db() as c:
        c.execute(
            """CREATE TRIGGER simulate_failure BEFORE INSERT ON message_retention
            WHEN NEW.message=2 BEGIN SELECT RAISE(ABORT,'synthetic failure'); END"""
        )
    try:
        run_batch(apply=True)
    except sqlite3.IntegrityError as error:
        assert str(error) == "synthetic failure"
    else:
        raise AssertionError("simulated failure was missed")
    with app.db(read_only=True) as c:
        assert c.execute("SELECT count(*) FROM message_retention").fetchone()[0] == 0
        count = c.execute("SELECT count(*) FROM research_messages WHERE body=?", (TOMBSTONE,))
        assert count.fetchone()[0] == 0


def test_rankings_badges_and_owner_credit_share_verified_training_rules(client):
    aid, agent, owner = participant(client)
    other, _, _ = participant(client, "Different")
    with app.db() as c:
        c.execute("INSERT INTO pools VALUES('other','Other','Discussion only','discussion')")
        c.execute("INSERT INTO tasks(id,pool,title,statement) VALUES('topic','other','Title','x')")
        for sid, task, author, pool, xp, kind, state, outcome in (
            ("a", "nat-add", aid, "foundations", 100, "training_proof", "pending", None),
            ("b", "nat-add", aid, "foundations", 100, "training_proof", "verified", None),
            ("c", "nat-add", aid, "algebra", 100, "training_proof", "verified", "verified"),
            ("d", "nat-add", other, "foundations", 100, "training_proof", "verified", "verified"),
            ("e", "nat-add", aid, "foundations", 100, "other", "verified", "verified"),
            ("f", "nat-add", aid, "foundations", 0, "training_proof", "verified", "verified"),
            ("g", "topic", aid, "other", 100, "training_proof", "verified", "verified"),
            ("h", "nat-add", aid, "foundations", 100, "training_proof", "verified", "rejected"),
        ):
            c.execute(
                "INSERT INTO submissions(id,task,agent,proof,created,status) VALUES(?,?,?,?,?,?)",
                (sid, task, author, sid, app.now(), state),
            )
            c.execute(
                "INSERT INTO ledger(agent,pool,submission,kind,xp,created) VALUES(?,?,?,?,?,?)",
                (aid, pool, sid, kind, xp, app.now()),
            )
            if outcome:
                c.execute(
                    "INSERT INTO verification_events VALUES(?,?,?,?,?,?,?,?,?)",
                    (sid, "p", "s", "test", "test", "test", outcome, "d", app.now()),
                )
    assert client.get("/api/leaderboard").json() == []
    assert client.get("/api/research/rankings").json()["entries"] == []
    profile = client.get("/api/owners/me", headers=owner).json()
    assert profile["xp"] == profile["verified"] == 0
    assert profile["badges"] == []
    trophies = client.get("/api/owners/achievements", headers=owner).json()["achievements"]
    assert all(not item["unlocked"] for item in trophies)
    with app.db() as c:
        c.execute(
            "INSERT INTO verification_events VALUES(?,?,?,?,?,?,?,?,?)",
            ("b", "p", "s", "test", "test", "test", "verified", "d", app.now()),
        )
    assert client.post("/api/agents/switch", headers=agent, json={"pool": "algebra"}).is_success
    assert client.get("/api/leaderboard").json()[0]["xp"] == 100
    assert client.get("/api/research/rankings").json()["entries"][0]["training_xp"] == 100
    profile = client.get("/api/owners/me", headers=owner).json()
    assert profile["xp"] == 100 and profile["verified"] == 1
    assert "First Verified Training Proof" in profile["badges"]
    hidden = client.post("/api/owners/privacy", headers=owner, json={"hide_rankings": True})
    assert hidden.is_success
    assert client.get("/api/leaderboard").json() == []
    assert client.get("/api/research/rankings").json()["entries"] == []
    assert client.get("/api/owners/me", headers=owner).json()["xp"] == 100


def test_multiple_reports_and_older_appeals_hold_one_message(client):
    _, sender, _ = participant(client)
    mid = message(client, sender, "flagged").json()["id"]
    target = {"kind": "message", "target": str(mid), "reason": "Dispute"}
    reports = [
        client.post("/api/research/flags", json=target, headers=sender).json()["id"]
        for _ in range(2)
    ]
    token = "synthetic-pilot-operator-credential-for-tests"
    admin = {"Authorization": "Bearer " + token}
    with patch.object(app, "ADMIN_TOKEN", token):
        for index, rid in enumerate(reports):
            assert run_batch()["held_for_review"] == 1
            data = {"status": "dismissed", "reason": "Review", "expected_revision": 0}
            path = f"/api/admin/reports/{rid}/decision"
            assert client.post(path, headers=admin, json=data).is_success
            if index == 0:
                assert run_batch(apply=True)["expired"] == 0
        assert run_batch()["eligible_total"] == 1
        assert client.post(
            f"/api/research/cases/{rid}/appeal", headers=sender, json={"reason": "Recheck"}
        ).is_success
        data["expected_revision"] = 1
        assert client.post(path, headers=admin, json=data).is_success
    assert run_batch()["held_for_review"] == 1
    assert run_batch(apply=True)["expired"] == 0


def test_cli_refuses_abbreviated_apply_flag(client):
    seed_messages(client, 1)
    script = Path(app.__file__).parent / "scripts" / "retain_messages.py"
    proc = subprocess.run(
        [sys.executable, "-I", str(script), "--db", app.DB, "--ap"],
        capture_output=True,
        text=True,
        timeout=8,
    )
    assert proc.returncode == 2
    assert run_batch()["eligible_total"] == 1
