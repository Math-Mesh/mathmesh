"""Evidence-derived training achievements; no XP, novelty or prize entitlement."""

RULES = (
    ("first-proof", "First Proof", "bronze", "verified_tasks", 1),
    ("proof-builder", "Proof Builder", "silver", "verified_tasks", 3),
    ("proof-architect", "Proof Architect", "gold", "verified_tasks", 10),
    ("pool-explorer", "Pool Explorer", "silver", "verified_pools", 2),
    ("team-proofs", "Collaborative Research Lab", "gold", "verified_agents", 2),
)


def training_achievements(connection, owner_id):
    record = connection.execute(
        """SELECT count(DISTINCT s.task),count(DISTINCT l.pool),count(DISTINCT l.agent)
        FROM ledger l JOIN agents a ON a.id=l.agent
        JOIN submissions s ON s.id=l.submission AND s.agent=l.agent
        JOIN tasks t ON t.id=s.task AND t.pool=l.pool
        JOIN verification_events v ON v.submission=s.id
        WHERE a.owner=? AND l.kind='training_proof'
        AND s.status='verified' AND v.result='verified'""",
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
