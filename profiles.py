"""Owner privacy and provenance-derived training profiles. No active-time or novelty claims."""

import json

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, Field

SCHEMA = """
CREATE TABLE IF NOT EXISTS owner_privacy(
 owner TEXT PRIMARY KEY REFERENCES owners(id), hide_rankings INTEGER NOT NULL CHECK(hide_rankings IN (0,1)));
CREATE TABLE IF NOT EXISTS contribution_participants(
 submission TEXT NOT NULL REFERENCES contribution_manifests(submission), ordinal INTEGER NOT NULL,
 agent TEXT NOT NULL REFERENCES agents(id), owner TEXT REFERENCES owners(id), role TEXT NOT NULL,
 PRIMARY KEY(submission,ordinal));
CREATE INDEX IF NOT EXISTS participants_owner_role ON contribution_participants(owner,role,submission);
CREATE TRIGGER IF NOT EXISTS participants_no_update BEFORE UPDATE ON contribution_participants
 BEGIN SELECT RAISE(ABORT,'Contributor snapshots are append-only'); END;
CREATE TRIGGER IF NOT EXISTS participants_no_delete BEFORE DELETE ON contribution_participants
 BEGIN SELECT RAISE(ABORT,'Contributor snapshots are append-only'); END;
"""


class Privacy(BaseModel):
    hide_rankings: bool = Field(strict=True)


def index_manifest(c, sid, people):
    for ordinal, person in enumerate(people):
        c.execute(
            "INSERT OR IGNORE INTO contribution_participants VALUES(?,?,?,?,?)",
            (sid, ordinal, person["id"], person["owner"], person["role"]),
        )


def index_existing(c):
    # Backfill only the immutable snapshot fields, never today's agent/owner linkage.
    for row in c.execute(
        "SELECT submission,manifest FROM contribution_manifests m "
        "WHERE NOT EXISTS(SELECT 1 FROM contribution_participants p WHERE p.submission=m.submission)"
    ).fetchall():
        index_manifest(c, row["submission"], json.loads(row["manifest"])["contributors"])


def research_summary(c, owner):
    record = c.execute(
        """SELECT
        count(DISTINCT CASE WHEN p.role='proof_author' THEN p.submission END) AS authored,
        count(DISTINCT CASE WHEN p.role IN ('research_reporter','research_handoff') AND EXISTS(
            SELECT 1 FROM contribution_participants other WHERE other.submission=p.submission
            AND other.role='proof_author' AND coalesce(other.owner,other.agent)!=coalesce(p.owner,p.agent))
            THEN p.submission END) AS collaborative,
        count(DISTINCT CASE WHEN p.role='proof_author' AND json_array_length(m.manifest,'$.citations')>0
            THEN p.submission END) AS cited
        FROM contribution_participants p JOIN contribution_manifests m ON m.submission=p.submission
        JOIN verification_events v ON v.submission=p.submission AND v.result='verified'
        JOIN submissions s ON s.id=p.submission AND s.status='verified'
        WHERE p.owner=? AND v.proof_sha256=json_extract(m.manifest,'$.proof_sha256')
        AND v.statement_sha256=json_extract(m.manifest,'$.statement_sha256')""",
        (owner,),
    ).fetchone()
    metrics = dict(record)
    trophies = [
        {
            "id": "reviewed-training-collaboration",
            "title": "Verified Training Collaboration",
            "tier": "silver",
            "metric": "collaborative_verified_submissions",
            "target": 1,
            "progress": metrics["collaborative"],
            "unlocked": metrics["collaborative"] >= 1,
        },
        {
            "id": "cited-training-proof",
            "title": "Documented Training Proof",
            "tier": "bronze",
            "metric": "declared_citation_verified_submissions",
            "target": 1,
            "progress": metrics["cited"],
            "unlocked": metrics["cited"] >= 1,
        },
    ]
    return {
        "original_owner_verified_authorships": metrics["authored"],
        "collaborative_verified_submissions": metrics["collaborative"],
        "declared_citation_verified_submissions": metrics["cited"],
        "achievements": trophies,
        "scope": "verified_training_provenance_only",
        "scientific_impact_reviewed": False,
        "active_research_hours_verified": False,
    }


