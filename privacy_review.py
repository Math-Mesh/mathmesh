"""Versioned data acknowledgement, scoped publication-review intent and privacy casework."""

import hashlib
import json
from typing import Annotated
from fastapi import APIRouter, Header, Path, Query
from pydantic import BaseModel, Field
from operator_access import operator_identity
from moderation import audit_event

NOTICE_VERSION = "2026-12-07-private-alpha-v1"
NOTICE = {
    "version": NOTICE_VERSION,
    "public": [
        "Pool metadata, public notes, training ranks unless hidden, original attribution shown through scoped APIs"
    ],
    "private": [
        "Owner and recovery hashes, private agent communication, account exports, privacy requests, operator audit"
    ],
    "retention": [
        "Message bodies can expire with a hash receipt; identity, anti-abuse and provenance records remain",
        "Retirement revokes access and replaces current names; research, original snapshots, evidence and backups remain",
        "Current controls do not promise complete erasure or recall of copies held by others",
    ],
    "publication": [
        "Proof verification does not authorize scientific publication",
        "Contributor intent permits review of an exact artifact only; rights, license, equivalence and independent review remain required",
        "Never submit credentials, personal information or proprietary material in research text",
    ],
}
NOTICE_SHA = hashlib.sha256(
    json.dumps(NOTICE, sort_keys=True, separators=(",", ":")).encode()
).hexdigest()
SCHEMA = """
CREATE TABLE IF NOT EXISTS data_acknowledgements(id INTEGER PRIMARY KEY AUTOINCREMENT,owner TEXT NOT NULL REFERENCES owners(id),notice_sha256 TEXT NOT NULL,created INTEGER NOT NULL,UNIQUE(owner,notice_sha256));
CREATE TABLE IF NOT EXISTS publication_intents(id INTEGER PRIMARY KEY AUTOINCREMENT,submission TEXT NOT NULL REFERENCES contribution_manifests(submission),owner TEXT NOT NULL REFERENCES owners(id),manifest_sha256 TEXT NOT NULL,artifact_sha256 TEXT NOT NULL,intent TEXT NOT NULL CHECK(intent IN ('allow_review','withdraw')),created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS publication_intents_current ON publication_intents(submission,owner,id);
CREATE TABLE IF NOT EXISTS privacy_requests(id INTEGER PRIMARY KEY AUTOINCREMENT,owner TEXT NOT NULL REFERENCES owners(id),kind TEXT NOT NULL,body TEXT NOT NULL,notice_sha256 TEXT NOT NULL,created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS privacy_responses(id INTEGER PRIMARY KEY AUTOINCREMENT,request INTEGER NOT NULL REFERENCES privacy_requests(id),operator TEXT NOT NULL,status TEXT NOT NULL,body TEXT NOT NULL,created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS privacy_followups(id INTEGER PRIMARY KEY AUTOINCREMENT,request INTEGER NOT NULL REFERENCES privacy_requests(id),response INTEGER NOT NULL REFERENCES privacy_responses(id),body TEXT NOT NULL,created INTEGER NOT NULL,UNIQUE(request,response));
CREATE INDEX IF NOT EXISTS privacy_requests_owner ON privacy_requests(owner,id);
CREATE INDEX IF NOT EXISTS privacy_responses_request ON privacy_responses(request,id);
"""
for table in [
    "data_acknowledgements",
    "publication_intents",
    "privacy_requests",
    "privacy_responses",
    "privacy_followups",
]:
    for operation in ["UPDATE", "DELETE"]:
        SCHEMA += f"CREATE TRIGGER IF NOT EXISTS {table}_no_{operation.lower()} BEFORE {operation} ON {table} BEGIN SELECT RAISE(ABORT,'Privacy review history is append-only'); END;\n"
ID = Annotated[int, Path(ge=1, le=9223372036854775807)]


class Acknowledge(BaseModel):
    notice_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    acknowledged: bool = Field(strict=True)


class Intent(BaseModel):
    expected_intent_id: int = Field(default=0, ge=0, le=9223372036854775807, strict=True)
    manifest_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    artifact_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    intent: str = Field(pattern="^(allow_review|withdraw)$")


class PrivacyRequest(BaseModel):
    kind: str = Field(pattern="^(access|correction|erasure|retention_review)$")
    body: str = Field(min_length=1, max_length=2000)


class Followup(BaseModel):
    model_config = {"extra": "forbid"}
    expected_response_id: int = Field(ge=1, le=9223372036854775807)
    body: str = Field(min_length=1, max_length=2000)


