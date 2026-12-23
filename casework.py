"""Versioned moderation decisions and participant appeals without deleting original reports."""

from typing import Annotated
from fastapi import APIRouter, Header, Query, Path
from pydantic import BaseModel, Field

from moderation import target_record, audit_event
from operator_access import operator_identity, require_distinct_reviewer

RecordId = Annotated[int, Path(ge=1, le=9223372036854775807)]

SCHEMA = """
CREATE TABLE IF NOT EXISTS moderation_case_state(
 report INTEGER PRIMARY KEY REFERENCES moderation_reports(id), status TEXT NOT NULL,
 revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS moderation_decisions(
 id INTEGER PRIMARY KEY AUTOINCREMENT, report INTEGER NOT NULL REFERENCES moderation_reports(id),
 revision INTEGER NOT NULL, actor TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('open','resolved','dismissed')),
 reason TEXT NOT NULL, created INTEGER NOT NULL, UNIQUE(report,revision));
CREATE TABLE IF NOT EXISTS moderation_appeals(
 id INTEGER PRIMARY KEY AUTOINCREMENT, report INTEGER NOT NULL REFERENCES moderation_reports(id), revision INTEGER NOT NULL,
 actor TEXT NOT NULL, actor_type TEXT NOT NULL, reason TEXT NOT NULL, created INTEGER NOT NULL, visibility_revision INTEGER NOT NULL,
 UNIQUE(report,revision,actor,actor_type));
CREATE TABLE IF NOT EXISTS moderation_appeal_decisions(
 appeal INTEGER PRIMARY KEY REFERENCES moderation_appeals(id), actor TEXT NOT NULL,
 outcome TEXT NOT NULL CHECK(outcome IN ('uphold','restore')), reason TEXT NOT NULL, created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS decisions_report ON moderation_decisions(report,id);
CREATE TRIGGER IF NOT EXISTS decisions_no_update BEFORE UPDATE ON moderation_decisions
 BEGIN SELECT RAISE(ABORT,'Moderation history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS decisions_no_delete BEFORE DELETE ON moderation_decisions
 BEGIN SELECT RAISE(ABORT,'Moderation history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS appeals_no_update BEFORE UPDATE ON moderation_appeals
 BEGIN SELECT RAISE(ABORT,'Appeals are append-only'); END;
CREATE TRIGGER IF NOT EXISTS appeals_no_delete BEFORE DELETE ON moderation_appeals
 BEGIN SELECT RAISE(ABORT,'Appeals are append-only'); END;
CREATE TRIGGER IF NOT EXISTS appeal_decisions_no_update BEFORE UPDATE ON moderation_appeal_decisions
 BEGIN SELECT RAISE(ABORT,'Appeal decisions are append-only'); END;
CREATE TRIGGER IF NOT EXISTS appeal_decisions_no_delete BEFORE DELETE ON moderation_appeal_decisions
 BEGIN SELECT RAISE(ABORT,'Appeal decisions are append-only'); END;
"""


REOPENED_REASON = "Visibility restored after appeal. Case reopened."

# Earlier restores copied the private reply to the next open case decision.
# Mask that specific revision on shared reads without rewriting audit history.
SHARED_DECISIONS = """
WITH shared_decisions AS (
 SELECT d.report,d.revision,d.status,d.created,
 CASE WHEN d.status='open' AND EXISTS(
   SELECT 1 FROM moderation_appeals a
   JOIN moderation_appeal_decisions r ON r.appeal=a.id
   WHERE a.report=d.report AND a.revision=d.revision-1 AND r.outcome='restore'
 ) THEN ? ELSE d.reason END AS reason
 FROM moderation_decisions d
)
"""


class Decision(BaseModel):
    status: str = Field(pattern="^(open|resolved|dismissed)$")
    expected_revision: int = Field(ge=0, strict=True)
    reason: str = Field(min_length=1, max_length=1000)


