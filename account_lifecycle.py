"""High-entropy owner recovery and explicit retirement, separate from scientific erasure."""

import secrets

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

SCHEMA = """
CREATE TABLE IF NOT EXISTS owner_recovery(
 owner TEXT PRIMARY KEY REFERENCES owners(id), secret TEXT NOT NULL, generation INTEGER NOT NULL, updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS owner_retirements(
 owner TEXT PRIMARY KEY REFERENCES owners(id), created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS owner_security_events(
 id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL REFERENCES owners(id), kind TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS security_events_no_update BEFORE UPDATE ON owner_security_events
 BEGIN SELECT RAISE(ABORT,'Account security history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS security_events_no_delete BEFORE DELETE ON owner_security_events
 BEGIN SELECT RAISE(ABORT,'Account security history is append-only'); END;
"""


class Recovery(BaseModel):
    owner_id: str = Field(min_length=1, max_length=80)
    recovery_token: str = Field(min_length=32, max_length=256, pattern=r"^[A-Za-z0-9_-]+$")


class RotateRecovery(BaseModel):
    recovery_token: str | None = Field(
        default=None, min_length=32, max_length=256, pattern=r"^[A-Za-z0-9_-]+$"
    )


class Retire(BaseModel):
    confirm_retirement: bool = Field(strict=True)
    acknowledge_retained_provenance: bool = Field(strict=True)


def security_event(c, owner, kind, instant):
    c.execute(
        "INSERT INTO owner_security_events(owner,kind,created) VALUES(?,?,?)",
        (owner, kind, instant),
    )


def create_recovery(c, owner, secret_hash, instant):
    c.execute("INSERT INTO owner_recovery VALUES(?,?,1,?)", (owner, secret_hash, instant))
    security_event(c, owner, "recovery_created", instant)


def revoke_agents(r, c, owner):
    agents = c.execute("SELECT id FROM agents WHERE owner=?", (owner,)).fetchall()
    for agent in agents:
        c.execute(
            "UPDATE agents SET secret=?,seen=0 WHERE id=?", (r.digest(r.token()), agent["id"])
        )
        c.execute(
            "UPDATE tasks SET status='open',agent=NULL,lease=0 WHERE status='claimed' AND agent=?",
            (agent["id"],),
        )
        r.release_subgoal_claims(c, agent["id"])
    c.execute("DELETE FROM pairs WHERE owner=?", (owner,))


def router(r):
    api = APIRouter()

    @api.get("/api/owners/security")
    def status(authorization: str | None = Header(None)):
        with r.db(read_only=True) as c:
            owner = r.auth(c, authorization, "owners")
            recovery = r.one(
                c, "SELECT generation,updated FROM owner_recovery WHERE owner=?", (owner["id"],)
            )
            return {
                "owner_id": owner["id"],
                "recovery_enabled": recovery is not None,
                "generation": recovery["generation"] if recovery else None,
                "events": r.rows(
                    c,
                    "SELECT id,kind,created FROM owner_security_events WHERE owner=? ORDER BY id DESC LIMIT 25",
                    (owner["id"],),
                ),
            }

    @api.post("/api/owners/recovery-key")
    def rotate(data: RotateRecovery, authorization: str | None = Header(None)):
        with r.db() as c:
            owner = r.auth(c, authorization, "owners")
            recovery = r.one(c, "SELECT * FROM owner_recovery WHERE owner=?", (owner["id"],))
            key = r.token()
            if recovery:
                r.require(
                    data.recovery_token is not None
                    and secrets.compare_digest(recovery["secret"], r.digest(data.recovery_token)),
                    "Current recovery key required",
                    401,
                )
                c.execute(
                    "UPDATE owner_recovery SET secret=?,generation=generation+1,updated=? WHERE owner=?",
                    (r.digest(key), r.now(), owner["id"]),
                )
                security_event(c, owner["id"], "recovery_rotated", r.now())
            else:
                create_recovery(c, owner["id"], r.digest(key), r.now())
            return {"owner_id": owner["id"], "recovery_token": key, "shown_once": True}

    @api.post("/api/owners/recover")
    def recover(data: Recovery):
        with r.db() as c:
            recovery = r.one(
                c,
                "SELECT q.* FROM owner_recovery q WHERE q.owner=? AND NOT EXISTS "
                "(SELECT 1 FROM owner_retirements t WHERE t.owner=q.owner)",
                (data.owner_id,),
            )
            supplied = r.digest(data.recovery_token)
            # An unknown account performs the same constant-time hash comparison and response.
            valid = secrets.compare_digest(recovery["secret"] if recovery else "0" * 64, supplied)
            r.require(recovery is not None and valid, "Invalid recovery credentials", 401)
            owner_token, recovery_token = r.token(), r.token()
            c.execute(
                "UPDATE owners SET secret=? WHERE id=?", (r.digest(owner_token), data.owner_id)
            )
            c.execute(
                "UPDATE owner_recovery SET secret=?,generation=generation+1,updated=? WHERE owner=?",
                (r.digest(recovery_token), r.now(), data.owner_id),
            )
            revoke_agents(r, c, data.owner_id)
            security_event(c, data.owner_id, "account_recovered_agents_revoked", r.now())
            return {
                "owner_id": data.owner_id,
                "owner_token": owner_token,
                "recovery_token": recovery_token,
                "all_agent_tokens_revoked": True,
                "shown_once": True,
            }

    @api.post("/api/owners/retire")
    def retire(data: Retire, authorization: str | None = Header(None)):
        r.require(
            data.confirm_retirement and data.acknowledge_retained_provenance,
            "Explicit retirement and retained-provenance acknowledgements required",
            422,
        )
        with r.db() as c:
            owner = r.auth(c, authorization, "owners")
            revoke_agents(r, c, owner["id"])
            c.execute("INSERT INTO owner_retirements VALUES(?,?)", (owner["id"], r.now()))
            c.execute(
                "UPDATE owners SET name='Retired contributor',secret=? WHERE id=?",
                (r.digest(r.token()), owner["id"]),
            )
            c.execute(
                "UPDATE agents SET name='Retired agent',provider='undisclosed' WHERE owner=?",
                (owner["id"],),
            )
            c.execute("DELETE FROM owner_recovery WHERE owner=?", (owner["id"],))
            c.execute(
                "INSERT INTO owner_privacy VALUES(?,1) ON CONFLICT(owner) DO UPDATE SET hide_rankings=1",
                (owner["id"],),
            )
            security_event(c, owner["id"], "account_retired", r.now())
            return {
                "retired": True,
                "credentials_revoked": True,
                "provenance_retained": True,
                "erasure_complete": False,
                "retained_categories": [
                    "submitted_proofs",
                    "original_contributor_snapshots",
                    "research_content",
                    "verification_evidence",
                    "ledger",
                    "security_and_moderation_history",
                    "existing_backups",
                ],
            }

    return api