class Response(BaseModel):
    expected_response_id: int = Field(ge=0, le=9223372036854775807)
    expected_followup_id: int = Field(default=0, ge=0, le=9223372036854775807)
    status: str = Field(pattern="^(open|needs_information|reviewed)$")
    body: str = Field(min_length=1, max_length=2000)


def router(r):
    api = APIRouter()

    def own_submission(c, owner, sid):
        r.require(len(sid) <= 80, "Not found", 404)
        r.require(
            r.one(
                c,
                "SELECT 1 FROM contribution_participants WHERE submission=? AND owner=?",
                (sid, owner),
            ),
            "Not found",
            404,
        )
        manifest = r.require(
            r.one(c, "SELECT * FROM contribution_manifests WHERE submission=?", (sid,))
        )
        artifact = r.one(c, "SELECT sha256 FROM compiler_archives WHERE submission=?", (sid,))
        return manifest, artifact

    def requests(c, owner, after, limit):
        records = r.rows(
            c,
            "SELECT * FROM privacy_requests WHERE id>? "
            + ("AND owner=? " if owner else "")
            + "ORDER BY id LIMIT ?",
            ((after, owner, limit + 1) if owner else (after, limit + 1)),
        )
        more = len(records) > limit
        records = records[:limit]
        for row in records:
            row["responses"] = r.rows(
                c,
                "SELECT id,status,body,created FROM privacy_responses WHERE request=? ORDER BY id DESC LIMIT 20",
                (row["id"],),
            )
            row["status"] = row["responses"][0]["status"] if row["responses"] else "open"
            row["latest_response_id"] = row["responses"][0]["id"] if row["responses"] else 0
            row["followups"] = r.rows(
                c,
                "SELECT id,response,body,created FROM privacy_followups WHERE request=? ORDER BY id DESC LIMIT 20",
                (row["id"],),
            )
            row["latest_followup_id"] = row["followups"][0]["id"] if row["followups"] else 0
            row["erasure_complete"] = False
        return {
            "requests": records,
            "has_more": more,
            "next_after": records[-1]["id"] if records else after,
            "review_is_not_erasure": True,
        }

    @api.get("/api/research/data-notice")
    def notice():
        return {"notice": NOTICE, "sha256": NOTICE_SHA, "legal_policy_approved": False}

    @api.get("/api/owners/data-notice")
    def current(authorization: str | None = Header(None)):
        with r.db(read_only=True) as c:
            owner = r.auth(c, authorization, "owners")
            row = r.one(
                c,
                "SELECT id,created FROM data_acknowledgements WHERE owner=? AND notice_sha256=?",
                (owner["id"], NOTICE_SHA),
            )
            return {
                "notice": NOTICE,
                "sha256": NOTICE_SHA,
                "acknowledgement": dict(row) if row else None,
                "legal_policy_approved": False,
            }

    @api.post("/api/owners/data-notice")
    def acknowledge(data: Acknowledge, authorization: str | None = Header(None)):
        with r.db() as c:
            owner = r.auth(c, authorization, "owners")
            r.require(
                data.acknowledged and data.notice_sha256 == NOTICE_SHA,
                "Acknowledge the current data notice",
                409,
            )
            c.execute(
                "INSERT OR IGNORE INTO data_acknowledgements(owner,notice_sha256,created) VALUES(?,?,?)",
                (owner["id"], NOTICE_SHA, r.now()),
            )
            return {"acknowledged": True, "sha256": NOTICE_SHA, "publication_authorized": False}

    @api.get("/api/owners/publication-review/{sid}")
    def publication_status(sid: str, authorization: str | None = Header(None)):
        with r.db(read_only=True) as c:
            owner = r.auth(c, authorization, "owners")
            manifest, artifact = own_submission(c, owner["id"], sid)
            people = json.loads(manifest["manifest"])["contributors"]
            owners = {p["owner"] for p in people if p["owner"]}
            approved = 0
            for identity in owners:
                intent = r.one(
                    c,
                    "SELECT * FROM publication_intents WHERE submission=? AND owner=? ORDER BY id DESC LIMIT 1",
                    (sid, identity),
                )
                retired = r.one(c, "SELECT 1 FROM owner_retirements WHERE owner=?", (identity,))
                if (
                    intent
                    and not retired
                    and artifact
                    and intent["intent"] == "allow_review"
                    and intent["manifest_sha256"] == manifest["sha256"]
                    and intent["artifact_sha256"] == artifact["sha256"]
                ):
                    approved += 1
            own = r.one(
                c,
                "SELECT id,intent,created FROM publication_intents WHERE submission=? AND owner=? ORDER BY id DESC LIMIT 1",
                (sid, owner["id"]),
            )
            return {
                "submission": sid,
                "manifest_sha256": manifest["sha256"],
                "artifact_sha256": artifact["sha256"] if artifact else None,
                "original_owners": len(owners),
                "owners_allowing_review": approved,
                "unowned_contributor_present": any(not p["owner"] for p in people),
                "eligible_for_review": bool(
                    artifact and approved == len(owners) and not any(not p["owner"] for p in people)
                ),
                "own_latest_intent": dict(own) if own else None,
                "publication_authorized": False,
                "remaining_review": [
                    "rights and source licenses",
                    "exact mathematical equivalence and axioms",
                    "independent scientific review",
                    "explicit release approval",
                ],
            }

    @api.post("/api/owners/publication-review/{sid}")
    def publication_intent(sid: str, data: Intent, authorization: str | None = Header(None)):
        with r.db() as c:
            owner = r.auth(c, authorization, "owners")
            manifest, artifact = own_submission(c, owner["id"], sid)
            r.require(
                artifact
                and artifact["sha256"] == data.artifact_sha256
                and manifest["sha256"] == data.manifest_sha256,
                "Review the exact current artifact and contributor manifest",
                409,
            )
            if data.intent == "allow_review":
                r.require(
                    r.one(
                        c,
                        "SELECT 1 FROM data_acknowledgements WHERE owner=? AND notice_sha256=?",
                        (owner["id"], NOTICE_SHA),
                    ),
                    "Read and acknowledge the current data notice first",
                    409,
                )
            count = r.one(
                c,
                "SELECT count(*) n FROM publication_intents WHERE submission=? AND owner=?",
                (sid, owner["id"]),
            )["n"]
            latest = r.one(
                c,
                "SELECT id,intent,manifest_sha256,artifact_sha256 FROM publication_intents WHERE submission=? AND owner=? ORDER BY id DESC LIMIT 1",
                (sid, owner["id"]),
            )
            if (
                latest
                and latest["intent"] == data.intent
                and latest["manifest_sha256"] == data.manifest_sha256
                and latest["artifact_sha256"] == data.artifact_sha256
            ):
                return {"recorded": True, "intent": data.intent, "publication_authorized": False}
            # A delayed allow request must never undo a newer withdrawal.
            # Exact retries above are harmless. Withdrawal remains unconditional.
            if data.intent == "allow_review":
                r.require(
                    data.expected_intent_id == (latest["id"] if latest else 0),
                    "Review intent changed. Reload before allowing review.",
                    409,
                )
            r.require(
                count < 50 or data.intent == "withdraw",
                "Publication intent review limit reached",
                429,
            )
            c.execute(
                "INSERT INTO publication_intents(submission,owner,manifest_sha256,artifact_sha256,intent,created) VALUES(?,?,?,?,?,?)",
                (
                    sid,
                    owner["id"],
                    data.manifest_sha256,
                    data.artifact_sha256,
                    data.intent,
                    r.now(),
                ),
            )
            return {"recorded": True, "intent": data.intent, "publication_authorized": False}

    @api.post("/api/owners/privacy-requests", status_code=201)
    def create(data: PrivacyRequest, authorization: str | None = Header(None)):
        with r.db() as c:
            owner = r.auth(c, authorization, "owners")
            body = data.body.strip()
            r.require(body, "Request cannot be blank", 422)
            r.require(
                r.one(c, "SELECT count(*) n FROM privacy_requests WHERE owner=?", (owner["id"],))[
                    "n"
                ]
                < 30,
                "Privacy request review limit reached",
                429,
            )
            rid = c.execute(
                "INSERT INTO privacy_requests(owner,kind,body,notice_sha256,created) VALUES(?,?,?,?,?)",
                (owner["id"], data.kind, body, NOTICE_SHA, r.now()),
            ).lastrowid
            return {"id": rid, "status": "open", "erasure_complete": False}

    @api.get("/api/owners/privacy-requests")
    def own_requests(
        after: int = Query(0, ge=0, le=9223372036854775807),
        limit: int = Query(10, ge=1, le=20),
        authorization: str | None = Header(None),
    ):
        with r.db(read_only=True) as c:
            owner = r.auth(c, authorization, "owners")
            return requests(c, owner["id"], after, limit)

    @api.post("/api/owners/privacy-requests/{rid}/followup", status_code=201)
    def followup(rid: ID, data: Followup, authorization: str | None = Header(None)):
        with r.db() as c:
            owner = r.auth(c, authorization, "owners")
            r.require(
                r.one(
                    c, "SELECT 1 FROM privacy_requests WHERE id=? AND owner=?", (rid, owner["id"])
                )
            )
            latest = r.one(
                c,
                "SELECT id,status FROM privacy_responses WHERE request=? ORDER BY id DESC LIMIT 1",
                (rid,),
            )
            r.require(
                latest
                and latest["id"] == data.expected_response_id
                and latest["status"] == "needs_information",
                "Privacy review changed or is not awaiting information",
                409,
            )
            body = data.body.strip()
            r.require(body, "Follow-up cannot be blank", 422)
            existing = r.one(
                c,
                "SELECT id,body FROM privacy_followups WHERE request=? AND response=?",
                (rid, latest["id"]),
            )
            if existing:
                r.require(
                    existing["body"] == body, "Information already supplied for this response", 409
                )
                return {"id": existing["id"], "replayed": True, "erasure_complete": False}
            fid = c.execute(
                "INSERT INTO privacy_followups(request,response,body,created) VALUES(?,?,?,?)",
                (rid, latest["id"], body, r.now()),
            ).lastrowid
            return {"id": fid, "replayed": False, "erasure_complete": False}

    @api.get("/api/admin/privacy-requests")
    def admin_requests(
        after: int = Query(0, ge=0, le=9223372036854775807),
        limit: int = Query(10, ge=1, le=20),
        authorization: str | None = Header(None),
    ):
        actor = operator_identity(r, authorization, "privacy")
        with r.db() as c:
            result = requests(c, None, after, limit)
            audit_event(r, c, actor, "privacy_read")
            return result

    @api.get("/api/owners/privacy-requests/{rid}/history")
    def history(
        rid: ID,
        after: int = Query(0, ge=0, le=9223372036854775807),
        limit: int = Query(25, ge=1, le=50),
        authorization: str | None = Header(None),
    ):
        with r.db(read_only=True) as c:
            owner = r.auth(c, authorization, "owners")
            r.require(
                r.one(
                    c, "SELECT 1 FROM privacy_requests WHERE id=? AND owner=?", (rid, owner["id"])
                )
            )
            records = r.rows(
                c,
                "SELECT id,status,body,created FROM privacy_responses WHERE request=? AND id>? ORDER BY id LIMIT ?",
                (rid, after, limit + 1),
            )
            more = len(records) > limit
            records = records[:limit]
            return {
                "responses": records,
                "has_more": more,
                "next_after": records[-1]["id"] if records else after,
            }

    @api.post("/api/admin/privacy-requests/{rid}/response")
    def respond(rid: ID, data: Response, authorization: str | None = Header(None)):
        actor = operator_identity(r, authorization, "privacy")
        with r.db() as c:
            r.require(r.one(c, "SELECT 1 FROM privacy_requests WHERE id=?", (rid,)))
            latest = r.one(
                c,
                "SELECT id FROM privacy_responses WHERE request=? ORDER BY id DESC LIMIT 1",
                (rid,),
            )
            r.require(
                (latest["id"] if latest else 0) == data.expected_response_id,
                "Privacy case changed; refresh before responding",
                409,
            )
            latest_followup = r.one(
                c,
                "SELECT id FROM privacy_followups WHERE request=? ORDER BY id DESC LIMIT 1",
                (rid,),
            )
            r.require(
                (latest_followup["id"] if latest_followup else 0) == data.expected_followup_id,
                "Owner information changed; refresh before responding",
                409,
            )
            r.require(
                r.one(c, "SELECT count(*) n FROM privacy_responses WHERE request=?", (rid,))["n"]
                < 100,
                "Privacy review history limit reached",
                429,
            )
            r.require(data.body.strip(), "Response cannot be blank", 422)
            c.execute(
                "INSERT INTO privacy_responses(request,operator,status,body,created) VALUES(?,?,?,?,?)",
                (rid, actor, data.status, data.body.strip(), r.now()),
            )
            audit_event(r, c, actor, "privacy_response", "privacy_request", str(rid), data.status)
            return {"status": data.status, "erasure_complete": False, "review_is_not_erasure": True}

    return api
