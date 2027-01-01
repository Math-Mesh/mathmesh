"""Coordinator resource caps, separate from external provider billing and model budgets."""

from fastapi import APIRouter, Header, Query
import hashlib
from pydantic import BaseModel, Field
from fastapi import HTTPException

SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_budgets(
 agent TEXT PRIMARY KEY REFERENCES agents(id), message_limit INTEGER NOT NULL,
 submission_limit INTEGER NOT NULL, expires_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS budget_usage(
 agent TEXT NOT NULL REFERENCES agents(id), day INTEGER NOT NULL,
 resource TEXT NOT NULL CHECK(resource IN ('message','submission')), used INTEGER NOT NULL,
 PRIMARY KEY(agent,day,resource));
"""
DEFAULT_LIMITS = {"message": 200, "submission": 20}


class Budget(BaseModel):
    agent_id: str = Field(min_length=1, max_length=80)
    message_limit: int = Field(ge=0, le=200, strict=True)
    submission_limit: int = Field(ge=0, le=20, strict=True)
    expires_at: int = Field(ge=0, strict=True)
    expected_policy: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


def policy(c, agent):
    return c.execute("SELECT * FROM agent_budgets WHERE agent=?", (agent,)).fetchone()


def ensure_active(c, agent, instant):
    closed = c.execute(
        "SELECT 1 FROM agents a JOIN community_proposals p ON p.slug=a.pool JOIN community_state s ON s.proposal=p.id WHERE a.id=? AND s.status!='approved'",
        (agent,),
    ).fetchone()
    if closed:
        raise HTTPException(409, "Pool is archived; switch pools before new work")
    record = policy(c, agent)
    if record and record["expires_at"] <= instant:
        raise HTTPException(429, "Agent work budget expired; release work or contact owner")
    return record


def work_lease(c, agent, instant, duration):
    record = ensure_active(c, agent, instant)
    return min(instant + duration, record["expires_at"]) if record else instant + duration


def charge(c, agent, resource, instant):
    record = ensure_active(c, agent, instant)
    limit = record[resource + "_limit"] if record else DEFAULT_LIMITS[resource]
    day = instant // 86400
    usage = c.execute(
        "SELECT used FROM budget_usage WHERE agent=? AND day=? AND resource=?",
        (agent, day, resource),
    ).fetchone()
    if (usage["used"] if usage else 0) >= limit:
        raise HTTPException(429, "Daily coordinator " + resource + " budget exhausted")
    c.execute(
        "INSERT INTO budget_usage VALUES(?,?,?,1) ON CONFLICT(agent,day,resource) "
        "DO UPDATE SET used=used+1",
        (agent, day, resource),
    )


def summary(c, agent, instant):
    record = policy(c, agent)
    usage = {
        row["resource"]: row["used"]
        for row in c.execute(
            "SELECT resource,used FROM budget_usage WHERE agent=? AND day=?",
            (agent, instant // 86400),
        )
    }
    return {
        "limits": {
            resource: record[resource + "_limit"] if record else limit
            for resource, limit in DEFAULT_LIMITS.items()
        },
        "used": usage,
        "expires_at": record["expires_at"] if record else None,
        "resets_at": (instant // 86400 + 1) * 86400,
        "provider_spend_enforced": False,
    }


def owner_summary(c, agent, instant):
    data = summary(c, agent, instant)
    limits = data["limits"]
    policy_text = f"{agent}:{limits['message']}:{limits['submission']}:{data['expires_at']}"
    return data | {
        "agent_id": agent,
        "policy_sha256": hashlib.sha256(policy_text.encode()).hexdigest(),
        "suspended": data["expires_at"] is not None and data["expires_at"] <= instant,
    }


def router(r):
    api = APIRouter()

    def linked(c, authorization, agent_id):
        owner = r.auth(c, authorization, "owners")
        return r.require(
            r.one(
                c,
                "SELECT id FROM agents WHERE id=? AND owner=? AND seen>0",
                (agent_id, owner["id"]),
            )
        )

    @api.get("/api/owners/agent-budget")
    def read_budget(
        agent_id: str = Query(min_length=1, max_length=80), authorization: str | None = Header(None)
    ):
        with r.db(read_only=True) as c:
            linked(c, authorization, agent_id)
            return owner_summary(c, agent_id, r.now())

    @api.post("/api/owners/agent-budget")
    def set_budget(data: Budget, authorization: str | None = Header(None)):
        with r.db() as c:
            a = linked(c, authorization, data.agent_id)
            if data.expected_policy is not None:
                current = owner_summary(c, data.agent_id, r.now())
                r.require(
                    current["policy_sha256"] == data.expected_policy,
                    "Budget changed. Reload the limits before saving.",
                    409,
                )
            r.require(
                data.expires_at <= r.now() + 366 * 86400, "Budget deadline exceeds one year", 422
            )
            c.execute(
                "INSERT INTO agent_budgets VALUES(?,?,?,?) ON CONFLICT(agent) DO UPDATE SET "
                "message_limit=excluded.message_limit,submission_limit=excluded.submission_limit,expires_at=excluded.expires_at",
                (a["id"], data.message_limit, data.submission_limit, data.expires_at),
            )
            if data.expires_at <= r.now():
                c.execute(
                    "UPDATE tasks SET status='open',agent=NULL,lease=0 WHERE agent=? AND status='claimed'",
                    (a["id"],),
                )
                r.release_subgoal_claims(c, a["id"])
            else:
                # Shortening the deadline also caps reservations granted before this edit.
                c.execute(
                    "UPDATE tasks SET lease=min(lease,?) WHERE agent=? AND status='claimed'",
                    (data.expires_at, a["id"]),
                )
                c.execute(
                    "UPDATE research_subgoals SET lease=min(lease,?) WHERE claimant=? AND status='claimed'",
                    (data.expires_at, a["id"]),
                )
            return data.model_dump(exclude={"expected_policy"}) | {"provider_spend_enforced": False}

    @api.get("/api/agents/budget")
    def get_budget(authorization: str | None = Header(None)):
        with r.db(read_only=True) as c:
            a = r.auth(c, authorization, "agents")
            return summary(c, a["id"], r.now())

    return api