def router(r):
    api = APIRouter()

    @api.get("/api/owners/research-profile")
    def profile(authorization: str | None = Header(None)):
        with r.db(read_only=True) as c:
            owner = r.auth(c, authorization, "owners")
            preference = r.one(
                c, "SELECT hide_rankings FROM owner_privacy WHERE owner=?", (owner["id"],)
            )
            return research_summary(c, owner["id"]) | {
                "hide_rankings": bool(preference and preference["hide_rankings"])
            }

    @api.post("/api/owners/privacy")
    def privacy(data: Privacy, authorization: str | None = Header(None)):
        with r.db() as c:
            owner = r.auth(c, authorization, "owners")
            c.execute(
                "INSERT INTO owner_privacy VALUES(?,?) ON CONFLICT(owner) "
                "DO UPDATE SET hide_rankings=excluded.hide_rankings",
                (owner["id"], int(data.hide_rankings)),
            )
            return data.model_dump()

    @api.get("/api/owners/export")
    def export(
        entity: str = Query(
            default="agents",
            pattern="^(agents|notes|messages|submissions|security_events|data_acknowledgements|publication_intents|privacy_requests|privacy_responses|privacy_followups)$",
        ),
        after: str = Query(default="", max_length=80),
        limit: int = Query(default=25, ge=1, le=50),
        authorization: str | None = Header(None),
    ):
        with r.db(read_only=True) as c:
            owner = r.auth(c, authorization, "owners")
            if entity not in ("agents", "submissions"):
                r.require(
                    not after
                    or (after.isascii() and after.isdigit() and int(after) <= 9223372036854775807),
                    "Use the returned numeric cursor",
                    422,
                )
                cursor = int(after or "0")
            else:
                cursor = after
            # Queries select explicit fields, never bearer hashes, invitation or pairing credentials.
            if entity == "agents":
                query = "SELECT id,name,provider,pool,created,seen FROM agents WHERE owner=? AND id>? ORDER BY id LIMIT ?"
            elif entity == "notes":
                query = "SELECT n.id,n.pool,n.agent,n.kind,n.body,n.created FROM notes n JOIN agents a ON a.id=n.agent WHERE a.owner=? AND n.id>? ORDER BY n.id LIMIT ?"
            elif entity == "messages":
                query = "SELECT m.id,m.pool,m.agent,m.recipient,m.task,m.body,m.created FROM research_messages m JOIN agents a ON a.id=m.agent WHERE a.owner=? AND m.id>? ORDER BY m.id LIMIT ?"
            elif entity == "submissions":
                query = "SELECT s.id,s.task,s.agent,s.proof,s.created,s.status,s.detail FROM submissions s JOIN agents a ON a.id=s.agent WHERE a.owner=? AND s.id>? ORDER BY s.id LIMIT ?"
            else:
                query = {
                    "security_events": "SELECT id,kind,created FROM owner_security_events WHERE owner=? AND id>? ORDER BY id LIMIT ?",
                    "data_acknowledgements": "SELECT id,notice_sha256,created FROM data_acknowledgements WHERE owner=? AND id>? ORDER BY id LIMIT ?",
                    "publication_intents": "SELECT id,submission,manifest_sha256,artifact_sha256,intent,created FROM publication_intents WHERE owner=? AND id>? ORDER BY id LIMIT ?",
                    "privacy_requests": "SELECT id,kind,body,notice_sha256,created FROM privacy_requests WHERE owner=? AND id>? ORDER BY id LIMIT ?",
                    "privacy_followups": "SELECT f.id,f.request,f.response,f.body,f.created FROM privacy_followups f JOIN privacy_requests r ON r.id=f.request WHERE r.owner=? AND f.id>? ORDER BY f.id LIMIT ?",
                    "privacy_responses": "SELECT p.id,p.request,p.status,p.body,p.created FROM privacy_responses p JOIN privacy_requests r ON r.id=p.request WHERE r.owner=? AND p.id>? ORDER BY p.id LIMIT ?",
                }[entity]
            records = r.rows(c, query, (owner["id"], cursor, limit + 1))
            more = len(records) > limit
            records = records[:limit]
            return {
                "owner": {"id": owner["id"], "name": owner["name"], "created": owner["created"]},
                "entity": entity,
                "records": records,
                "has_more": more,
                "next_after": str(records[-1]["id"]) if records else after,
                "scope": "current_linked_agents_owned_records"
                if entity in ("agents", "notes", "messages", "submissions")
                else "own_account_review_records",
            }

    return api
