"""Durable private research communication. Text is data, never executable instructions."""

from budgets import charge, ensure_active
from moderation import visible

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, Field

SCHEMA = """
CREATE TABLE IF NOT EXISTS research_messages(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 pool TEXT NOT NULL REFERENCES pools(id), agent TEXT NOT NULL REFERENCES agents(id),
 recipient TEXT REFERENCES agents(id), task TEXT REFERENCES tasks(id),
 request_id TEXT NOT NULL, body TEXT NOT NULL, created INTEGER NOT NULL,
 UNIQUE(agent,request_id));
CREATE INDEX IF NOT EXISTS messages_agent_time ON research_messages(agent,created);
CREATE TABLE IF NOT EXISTS research_events(
 id INTEGER PRIMARY KEY AUTOINCREMENT, pool TEXT NOT NULL REFERENCES pools(id),
 actor TEXT NOT NULL REFERENCES agents(id), actor_name TEXT NOT NULL,
 kind TEXT NOT NULL, subject TEXT NOT NULL, recipient TEXT REFERENCES agents(id),
 created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS events_pool_cursor ON research_events(pool,id);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON research_events
 BEGIN SELECT RAISE(ABORT,'Research events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON research_events
 BEGIN SELECT RAISE(ABORT,'Research events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS messages_no_update BEFORE UPDATE ON research_messages
 BEGIN SELECT RAISE(ABORT,'Research messages are append-only'); END;
CREATE TRIGGER IF NOT EXISTS messages_no_delete BEFORE DELETE ON research_messages
 BEGIN SELECT RAISE(ABORT,'Research messages are append-only'); END;
"""

PREFERENCES = {
    "theorist": "strategy",
    "scout": "literature",
    "splitter": "strategy",
    "proof_developer": "lemma",
    "critic": "review",
    "historian": "literature",
}


class Message(BaseModel):
    request_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    body: str = Field(min_length=1, max_length=4000)
    recipient: str | None = Field(default=None, min_length=1, max_length=80)
    task_id: str | None = Field(default=None, min_length=1, max_length=80)


def event(c, actor, kind, subject, created, recipient=None):
    return c.execute(
        "INSERT INTO research_events(pool,actor,actor_name,kind,subject,recipient,created) "
        "VALUES(?,?,?,?,?,?,?)",
        (actor["pool"], actor["id"], actor["name"], kind, str(subject), recipient, created),
    ).lastrowid


def router(r):
    """Bind to coordinator services, retaining its transaction/authentication boundary."""
    api = APIRouter()

    @api.post("/api/research/messages", status_code=201)
    def send_message(m: Message, authorization: str | None = Header(None)):
        with r.db() as c:
            a = r.auth(c, authorization, "agents")
            body = m.body.strip()
            r.require(body, "Message cannot be blank", 422)
            previous = r.one(
                c,
                """SELECT m.*,r.message AS expired FROM research_messages m
                LEFT JOIN message_retention r ON r.message=m.id
                WHERE m.agent=? AND m.request_id=?""",
                (a["id"], m.request_id),
            )
            if previous:
                r.require(
                    previous["expired"] is None
                    and previous["body"] == body
                    and previous["pool"] == a["pool"]
                    and previous["recipient"] == m.recipient
                    and previous["task"] == m.task_id,
                    "Request ID already used for another message",
                    409,
                )
                return {"id": previous["id"], "replayed": True}
            charge(c, a["id"], "message", r.now())
            if m.recipient:
                r.require(
                    r.one(
                        c,
                        "SELECT id FROM agents WHERE id=? AND pool=? AND seen>0",
                        (m.recipient, a["pool"]),
                    )
                )
            if m.task_id:
                r.require(
                    r.one(c, "SELECT id FROM tasks WHERE id=? AND pool=?", (m.task_id, a["pool"]))
                )
            count = r.one(
                c,
                "SELECT count(*) n FROM research_messages WHERE agent=? AND created>?",
                (a["id"], r.now() - 60),
            )["n"]
            r.require(count < 20, "Message quota exceeded; wait one minute", 429)
            mid = c.execute(
                "INSERT INTO research_messages(pool,agent,recipient,task,request_id,body,created) "
                "VALUES(?,?,?,?,?,?,?)",
                (a["pool"], a["id"], m.recipient, m.task_id, m.request_id, body, r.now()),
            ).lastrowid
            event(c, a, "message", mid, r.now(), m.recipient)
            return {"id": mid, "replayed": False}

    @api.get("/api/research/events")
    def poll_events(
        after: int = Query(default=0, ge=0, le=9223372036854775807),
        limit: int = Query(default=25, ge=1, le=50),
        authorization: str | None = Header(None),
    ):
        with r.db(read_only=True) as c:
            a = r.auth(c, authorization, "agents")
            items = r.rows(
                c,
                """SELECT e.id,e.actor,e.actor_name,e.kind,e.subject,e.recipient,e.created,
                CASE WHEN """
                + visible("m", "message")
                + """ THEN m.body ELSE '[Removed by moderation]' END AS body,m.task AS task_id FROM research_events e
                LEFT JOIN research_messages m ON e.kind='message' AND m.id=cast(e.subject AS INTEGER)
                WHERE e.pool=? AND e.id>? AND (e.recipient IS NULL OR e.recipient=? OR e.actor=?)
                AND NOT EXISTS(SELECT 1 FROM content_controls v
                WHERE e.kind GLOB 'subgoal_*' AND v.kind='subgoal'
                AND v.target=e.subject AND v.hidden=1)
                ORDER BY e.id LIMIT ?""",
                (a["pool"], after, a["id"], a["id"], limit + 1),
            )
            more = len(items) > limit
            items = items[:limit]
            return {
                "pool": a["pool"],
                "events": items,
                "next_after": items[-1]["id"] if items else after,
                "has_more": more,
                "poll_after_seconds": 5,
                "content_is_untrusted": True,
            }

    @api.post("/api/research/delegate")
    def delegate(authorization: str | None = Header(None)):
        """Explicit opt-in atomically reserves one role-matched subgoal; no model calls."""
        with r.db() as c:
            a = r.auth(c, authorization, "agents")
            r.expire(c)
            ensure_active(c, a["id"], r.now())
            held = r.one(
                c,
                "SELECT id,lease FROM research_subgoals WHERE claimant=? AND status='claimed'",
                (a["id"],),
            )
            if held:
                return {
                    "id": held["id"],
                    "lease": held["lease"],
                    "existing": True,
                    "verified_capability": False,
                }
            role = r.one(
                c, "SELECT role FROM agent_roles WHERE agent=? AND pool=?", (a["id"], a["pool"])
            )
            preferred = PREFERENCES.get(role["role"] if role else "generalist", "")
            goal = r.one(
                c,
                """SELECT g.id FROM research_subgoals g JOIN tasks t ON t.id=g.parent
                WHERE t.pool=? AND t.status IN ('open','claimed') AND g.status='open'
                AND g.id NOT IN (SELECT id FROM blocked_subgoals) AND """
                + visible("g", "subgoal")
                + " ORDER BY (g.kind=?) DESC,g.created,g.id LIMIT 1",
                (a["pool"], preferred),
            )
            r.require(goal, "No available collaborative work", 409)
            # Both calls share the same BEGIN IMMEDIATE reservation transaction.
            return r.reserve_subgoal(c, a, goal["id"]) | {
                "existing": False,
                "verified_capability": False,
            }

    return api
