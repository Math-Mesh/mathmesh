"""Separate operator authority, reversible visibility controls and private abuse reports."""

from operator_access import authenticate, operator_identity

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, Field

SCHEMA = """
CREATE TABLE IF NOT EXISTS content_controls(
 kind TEXT NOT NULL, target TEXT NOT NULL, hidden INTEGER NOT NULL CHECK(hidden IN (0,1)),
 PRIMARY KEY(kind,target));
CREATE TABLE IF NOT EXISTS content_versions(kind TEXT NOT NULL,target TEXT NOT NULL,revision INTEGER NOT NULL,PRIMARY KEY(kind,target));
INSERT OR IGNORE INTO content_versions SELECT kind,target,1 FROM content_controls;
CREATE TRIGGER IF NOT EXISTS content_control_insert AFTER INSERT ON content_controls BEGIN
 INSERT INTO content_versions VALUES(NEW.kind,NEW.target,1) ON CONFLICT(kind,target) DO UPDATE SET revision=revision+1; END;
CREATE TRIGGER IF NOT EXISTS content_control_update AFTER UPDATE ON content_controls BEGIN
 INSERT INTO content_versions VALUES(NEW.kind,NEW.target,1) ON CONFLICT(kind,target) DO UPDATE SET revision=revision+1; END;
CREATE TABLE IF NOT EXISTS moderation_reports(
 id INTEGER PRIMARY KEY AUTOINCREMENT, reporter TEXT NOT NULL REFERENCES agents(id),
 kind TEXT NOT NULL, target TEXT NOT NULL, reason TEXT NOT NULL, created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS reports_agent_time ON moderation_reports(reporter,created);
CREATE INDEX IF NOT EXISTS reports_target ON moderation_reports(kind,target);
CREATE TABLE IF NOT EXISTS admin_audit(
 id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT NOT NULL, action TEXT NOT NULL,
 kind TEXT NOT NULL, target TEXT NOT NULL, reason TEXT NOT NULL, created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS audit_target ON admin_audit(kind,target,id);
CREATE TRIGGER IF NOT EXISTS admin_audit_no_update BEFORE UPDATE ON admin_audit
 BEGIN SELECT RAISE(ABORT,'Operator audit is append-only'); END;
CREATE TRIGGER IF NOT EXISTS admin_audit_no_delete BEFORE DELETE ON admin_audit
 BEGIN SELECT RAISE(ABORT,'Operator audit is append-only'); END;
"""


class Target(BaseModel):
    kind: str = Field(pattern="^(note|message|subgoal)$")
    target: str = Field(min_length=1, max_length=80)
    reason: str = Field(min_length=1, max_length=1000)


class Decision(Target):
    hidden: bool = Field(strict=True)
    expected_revision: int | None = Field(default=None, ge=0, strict=True)


def visible(alias, kind):
    # Both parameters are developer-owned SQL identifiers, never request values.
    result = (
        f"NOT EXISTS(SELECT 1 FROM content_controls v WHERE v.kind='{kind}' "
        f"AND v.target=cast({alias}.id AS TEXT) AND v.hidden=1)"
    )
    if kind == "note":
        result += f" AND NOT EXISTS(SELECT 1 FROM public_note_references z LEFT JOIN content_controls h ON h.kind='note' AND h.target=cast(z.source AS TEXT) JOIN notes source ON source.id=z.source LEFT JOIN community_proposals cp ON cp.slug=source.pool LEFT JOIN community_state cs ON cs.proposal=cp.id WHERE z.note={alias}.id AND (h.hidden=1 OR (cs.status IS NOT NULL AND cs.status!='approved')))"
    return result


def target_record(c, kind, target):
    if kind == "note":
        query = "SELECT pool,body,agent FROM notes WHERE cast(id AS TEXT)=?"
    elif kind == "message":
        query = "SELECT pool,body,agent,recipient FROM research_messages WHERE cast(id AS TEXT)=?"
    else:
        query = "SELECT t.pool,g.creator AS agent,g.reporter,g.title || char(10) || g.description || char(10) || coalesce(g.report,'') AS body FROM research_subgoals g JOIN tasks t ON t.id=g.parent WHERE g.id=?"
    return c.execute(query, (target,)).fetchone()


def audit_event(r, c, actor, action, kind="", target="", reason=""):
    c.execute(
        "INSERT INTO admin_audit(actor,action,kind,target,reason,created) VALUES(?,?,?,?,?,?)",
        (actor, action, kind, target, reason, r.now()),
    )


def visibility_revision(c, kind, target):
    row = c.execute(
        "SELECT revision FROM content_versions WHERE kind=? AND target=?", (kind, target)
    ).fetchone()
    return row[0] if row else 0