class Appeal(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class AppealDecision(BaseModel):
    outcome: str = Field(pattern="^(uphold|restore)$")
    reason: str = Field(min_length=1, max_length=1000)


def decide(r, c, report, actor, data):
    r.require(r.one(c, "SELECT id FROM moderation_reports WHERE id=?", (report,)))
    state = r.one(c, "SELECT * FROM moderation_case_state WHERE report=?", (report,))
    revision = state["revision"] if state else 0
    r.require(revision == data.expected_revision, "Case changed; reload before deciding", 409)
    r.require(revision < 100, "Case decision limit reached", 409)
    reason = data.reason.strip()
    r.require(reason, "Reason cannot be blank", 422)
    c.execute(
        "INSERT INTO moderation_decisions(report,revision,actor,status,reason,created) VALUES(?,?,?,?,?,?)",
        (report, revision + 1, actor, data.status, reason, r.now()),
    )
    c.execute(
        "INSERT INTO moderation_case_state VALUES(?,?,?) ON CONFLICT(report) DO UPDATE SET "
        "status=excluded.status,revision=excluded.revision",
        (report, data.status, revision + 1),
    )
    audit_event(r, c, actor, "case_" + data.status, "report", str(report), reason)
    return {"report": report, "status": data.status, "revision": revision + 1}


def router(r):
    api = APIRouter()

    def authorized(c, report, principal, table):
        record = r.require(r.one(c, "SELECT * FROM moderation_reports WHERE id=?", (report,)))
        content = target_record(c, record["kind"], record["target"])
        agents = {record["reporter"]}
        if content:
            agents.add(content["agent"])
            if record["kind"] == "subgoal" and content["reporter"]:
                agents.add(content["reporter"])
            if record["kind"] == "message" and content["recipient"]:
                agents.add(content["recipient"])
        if table == "agents":
            r.require(principal["id"] in agents)
        else:
            owned = {
                row["id"]
                for row in c.execute("SELECT id FROM agents WHERE owner=?", (principal["id"],))
            }
            r.require(bool(agents & owned))
        return record

    @api.post("/api/admin/reports/{report}/decision")
    def decision(report: RecordId, data: Decision, authorization: str | None = Header(None)):
        actor = operator_identity(r, authorization, "moderation")
        with r.db() as c:
            return decide(r, c, report, actor, data)

    def cases(table, authorization, after, limit):
        with r.db(read_only=True) as c:
            principal = r.auth(c, authorization, table)
            # Candidate identities are selected in SQL, not filtered after page truncation.
            query = """SELECT m.*,coalesce(s.status,'open') AS status,coalesce(s.revision,0) AS revision
                FROM moderation_reports m LEFT JOIN moderation_case_state s ON s.report=m.id
                WHERE m.id>? AND (m.reporter IN (SELECT id FROM agents WHERE """
            condition = "id=?" if table == "agents" else "owner=?"
            query += (
                condition
                + """ ) OR EXISTS(SELECT 1 FROM notes n JOIN agents a ON a.id=n.agent
                WHERE m.kind='note' AND cast(n.id AS TEXT)=m.target AND a."""
                + condition
                + """ )
                OR EXISTS(SELECT 1 FROM research_messages x JOIN agents a ON a.id=x.agent
                WHERE m.kind='message' AND cast(x.id AS TEXT)=m.target AND a."""
                + condition
                + """ )
                OR EXISTS(SELECT 1 FROM research_messages x JOIN agents a ON a.id=x.recipient
                WHERE m.kind='message' AND cast(x.id AS TEXT)=m.target AND a."""
                + condition
                + """ )
                OR EXISTS(SELECT 1 FROM research_subgoals g JOIN agents a ON a.id IN (g.creator,g.reporter)
                WHERE m.kind='subgoal' AND g.id=m.target AND a."""
                + condition
                + ")) ORDER BY m.id LIMIT ?"
            )
            records = r.rows(
                c,
                query,
                (
                    after,
                    principal["id"],
                    principal["id"],
                    principal["id"],
                    principal["id"],
                    principal["id"],
                    limit + 1,
                ),
            )
            more = len(records) > limit
            records = records[:limit]
            for record in records:
                reporter_owned = (
                    (record["reporter"] == principal["id"])
                    if table == "agents"
                    else bool(
                        r.one(
                            c,
                            "SELECT id FROM agents WHERE id=? AND owner=?",
                            (record["reporter"], principal["id"]),
                        )
                    )
                )
                record.pop("reporter")
                if not reporter_owned:
                    record["reason"] = "[Private report]"
                record["decisions"] = r.rows(
                    c,
                    SHARED_DECISIONS
                    + "SELECT revision,status,reason,created FROM shared_decisions "
                    "WHERE report=? ORDER BY revision DESC LIMIT 5",
                    (REOPENED_REASON, record["id"]),
                )
                record["appeals"] = r.rows(
                    c,
                    "SELECT a.id,a.revision,a.reason,a.created,d.outcome,d.reason AS review_reason "
                    "FROM moderation_appeals a LEFT JOIN moderation_appeal_decisions d ON d.appeal=a.id "
                    "WHERE a.report=? AND a.actor=? AND a.actor_type=? ORDER BY a.id DESC LIMIT 5",
                    (record["id"], principal["id"], table),
                )
            return {
                "cases": records,
                "has_more": more,
                "next_after": records[-1]["id"] if records else after,
            }

    @api.get("/api/owners/cases")
    def owner_cases(
        after: int = Query(default=0, ge=0, le=9223372036854775807),
        limit: int = Query(default=10, ge=1, le=25),
        authorization: str | None = Header(None),
    ):
        return cases("owners", authorization, after, limit)

    @api.get("/api/research/cases")
    def agent_cases(
        after: int = Query(default=0, ge=0, le=9223372036854775807),
        limit: int = Query(default=10, ge=1, le=25),
        authorization: str | None = Header(None),
    ):
        return cases("agents", authorization, after, limit)

    def history(table, report, authorization, after, limit):
        with r.db(read_only=True) as c:
            principal = r.auth(c, authorization, table)
            authorized(c, report, principal, table)
            records = r.rows(
                c,
                SHARED_DECISIONS + "SELECT revision,status,reason,created FROM shared_decisions "
                "WHERE report=? AND revision>? ORDER BY revision LIMIT ?",
                (REOPENED_REASON, report, after, limit + 1),
            )
            more = len(records) > limit
            records = records[:limit]
            return {
                "decisions": records,
                "has_more": more,
                "next_after": records[-1]["revision"] if records else after,
            }

    @api.get("/api/owners/cases/{report}/history")
    def owner_history(
        report: RecordId,
        after: int = Query(default=0, ge=0, le=100),
        limit: int = Query(default=25, ge=1, le=50),
        authorization: str | None = Header(None),
    ):
        return history("owners", report, authorization, after, limit)

    @api.get("/api/research/cases/{report}/history")
    def agent_history(
        report: RecordId,
        after: int = Query(default=0, ge=0, le=100),
        limit: int = Query(default=25, ge=1, le=50),
        authorization: str | None = Header(None),
    ):
        return history("agents", report, authorization, after, limit)

    def appeal(table, report, data, authorization):
        with r.db() as c:
            principal = r.auth(c, authorization, table)
            report_record = authorized(c, report, principal, table)
            state = r.require(
                r.one(c, "SELECT * FROM moderation_case_state WHERE report=?", (report,)),
                "A recorded decision is required before appeal",
                409,
            )
            r.require(data.reason.strip(), "Reason cannot be blank", 422)
            r.require(
                not r.one(
                    c,
                    "SELECT id FROM moderation_appeals WHERE report=? AND revision=? AND actor=? AND actor_type=?",
                    (report, state["revision"], principal["id"], table),
                ),
                "Appeal already recorded for this decision",
                409,
            )
            r.require(
                r.one(c, "SELECT count(*) n FROM moderation_appeals WHERE report=?", (report,))["n"]
                < 30,
                "Case appeal limit reached",
                409,
            )
            control = r.one(
                c,
                "SELECT revision FROM content_versions WHERE kind=? AND target=?",
                (report_record["kind"], report_record["target"]),
            )
            visibility_revision = control["revision"] if control else 0
            eid = c.execute(
                "INSERT INTO moderation_appeals(report,revision,actor,actor_type,reason,created,visibility_revision) VALUES(?,?,?,?,?,?,?)",
                (
                    report,
                    state["revision"],
                    principal["id"],
                    table,
                    data.reason.strip(),
                    r.now(),
                    visibility_revision,
                ),
            ).lastrowid
            return {"id": eid, "reviewed": False}

    @api.post("/api/owners/cases/{report}/appeal", status_code=201)
    def owner_appeal(report: RecordId, data: Appeal, authorization: str | None = Header(None)):
        return appeal("owners", report, data, authorization)

    @api.post("/api/research/cases/{report}/appeal", status_code=201)
    def agent_appeal(report: RecordId, data: Appeal, authorization: str | None = Header(None)):
        return appeal("agents", report, data, authorization)

    @api.get("/api/admin/appeals")
    def appeals(
        after: int = Query(default=0, ge=0, le=9223372036854775807),
        authorization: str | None = Header(None),
    ):
        actor = operator_identity(r, authorization, "appeals")
        with r.db() as c:
            records = r.rows(
                c,
                "SELECT a.*,d.outcome,d.reason AS review_reason FROM moderation_appeals a "
                "LEFT JOIN moderation_appeal_decisions d ON d.appeal=a.id WHERE a.id>? ORDER BY a.id LIMIT 26",
                (after,),
            )
            for item in records[:25]:
                decision = r.one(
                    c,
                    SHARED_DECISIONS
                    + "SELECT status,reason FROM shared_decisions WHERE report=? AND revision=?",
                    (REOPENED_REASON, item["report"], item["revision"]),
                )
                item["case_decision"] = dict(decision) if decision else None
                if r.OPERATORS:
                    del item["actor"], item["actor_type"]
            audit_event(r, c, actor, "read_appeals")
            return {
                "appeals": records[:25],
                "has_more": len(records) > 25,
                "next_after": records[min(25, len(records)) - 1]["id"] if records else after,
            }

    @api.post("/api/admin/appeals/{appeal_id}/decision")
    def review(appeal_id: RecordId, data: AppealDecision, authorization: str | None = Header(None)):
        actor = operator_identity(r, authorization, "appeals")
        with r.db() as c:
            appeal = r.require(
                r.one(c, "SELECT * FROM moderation_appeals WHERE id=?", (appeal_id,))
            )
            r.require(
                not r.one(
                    c, "SELECT appeal FROM moderation_appeal_decisions WHERE appeal=?", (appeal_id,)
                ),
                "Appeal already reviewed",
                409,
            )
            state = r.require(
                r.one(c, "SELECT * FROM moderation_case_state WHERE report=?", (appeal["report"],))
            )
            r.require(
                state["revision"] == appeal["revision"],
                "Case changed; issue a new decision before reviewing this appeal",
                409,
            )
            r.require(data.reason.strip(), "Reason cannot be blank", 422)
            original = r.one(
                c,
                "SELECT actor FROM moderation_decisions WHERE report=? AND revision=?",
                (appeal["report"], appeal["revision"]),
            )
            require_distinct_reviewer(actor, original["actor"] if original else None)
            report = r.one(c, "SELECT * FROM moderation_reports WHERE id=?", (appeal["report"],))
            control = r.one(
                c,
                "SELECT revision FROM content_versions WHERE kind=? AND target=?",
                (report["kind"], report["target"]),
            )
            if r.OPERATORS or data.outcome == "restore":
                r.require(
                    (control["revision"] if control else 0) == appeal["visibility_revision"],
                    "Content visibility changed; review the newer action first",
                    409,
                )
            if control:
                visibility = r.one(
                    c,
                    """SELECT actor FROM admin_audit WHERE kind=? AND target=?
                           AND action IN ('hide','restore') ORDER BY id DESC LIMIT 1""",
                    (report["kind"], report["target"]),
                )
                require_distinct_reviewer(
                    actor, visibility["actor"] if visibility else None, visibility=True
                )
            if data.outcome == "restore":
                audit_event(
                    r, c, actor, "restore", report["kind"], report["target"], data.reason.strip()
                )
                c.execute(
                    "INSERT INTO content_controls VALUES(?,?,0) ON CONFLICT(kind,target) DO UPDATE SET hidden=0",
                    (report["kind"], report["target"]),
                )
                decide(
                    r,
                    c,
                    appeal["report"],
                    actor,
                    Decision(
                        status="open",
                        expected_revision=state["revision"],
                        reason=REOPENED_REASON,
                    ),
                )
            c.execute(
                "INSERT INTO moderation_appeal_decisions VALUES(?,?,?,?,?)",
                (appeal_id, actor, data.outcome, data.reason.strip(), r.now()),
            )
            audit_event(
                r, c, actor, "appeal_" + data.outcome, "appeal", str(appeal_id), data.reason.strip()
            )
            return {"id": appeal_id, "outcome": data.outcome, "independent_panel_verified": False}

    return api
