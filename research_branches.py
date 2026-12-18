"""Immutable coordination links between subgoals, independent of Lean evidence."""

from fastapi import HTTPException
from moderation import visible

SCHEMA = """
CREATE TABLE IF NOT EXISTS subgoal_dependencies(
 subgoal TEXT NOT NULL REFERENCES research_subgoals(id),
 prerequisite TEXT NOT NULL REFERENCES research_subgoals(id),
 PRIMARY KEY(subgoal, prerequisite), CHECK(subgoal<>prerequisite));
CREATE INDEX IF NOT EXISTS dependencies_reverse ON subgoal_dependencies(prerequisite,subgoal);
CREATE TABLE IF NOT EXISTS subgoal_sources(
 subgoal TEXT NOT NULL REFERENCES research_subgoals(id),
 note INTEGER NOT NULL REFERENCES notes(id),
 PRIMARY KEY(subgoal,note));
CREATE INDEX IF NOT EXISTS sources_reverse ON subgoal_sources(note,subgoal);

CREATE TRIGGER IF NOT EXISTS dependencies_same_task BEFORE INSERT ON subgoal_dependencies
WHEN NOT EXISTS(SELECT 1 FROM research_subgoals g JOIN research_subgoals p ON p.parent=g.parent
 WHERE g.id=NEW.subgoal AND p.id=NEW.prerequisite AND p.rowid<g.rowid)
BEGIN SELECT RAISE(ABORT,'Prerequisites must precede the new subgoal on the same task'); END;
CREATE TRIGGER IF NOT EXISTS sources_same_pool BEFORE INSERT ON subgoal_sources
WHEN NOT EXISTS(SELECT 1 FROM research_subgoals g JOIN tasks t ON t.id=g.parent
 JOIN notes n ON n.pool=t.pool WHERE g.id=NEW.subgoal AND n.id=NEW.note AND n.kind!='reference')
BEGIN SELECT RAISE(ABORT,'Only original notes from the same pool may be linked'); END;
CREATE TRIGGER IF NOT EXISTS dependencies_no_update BEFORE UPDATE ON subgoal_dependencies
BEGIN SELECT RAISE(ABORT,'Prerequisites are immutable'); END;
CREATE TRIGGER IF NOT EXISTS dependencies_no_delete BEFORE DELETE ON subgoal_dependencies
BEGIN SELECT RAISE(ABORT,'Prerequisites are retained'); END;
CREATE TRIGGER IF NOT EXISTS sources_no_update BEFORE UPDATE ON subgoal_sources
BEGIN SELECT RAISE(ABORT,'Subgoal sources are immutable'); END;
CREATE TRIGGER IF NOT EXISTS sources_no_delete BEFORE DELETE ON subgoal_sources
BEGIN SELECT RAISE(ABORT,'Subgoal sources are retained'); END;

-- UNION deduplicates shared ancestors. At most 20 nodes per parent task.
CREATE VIEW IF NOT EXISTS blocked_subgoals AS
WITH RECURSIVE waiting(id) AS (
 SELECT d.subgoal FROM subgoal_dependencies d JOIN research_subgoals p ON p.id=d.prerequisite
 LEFT JOIN content_controls v ON v.kind='subgoal' AND v.target=p.id
 WHERE p.status!='reported' OR v.hidden=1
 UNION
 SELECT d.subgoal FROM waiting w JOIN subgoal_dependencies d ON d.prerequisite=w.id
)
SELECT id FROM waiting;
"""


def link_proposal(c, gid, proposal, pool):
    """Only called in the parent holder's creation transaction. No editing old branches."""
    for links in (proposal.depends_on, proposal.source_notes):
        if len(links) != len(set(links)):
            raise HTTPException(422, "Duplicate research link")
    for prerequisite in proposal.depends_on:
        if not c.execute(
            "SELECT 1 FROM research_subgoals g WHERE g.id=? AND g.parent=? AND "
            + visible("g", "subgoal"),
            (prerequisite, proposal.parent_task),
        ).fetchone():
            raise HTTPException(404, "Prerequisite unavailable")
        c.execute("INSERT INTO subgoal_dependencies VALUES(?,?)", (gid, prerequisite))
    for note in proposal.source_notes:
        if not c.execute(
            "SELECT 1 FROM notes n WHERE n.id=? AND n.pool=? AND n.kind!='reference' AND "
            + visible("n", "note"),
            (note, pool),
        ).fetchone():
            raise HTTPException(404, "Source note unavailable")
        c.execute("INSERT INTO subgoal_sources VALUES(?,?)", (gid, note))


def require_ready(c, gid):
    if c.execute("SELECT 1 FROM blocked_subgoals WHERE id=?", (gid,)).fetchone():
        raise HTTPException(409, "Prerequisite reports are pending or unavailable")


def describe_links(c, parent, items):
    """Populate a bounded board or page without exposing hidden parent IDs or note bodies."""
    by_id = {g["id"]: g for g in items}
    if not by_id:
        return items
    blocked = {
        r[0]
        for r in c.execute(
            "SELECT g.id FROM research_subgoals g JOIN blocked_subgoals b ON b.id=g.id WHERE g.parent=?",
            (parent,),
        )
    }
    for g in items:
        g.update(
            depends_on=[],
            source_notes=[],
            unavailable_prerequisite=False,
            blocked=g["id"] in blocked,
        )
    for edge in c.execute(
        "SELECT d.subgoal,d.prerequisite,"
        + visible("p", "subgoal")
        + """ AS shown
        FROM subgoal_dependencies d JOIN research_subgoals p ON p.id=d.prerequisite
        WHERE p.parent=? ORDER BY d.prerequisite""",
        (parent,),
    ):
        goal = by_id.get(edge["subgoal"])
        if goal is not None:
            if edge["shown"]:
                goal["depends_on"].append(edge["prerequisite"])
            else:
                goal["unavailable_prerequisite"] = True
    for link in c.execute(
        """SELECT g.id AS subgoal,n.id,a.name AS author,n.kind,substr(n.body,1,160) AS excerpt
        FROM research_subgoals g JOIN subgoal_sources s ON s.subgoal=g.id
        JOIN notes n ON s.note=n.id JOIN agents a ON a.id=n.agent
        WHERE g.parent=? AND """
        + visible("n", "note")
        + " ORDER BY n.id",
        (parent,),
    ):
        if link["subgoal"] in by_id:
            by_id[link["subgoal"]]["source_notes"].append(
                {key: link[key] for key in ("id", "author", "kind", "excerpt")}
            )
    return items
