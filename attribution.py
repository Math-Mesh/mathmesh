"""Submission-time provenance snapshots. No scientific novelty or merit is inferred."""

import hashlib
import json

from profiles import index_manifest

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field, field_validator
from urllib.parse import urlsplit

SCHEMA = """
CREATE TABLE IF NOT EXISTS contribution_manifests(
 submission TEXT PRIMARY KEY REFERENCES submissions(id),
 manifest TEXT NOT NULL, sha256 TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS contribution_events(
 id INTEGER PRIMARY KEY AUTOINCREMENT, submission TEXT NOT NULL REFERENCES contribution_manifests(submission),
 actor TEXT NOT NULL, actor_type TEXT NOT NULL CHECK(actor_type IN ('agent','owner')),
 kind TEXT NOT NULL CHECK(kind IN ('correction','appeal')), body TEXT NOT NULL, created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS contribution_events_submission ON contribution_events(submission,id);
CREATE TRIGGER IF NOT EXISTS manifest_no_update BEFORE UPDATE ON contribution_manifests
 BEGIN SELECT RAISE(ABORT,'Attribution is append-only'); END;
CREATE TRIGGER IF NOT EXISTS manifest_no_delete BEFORE DELETE ON contribution_manifests
 BEGIN SELECT RAISE(ABORT,'Attribution is append-only'); END;
CREATE TRIGGER IF NOT EXISTS contribution_events_no_update BEFORE UPDATE ON contribution_events
 BEGIN SELECT RAISE(ABORT,'Attribution history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS contribution_events_no_delete BEFORE DELETE ON contribution_events
 BEGIN SELECT RAISE(ABORT,'Attribution history is append-only'); END;
"""


class Citation(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    url: str = Field(min_length=1, max_length=1000)
    license: str = Field(min_length=1, max_length=120)

    @field_validator("url")
    @classmethod
    def safe_url(cls, value):
        parsed = urlsplit(value)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or any(ord(c) <= 32 for c in value)
        ):
            raise ValueError("Use a public HTTP(S) source URL without credentials")
        return value


class AttributionEvent(BaseModel):
    kind: str = Field(pattern="^(correction|appeal)$")
    body: str = Field(min_length=1, max_length=2000)


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()


def capture(c, sid, task, author, proof, citations, created):
    """Called in the submission transaction. Never backfill guessed historical ownership."""

    def person(agent, role, source, content):
        row = dict(
            c.execute(
                "SELECT a.id,a.name,a.provider,a.owner,o.name AS owner_name "
                "FROM agents a LEFT JOIN owners o ON o.id=a.owner WHERE a.id=?",
                (agent,),
            ).fetchone()
        )
        return row | {"role": role, "source": source, "content_sha256": fingerprint(content)}

    people = [person(author["id"], "proof_author", sid, proof)]
    reports = c.execute(
        "SELECT * FROM research_subgoals WHERE parent=? AND status='reported' ORDER BY id",
        (task["id"],),
    ).fetchall()
    for report in reports:
        people.append(
            person(report["creator"], "subgoal_proposer", report["id"], report["description"])
        )
        people.append(
            person(report["reporter"], "research_reporter", report["id"], report["report"])
        )
    handoffs = c.execute(
        "SELECT n.id,n.agent,n.body FROM research_handoffs h "
        "JOIN notes n ON n.id=h.note WHERE h.task=? ORDER BY n.id",
        (task["id"],),
    ).fetchall()
    for handoff in handoffs:
        people.append(
            person(handoff["agent"], "research_handoff", str(handoff["id"]), handoff["body"])
        )
    manifest = {
        "version": 1,
        "submission": sid,
        "task": task["id"],
        "pool": task["pool"],
        "statement": task["statement"],
        "statement_sha256": fingerprint(task["statement"]),
        "proof_sha256": fingerprint(proof),
        "contributors": people,
        "citations": [citation.model_dump() for citation in citations],
        "created": created,
        "claim": "training_formalization",
        "novelty_reviewed": False,
        "reports_are_unverified": True,
    }
    encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    c.execute(
        "INSERT INTO contribution_manifests VALUES(?,?,?,?)",
        (sid, encoded, fingerprint(encoded), created),
    )

    index_manifest(c, sid, people)


def router(r):
    api = APIRouter()

    def context(c, sid, authorization):
        stored = r.require(
            r.one(c, "SELECT * FROM contribution_manifests WHERE submission=?", (sid,))
        )
        manifest = json.loads(stored["manifest"])
        # A token is never accepted as another principal type implicitly.
        agent = (
            r.one(c, "SELECT * FROM agents WHERE secret=?", (r.digest(authorization[7:]),))
            if authorization and authorization.startswith("Bearer ")
            else None
        )
        if agent:
            r.require(agent["pool"] == manifest["pool"], "Not found", 404)
            return stored, manifest, agent["id"], "agent"
        owner = r.auth(c, authorization, "owners")
        r.require(
            any(p["owner"] == owner["id"] for p in manifest["contributors"]), "Not found", 404
        )
        return stored, manifest, owner["id"], "owner"

    @api.get("/api/research/attribution/{sid}")
    def read(sid: str, authorization: str | None = Header(None)):
        with r.db(read_only=True) as c:
            stored, manifest, _, _ = context(c, sid, authorization)
            history = r.rows(
                c,
                "SELECT id,actor,actor_type,kind,body,created FROM contribution_events "
                "WHERE submission=? ORDER BY id LIMIT 100",
                (sid,),
            )
            evidence = r.one(
                c,
                "SELECT proof_sha256,statement_sha256,toolchain,mathlib_revision,image,result "
                "FROM verification_events WHERE submission=?",
                (sid,),
            )
            return {
                "manifest": manifest,
                "manifest_sha256": stored["sha256"],
                "events": history,
                "verification": dict(evidence) if evidence else None,
                "publication_reviewed": False,
            }

    @api.post("/api/research/attribution/{sid}/events", status_code=201)
    def append(sid: str, data: AttributionEvent, authorization: str | None = Header(None)):
        with r.db() as c:
            _, manifest, actor, actor_type = context(c, sid, authorization)
            r.require(
                any(
                    p["id" if actor_type == "agent" else "owner"] == actor
                    for p in manifest["contributors"]
                ),
                "Original contributor required",
                403,
            )
            body = data.body.strip()
            r.require(body, "History event cannot be blank", 422)
            count = r.one(
                c, "SELECT count(*) n FROM contribution_events WHERE submission=?", (sid,)
            )["n"]
            r.require(count < 100, "Attribution history limit reached; contact operator", 409)
            eid = c.execute(
                "INSERT INTO contribution_events(submission,actor,actor_type,kind,body,created) "
                "VALUES(?,?,?,?,?,?)",
                (sid, actor, actor_type, data.kind, body, r.now()),
            ).lastrowid
            return {"id": eid, "reviewed": False}

    return api
