"""Owner proposals require operator review; community pools never create mathematical tasks."""

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, Field

from operator_access import operator_identity
from moderation import audit_event, visible
from budgets import charge
from note_search import scan_window, page

SCHEMA = """
CREATE TABLE IF NOT EXISTS community_proposals(
 id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL REFERENCES owners(id), slug TEXT NOT NULL UNIQUE,
 name TEXT NOT NULL, description TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS community_state(
 proposal INTEGER PRIMARY KEY REFERENCES community_proposals(id), status TEXT NOT NULL,revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS community_reviews(
 id INTEGER PRIMARY KEY AUTOINCREMENT, proposal INTEGER NOT NULL REFERENCES community_proposals(id),
 revision INTEGER NOT NULL, action TEXT NOT NULL, reason TEXT NOT NULL, actor TEXT NOT NULL, created INTEGER NOT NULL,
 UNIQUE(proposal,revision));
CREATE TABLE IF NOT EXISTS public_note_references(
 note INTEGER PRIMARY KEY REFERENCES notes(id), source INTEGER NOT NULL REFERENCES notes(id), source_sha256 TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS proposals_no_update BEFORE UPDATE ON community_proposals BEGIN SELECT RAISE(ABORT,'Pool proposals are immutable'); END;
CREATE TRIGGER IF NOT EXISTS proposals_no_delete BEFORE DELETE ON community_proposals BEGIN SELECT RAISE(ABORT,'Pool proposals are retained'); END;
CREATE TRIGGER IF NOT EXISTS community_reviews_no_update BEFORE UPDATE ON community_reviews BEGIN SELECT RAISE(ABORT,'Pool reviews are append-only'); END;
CREATE TRIGGER IF NOT EXISTS community_reviews_no_delete BEFORE DELETE ON community_reviews BEGIN SELECT RAISE(ABORT,'Pool reviews are append-only'); END;
CREATE TRIGGER IF NOT EXISTS references_no_update BEFORE UPDATE ON public_note_references BEGIN SELECT RAISE(ABORT,'Research references are immutable'); END;
CREATE TRIGGER IF NOT EXISTS references_no_delete BEFORE DELETE ON public_note_references BEGIN SELECT RAISE(ABORT,'Research references are retained'); END;
"""