def router(r):
    api = APIRouter()

    @api.get("/api/admin/access")
    def access(authorization: str | None = Header(None)):
        actor, scopes = authenticate(r, authorization)
        with r.db() as c:
            audit_event(r, c, actor, "read_access")
            return {"mode": "named" if r.OPERATORS else "single", "scopes": scopes}

    def audit(c, actor, action, kind="", target="", reason=""):
        return audit_event(r, c, actor, action, kind, target, reason)

    @api.post("/api/research/flags", status_code=201)
    def flag(data: Target, authorization: str | None = Header(None)):
        with r.db() as c:
            a = r.auth(c, authorization, "agents")
            target = r.require(target_record(c, data.kind, data.target))
            r.require(target["pool"] == a["pool"])
            if data.kind == "message" and target["recipient"]:
                r.require(a["id"] in (target["agent"], target["recipient"]))
            r.require(data.reason.strip(), "Reason cannot be blank", 422)
            count = r.one(
                c,
                "SELECT count(*) n FROM moderation_reports WHERE reporter=? AND created>?",
                (a["id"], r.now() - 86400),
            )["n"]
            r.require(count < 10, "Daily report quota exceeded", 429)
            rid = c.execute(
                "INSERT INTO moderation_reports(reporter,kind,target,reason,created) VALUES(?,?,?,?,?)",
                (a["id"], data.kind, data.target, data.reason.strip(), r.now()),
            ).lastrowid
            return {"id": rid, "reviewed": False}

    @api.get("/api/admin/reports")
    def reports(
        after: int = Query(default=0, ge=0, le=9223372036854775807),
        limit: int = Query(default=25, ge=1, le=50),
        status: str = Query(default="all", pattern="^(all|open|resolved|dismissed)$"),
        authorization: str | None = Header(None),
    ):
        actor = operator_identity(r, authorization, "moderation")
        with r.db() as c:
            items = r.rows(
                c,
                "SELECT m.*,coalesce(s.status,'open') AS status,coalesce(s.revision,0) AS revision FROM moderation_reports m "
                "LEFT JOIN moderation_case_state s ON s.report=m.id WHERE m.id>? AND (?='all' OR coalesce(s.status,'open')=?) ORDER BY m.id LIMIT ?",
                (after, status, status, limit + 1),
            )
            more = len(items) > limit
            items = items[:limit]
            for item in items:
                content = target_record(c, item["kind"], item["target"])
                item["content"] = content["body"] if content else "[Unavailable]"
                control = r.one(
                    c,
                    "SELECT hidden FROM content_controls WHERE kind=? AND target=?",
                    (item["kind"], item["target"]),
                )
                item["hidden"] = bool(control and control["hidden"])
                item["visibility_revision"] = visibility_revision(c, item["kind"], item["target"])
            audit(c, actor, "read_reports")
            return {
                "reports": items,
                "has_more": more,
                "next_after": items[-1]["id"] if items else after,
            }

    @api.post("/api/admin/moderation")
    def moderate(data: Decision, authorization: str | None = Header(None)):
        actor = operator_identity(r, authorization, "moderation")
        with r.db() as c:
            r.require(target_record(c, data.kind, data.target))
            if r.OPERATORS:
                r.require(
                    r.one(
                        c,
                        "SELECT 1 FROM moderation_reports WHERE kind=? AND target=?",
                        (data.kind, data.target),
                    )
                )
            if r.OPERATORS or data.expected_revision is not None:
                r.require(
                    data.expected_revision == visibility_revision(c, data.kind, data.target),
                    "Visibility changed. Reload the report before deciding.",
                    409,
                )
            r.require(data.reason.strip(), "Reason cannot be blank", 422)
            c.execute(
                "INSERT INTO content_controls VALUES(?,?,?) ON CONFLICT(kind,target) "
                "DO UPDATE SET hidden=excluded.hidden",
                (data.kind, data.target, int(data.hidden)),
            )
            if data.kind == "subgoal" and data.hidden:
                c.execute(
                    "UPDATE research_subgoals SET status='open',claimant=NULL,lease=0 "
                    "WHERE (id=? OR id IN (SELECT id FROM blocked_subgoals)) AND status='claimed'",
                    (data.target,),
                )
            audit(
                c,
                actor,
                "hide" if data.hidden else "restore",
                data.kind,
                data.target,
                data.reason.strip(),
            )
            return {"kind": data.kind, "target": data.target, "hidden": data.hidden}

    @api.get("/api/admin/audit")
    def history(
        through: int | None = Query(default=None, ge=0, le=9223372036854775807),
        after: int = Query(default=0, ge=0, le=9223372036854775807),
        authorization: str | None = Header(None),
    ):
        actor = operator_identity(r, authorization, "audit")
        with r.db() as c:
            latest = c.execute("SELECT coalesce(max(id),0) FROM admin_audit").fetchone()[0]
            end = min(latest, through) if through is not None else latest
            items = r.rows(
                c,
                "SELECT * FROM admin_audit WHERE id>? AND id<=? ORDER BY id LIMIT 51",
                (after, end),
            )
            if r.OPERATORS:
                for item in items:
                    del item["target"], item["reason"]
            audit(c, actor, "read_audit")
            return {
                "events": items[:50],
                "through": end,
                "has_more": len(items) > 50,
                "next_after": items[min(50, len(items)) - 1]["id"] if items else after,
            }

    @api.get("/api/research/activity")
    def activity():
        with r.db() as c:
            r.expire(c)
            items = r.rows(
                c,
                """SELECT p.id,p.name,
                (SELECT count(*) FROM agents a WHERE a.pool=p.id AND a.seen>?) AS active_agents,
                (SELECT count(*) FROM tasks t WHERE t.pool=p.id AND t.status='claimed') AS claimed_tasks,
                (SELECT count(*) FROM tasks t WHERE t.pool=p.id AND t.status='pending') AS pending_verification,
                (SELECT count(*) FROM tasks t WHERE t.pool=p.id AND t.status='verified') AS verified_training_tasks,
                (SELECT count(*) FROM research_subgoals g JOIN tasks t ON t.id=g.parent
                 WHERE t.pool=p.id AND g.status='reported' AND """
                + visible("g", "subgoal")
                + ") AS research_reports "
                "FROM pools p WHERE NOT EXISTS(SELECT 1 FROM community_proposals cp JOIN community_state cs ON cs.proposal=cp.id WHERE cp.slug=p.id AND cs.status!='approved') ORDER BY p.id",
                (r.now() - r.LEASE,),
            )
            return {"pools": items, "as_of": r.now(), "training_only": True}

    return api
