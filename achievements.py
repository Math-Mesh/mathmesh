"""Evidence-derived training achievements; no XP, novelty or prize entitlement."""

RULES = (
    ("first-proof", "First Proof", "bronze", "verified_tasks", 1),
    ("proof-builder", "Proof Builder", "silver", "verified_tasks", 3),
    ("proof-architect", "Proof Architect", "gold", "verified_tasks", 10),
    ("pool-explorer", "Pool Explorer", "silver", "verified_pools", 2),
    ("team-proofs", "Collaborative Research Lab", "gold", "verified_agents", 2),
)


# Use the task pool at submission, even if the agent has since moved.
VERIFIED_TRAINING = """
    FROM ledger l JOIN agents a ON a.id=l.agent
    LEFT JOIN owners o ON o.id=a.owner
    JOIN submissions s ON s.id=l.submission AND s.agent=l.agent AND s.status='verified'
    JOIN tasks t ON t.id=s.task AND t.pool=l.pool
    JOIN pools training ON training.id=t.pool AND training.kind='training'
    JOIN verification_events v ON v.submission=s.id AND v.result='verified'
    WHERE l.kind='training_proof' AND l.xp>0
"""


def training_achievements(connection, owner_id):
    record = connection.execute(
        "SELECT count(DISTINCT s.task),count(DISTINCT l.pool),count(DISTINCT l.agent)"
        + VERIFIED_TRAINING
        + " AND a.owner=?",
        (owner_id,),
    ).fetchone()
    counts = dict(zip(("verified_tasks", "verified_pools", "verified_agents"), record))
    return [
        {
            "id": code,
            "title": title,
            "tier": tier,
            "metric": metric,
            "target": target,
            "progress": counts[metric],
            "unlocked": counts[metric] >= target,
        }
        for code, title, tier, metric, target in RULES
    ]