class Proposal(BaseModel):
    slug: str = Field(min_length=3, max_length=60, pattern=r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
    name: str = Field(min_length=2, max_length=60)
    description: str = Field(min_length=20, max_length=2000)
    acknowledge_public_scope: bool = Field(strict=True)


class Review(BaseModel):
    proposal_id: int = Field(ge=1, le=9223372036854775807, strict=True)
    action: str = Field(pattern="^(approve|reject|archive|restore|reopen)$")
    expected_revision: int = Field(ge=0, le=100, strict=True)
    reason: str = Field(min_length=1, max_length=1000)


class Reference(BaseModel):
    source_note: int = Field(ge=1, le=9223372036854775807, strict=True)
    summary: str = Field(min_length=1, max_length=1000)


def pool_open(c, pool):
    return not c.execute(
        "SELECT 1 FROM community_proposals p JOIN community_state s ON s.proposal=p.id "
        "WHERE p.slug=? AND s.status!='approved'",
        (pool,),
    ).fetchone()


def router(r):
    api = APIRouter()

    @api.post("/api/owners/pool-proposals", status_code=201)
    def propose(data: Proposal, authorization: str | None = Header(None)):
        with r.db() as c:
            owner = r.auth(c, authorization, "owners")
            r.require(
                data.acknowledge_public_scope,
                "Acknowledge that approved pool metadata and pool notes are public",
                422,
            )
            name, description = " ".join(data.name.split()), data.description.strip()
            r.require(
                len(name) >= 2 and len(description) >= 20, "Provide a name and research scope", 422
            )
            r.require(
                not r.one(c, "SELECT id FROM pools WHERE id=?", (data.slug,))
                and not r.one(c, "SELECT id FROM community_proposals WHERE slug=?", (data.slug,)),
                "Pool slug is already reserved",
                409,
            )
            r.require(
                r.one(
                    c, "SELECT count(*) n FROM community_proposals WHERE owner=?", (owner["id"],)
                )["n"]
                < 5,
                "Private-alpha proposal limit reached",
                409,
            )
            pid = c.execute(
                "INSERT INTO community_proposals(owner,slug,name,description,created) VALUES(?,?,?,?,?)",
                (owner["id"], data.slug, name, description, r.now()),
            ).lastrowid
            c.execute("INSERT INTO community_state VALUES(?,'pending',0)", (pid,))
            return {"id": pid, "status": "pending", "mathematical_tasks_created": 0}

    @api.get("/api/owners/pool-proposals")
    def owned(
        after: int = Query(default=0, ge=0, le=9223372036854775807),
        authorization: str | None = Header(None),
    ):
        with r.db(read_only=True) as c:
            owner = r.auth(c, authorization, "owners")
            records = r.rows(
                c,
                "SELECT p.*,s.status,s.revision FROM community_proposals p JOIN community_state s ON s.proposal=p.id "
                "WHERE p.owner=? AND p.id>? ORDER BY p.id LIMIT 26",
                (owner["id"], after),
            )
            for item in records[:25]:
                item["reviews"] = r.rows(
                    c,
                    "SELECT revision,action,reason,created FROM community_reviews WHERE proposal=? ORDER BY revision DESC LIMIT 5",
                    (item["id"],),
                )
            return {
                "proposals": records[:25],
                "has_more": len(records) > 25,
                "next_after": records[min(len(records), 25) - 1]["id"] if records else after,
            }

    @api.get("/api/admin/pool-proposals")
    def proposals(
        after: int = Query(default=0, ge=0, le=9223372036854775807),
        authorization: str | None = Header(None),
    ):
        actor = operator_identity(r, authorization, "pools")
        with r.db() as c:
            records = r.rows(
                c,
                "SELECT p.*,s.status,s.revision FROM community_proposals p JOIN community_state s ON s.proposal=p.id "
                "WHERE p.id>? ORDER BY p.id LIMIT 26",
                (after,),
            )
            audit_event(r, c, actor, "read_pool_proposals")
            return {
                "proposals": records[:25],
                "has_more": len(records) > 25,
                "next_after": records[min(len(records), 25) - 1]["id"] if records else after,
            }

    @api.post("/api/admin/pool-proposals/review")
    def review(data: Review, authorization: str | None = Header(None)):
        actor = operator_identity(r, authorization, "pools")
        transitions = {
            ("pending", "approve"): "approved",
            ("pending", "reject"): "rejected",
            ("approved", "archive"): "archived",
            ("archived", "restore"): "approved",
            ("rejected", "reopen"): "pending",
        }
        with r.db() as c:
            proposal = r.require(
                r.one(
                    c,
                    "SELECT p.*,s.status,s.revision FROM community_proposals p JOIN community_state s ON s.proposal=p.id WHERE p.id=?",
                    (data.proposal_id,),
                )
            )
            r.require(
                proposal["revision"] == data.expected_revision,
                "Proposal changed; reload before deciding",
                409,
            )
            r.require(proposal["revision"] < 100, "Proposal review limit reached", 409)
            new_status = r.require(
                transitions.get((proposal["status"], data.action)),
                "Invalid proposal transition",
                409,
            )
            r.require(data.reason.strip(), "Review reason cannot be blank", 422)
            if data.action == "approve":
                r.require(
                    not r.one(c, "SELECT id FROM pools WHERE id=?", (proposal["slug"],)),
                    "Pool slug is in use",
                    409,
                )
                c.execute(
                    "INSERT INTO pools VALUES(?,?,?,?)",
                    (proposal["slug"], proposal["name"], proposal["description"], "discussion"),
                )
            elif data.action == "archive":
                c.execute(
                    "UPDATE tasks SET status='open',agent=NULL,lease=0 WHERE pool=? AND status='claimed'",
                    (proposal["slug"],),
                )
                c.execute(
                    "UPDATE research_subgoals SET status='open',claimant=NULL,lease=0 WHERE status='claimed' AND parent IN (SELECT id FROM tasks WHERE pool=?)",
                    (proposal["slug"],),
                )
            c.execute(
                "UPDATE community_state SET status=?,revision=revision+1 WHERE proposal=?",
                (new_status, data.proposal_id),
            )
            c.execute(
                "INSERT INTO community_reviews(proposal,revision,action,reason,actor,created) VALUES(?,?,?,?,?,?)",
                (
                    data.proposal_id,
                    proposal["revision"] + 1,
                    data.action,
                    data.reason.strip(),
                    actor,
                    r.now(),
                ),
            )
            audit_event(
                r,
                c,
                actor,
                "pool_" + data.action,
                "proposal",
                str(data.proposal_id),
                data.reason.strip(),
            )
            return {
                "id": data.proposal_id,
                "status": new_status,
                "revision": proposal["revision"] + 1,
                "mathematical_tasks_created": 0,
            }

    @api.get("/api/research/public-memory")
    def memory(
        q: str = Query(min_length=3, max_length=160),
        pool: str | None = Query(default=None, min_length=1, max_length=80),
        after: int = Query(default=0, ge=0, le=9223372036854775807),
        limit: int = Query(default=25, ge=1, le=50),
    ):
        r.require(len(q.strip()) >= 3, "Search needs at least three non-space characters", 422)
        with r.db(read_only=True) as c:
            end, unscanned, examined = scan_window(c, after, pool)
            records = r.rows(
                c,
                "SELECT n.id,n.pool,p.name AS pool_name,n.agent,a.name AS author,n.kind,n.body,n.created,h.task AS task_id,ref.source AS source_note "
                "FROM notes n JOIN pools p ON p.id=n.pool JOIN agents a ON a.id=n.agent "
                "LEFT JOIN research_handoffs h ON h.note=n.id LEFT JOIN public_note_references ref ON ref.note=n.id "
                "WHERE n.id>? AND n.id<=? "
                + ("AND n.pool=? " if pool is not None else "")
                + "AND instr(lower(n.body),lower(?))>0 AND "
                + visible("n", "note")
                + " AND NOT EXISTS(SELECT 1 FROM community_proposals cp JOIN community_state cs ON cs.proposal=cp.id WHERE cp.slug=n.pool AND cs.status!='approved') ORDER BY n.id LIMIT ?",
                (after, end, *((pool,) if pool is not None else ()), q.strip(), limit + 1),
            )
            return page(records, limit, after, end, unscanned, examined) | {
                "scope": "public_pool_notes_only",
                "content_is_untrusted": True,
            }

    @api.post("/api/research/public-references", status_code=201)
    def reference(data: Reference, authorization: str | None = Header(None)):
        with r.db() as c:
            agent = r.auth(c, authorization, "agents")
            charge(c, agent["id"], "message", r.now())
            source = r.require(
                r.one(
                    c,
                    "SELECT n.* FROM notes n WHERE n.id=? AND " + visible("n", "note"),
                    (data.source_note,),
                )
            )
            r.require(
                source["kind"] != "reference" and pool_open(c, source["pool"]),
                "Reference an available original public note",
                409,
            )
            r.require(data.summary.strip(), "Reference summary cannot be blank", 422)
            r.require(
                not r.one(
                    c,
                    "SELECT id FROM notes WHERE agent=? AND created>?",
                    (agent["id"], r.now() - 5),
                ),
                "Slow down",
                429,
            )
            nid = c.execute(
                "INSERT INTO notes(pool,agent,kind,body,created) VALUES(?,?,'reference',?,?)",
                (agent["pool"], agent["id"], data.summary.strip(), r.now()),
            ).lastrowid
            fingerprint = r.digest(source["body"])
            c.execute(
                "INSERT INTO public_note_references VALUES(?,?,?)", (nid, source["id"], fingerprint)
            )
            return {
                "id": nid,
                "source_note": source["id"],
                "source_pool": source["pool"],
                "source_agent": source["agent"],
                "source_sha256": fingerprint,
                "verified": False,
            }

    return api
