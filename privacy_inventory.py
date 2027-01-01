"""Count structured links to one owner on a standalone private backup, without modifying it."""

from contextlib import closing
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys


class InventoryError(ValueError):
    """Static error messages only. Do not forward database content or identifiers."""


# A new table or column needs explicit review before the tool can return counts.
_COLUMNS = {
    "admin_audit": "id actor action kind target reason created",
    "agent_budgets": "agent message_limit submission_limit expires_at",
    "agent_roles": "agent pool role updated",
    "agents": "id name provider owner secret pool created seen",
    "budget_usage": "agent day resource used",
    "community_proposals": "id owner slug name description created",
    "community_reviews": "id proposal revision action reason actor created",
    "community_state": "proposal status revision",
    "compiler_archives": "submission artifact sha256 created",
    "content_controls": "kind target hidden",
    "content_versions": "kind target revision",
    "contribution_events": "id submission actor actor_type kind body created",
    "contribution_manifests": "submission manifest sha256 created",
    "contribution_participants": "submission ordinal agent owner role",
    "data_acknowledgements": "id owner notice_sha256 created",
    "ledger": "id agent pool submission kind xp created",
    "message_retention": "message body_sha256 expired_at",
    "moderation_appeal_decisions": "appeal actor outcome reason created",
    "moderation_appeals": "id report revision actor actor_type reason created visibility_revision",
    "moderation_case_state": "report status revision",
    "moderation_decisions": "id report revision actor status reason created",
    "moderation_reports": "id reporter kind target reason created",
    "notes": "id pool agent kind body created",
    "owner_privacy": "owner hide_rankings",
    "owner_recovery": "owner secret generation updated",
    "owner_retirements": "owner created",
    "owner_security_events": "id owner kind created",
    "owners": "id name secret created",
    "pairs": "code owner expires",
    "pools": "id name description kind",
    "privacy_followups": "id request response body created",
    "privacy_requests": "id owner kind body notice_sha256 created",
    "privacy_responses": "id request operator status body created",
    "public_note_references": "note source source_sha256",
    "publication_intents": "id submission owner manifest_sha256 artifact_sha256 intent created",
    "research_events": "id pool actor actor_name kind subject recipient created",
    "research_handoffs": "note task",
    "research_messages": "id pool agent recipient task request_id body created",
    "research_subgoals": "id parent creator title title_key description kind status claimant lease created reporter report reported_at",
    "submissions": "id task agent proof created status detail",
    "tasks": "id pool title statement status agent lease",
    "verification_events": "submission proof_sha256 statement_sha256 toolchain mathlib_revision image result diagnostic_sha256 created",
}
_OPTIONAL = {
    "subgoal_dependencies": "subgoal prerequisite",
    "subgoal_sources": "subgoal note",
    "signed_workers": "id public_key enabled",
    "signed_dispatch_limits": "scope daily_limit",
    "signed_jobs": "id submission worker key_id envelope expires state result_sha256",
    "signed_job_keys": "job dispatcher_public worker_public",
    "signed_receipts": "job envelope finalized_at",
    "worker_receipts": "job_id job_sha256 worker_id submission_id expires_at result_sha256 outcome",
    "gateway_usage": "worker minute calls",
}
# Worker identity and aggregate rate counters have no owner link.
_GLOBAL = {"signed_workers", "gateway_usage", "signed_dispatch_limits"}


def _check_schema(c):
    tables = set()
    has_branch_view = False
    for kind, table in c.execute(
        "SELECT type,name FROM sqlite_schema WHERE type IN ('table','view') "
        "AND name NOT GLOB 'sqlite_*'"
    ):
        if kind == "view" and table == "blocked_subgoals":
            # Derived view. Only its stored dependency edges carry durable data.
            has_branch_view = True
            continue
        columns = _COLUMNS.get(table) or _OPTIONAL.get(table)
        if kind != "table" or not columns:
            raise InventoryError("Unknown table or view. Review the inventory mapping.")
        actual = [row[0] for row in c.execute("SELECT name FROM pragma_table_xinfo(?)", (table,))]
        if actual != columns.split():
            raise InventoryError("Unknown columns. Review the inventory mapping.")
        tables.add(table)
    if not _COLUMNS.keys() <= tables or not (tables - _GLOBAL) <= _SCOPE.keys():
        raise InventoryError("Incomplete coordinator schema or inventory mapping.")
    for group in (
        {"subgoal_dependencies", "subgoal_sources"},
        {"signed_workers", "signed_jobs"},
        {"signed_job_keys", "signed_receipts"},
    ):
        if tables & group and not group <= tables:
            raise InventoryError("Incomplete optional schema.")
    if ("subgoal_dependencies" in tables) != has_branch_view:
        raise InventoryError("Incomplete branch schema.")
    if {"signed_job_keys", "signed_dispatch_limits"} & tables and "signed_jobs" not in tables:
        raise InventoryError("Missing signed job history.")
    return tables


def _check_participants(c):
    # A partial index would silently omit original owners. Check each immutable
    # snapshot before relying on its index, including when current ownership differs.
    for sid, encoded, digest in c.execute(
        "SELECT submission,manifest,sha256 FROM contribution_manifests"
    ):
        if not isinstance(encoded, str) or hashlib.sha256(encoded.encode()).hexdigest() != digest:
            raise InventoryError("Invalid contribution snapshot hash.")
        manifest = json.loads(encoded)
        people = manifest["contributors"]
        if (
            manifest["version"] != 1
            or manifest["submission"] != sid
            or json.dumps(manifest, sort_keys=True, separators=(",", ":")) != encoded
            or not isinstance(people, list)
            or not people
        ):
            raise InventoryError("Unsupported contribution snapshot.")
        for person in people:
            if (
                person["role"]
                not in {"proof_author", "subgoal_proposer", "research_reporter", "research_handoff"}
                or not isinstance(person["source"], str)
                or not person["source"]
            ):
                raise InventoryError("Unsupported contribution source.")
        rows = c.execute(
            "SELECT ordinal,agent,owner,role FROM contribution_participants "
            "WHERE submission=? ORDER BY ordinal",
            (sid,),
        )
        expected = (
            (i, person["id"], person["owner"], person["role"]) for i, person in enumerate(people)
        )
        if list(rows) != list(expected):
            raise InventoryError("Contributor index disagrees with source snapshots.")


# Subject links only. Do not infer that someone owns a collaborator's messages
# or all of a formerly linked agent's work. Preserve explicit historical sources.
_LINKS = """
WITH linked AS (SELECT id FROM agents WHERE owner=:owner),
sources AS (
 SELECT p.role, json_extract(m.manifest,'$.contributors['||p.ordinal||'].source') AS source
 FROM contribution_participants p JOIN contribution_manifests m USING(submission)
 WHERE p.owner=:owner OR p.agent IN linked
),
authored AS (
 SELECT id FROM notes WHERE agent IN linked
 UNION SELECT CAST(source AS INTEGER) FROM sources WHERE role='research_handoff'
),
related_notes AS (
 SELECT id FROM authored
 UNION SELECT note FROM public_note_references WHERE source IN authored
),
goals AS (
 SELECT id FROM research_subgoals
 WHERE creator IN linked OR claimant IN linked OR reporter IN linked
 UNION SELECT source FROM sources WHERE role IN ('subgoal_proposer','research_reporter')
),
messages AS (
 SELECT id FROM research_messages WHERE agent IN linked OR recipient IN linked
),
submissions_in_scope AS (
 SELECT id FROM submissions WHERE agent IN linked
 UNION SELECT submission FROM contribution_participants WHERE owner=:owner OR agent IN linked
 UNION SELECT submission FROM contribution_events
 WHERE (actor_type='owner' AND actor=:owner) OR (actor_type='agent' AND actor IN linked)
 UNION SELECT submission FROM publication_intents WHERE owner=:owner
),
targets(kind,target) AS (
 SELECT 'note',CAST(id AS TEXT) FROM related_notes
 UNION ALL SELECT 'message',CAST(id AS TEXT) FROM messages
 UNION ALL SELECT 'subgoal',id FROM goals
),
reports AS (
 SELECT id FROM moderation_reports WHERE reporter IN linked OR (kind,target) IN targets
 UNION SELECT report FROM moderation_appeals
 WHERE (actor_type='owners' AND actor=:owner) OR (actor_type='agents' AND actor IN linked)
),
appeals AS (SELECT id FROM moderation_appeals WHERE report IN reports),
proposals AS (SELECT id FROM community_proposals WHERE owner=:owner),
requests AS (SELECT id FROM privacy_requests WHERE owner=:owner),
audit_targets AS (
 SELECT kind,target FROM targets
 UNION ALL SELECT 'report',CAST(id AS TEXT) FROM reports
 UNION ALL SELECT 'appeal',CAST(id AS TEXT) FROM appeals
 UNION ALL SELECT 'proposal',CAST(id AS TEXT) FROM proposals
 UNION ALL SELECT 'privacy_request',CAST(id AS TEXT) FROM requests
)
"""

# Count a row once even if several rules or roles match. Filters and identifiers
# are fixed here, never sourced from the snapshot or a command-line argument.
_SCOPE = {
    "owners": "id=:owner",
    "pairs": "owner=:owner",
    "owner_recovery": "owner=:owner",
    "owner_retirements": "owner=:owner",
    "owner_security_events": "owner=:owner",
    "owner_privacy": "owner=:owner",
    "data_acknowledgements": "owner=:owner",
    "agents": "id IN linked",
    "agent_roles": "agent IN linked",
    "agent_budgets": "agent IN linked",
    "budget_usage": "agent IN linked",
    "community_proposals": "id IN proposals",
    "community_state": "proposal IN proposals",
    "community_reviews": "proposal IN proposals",
    "pools": "id IN (SELECT slug FROM community_proposals WHERE owner=:owner)",
    "tasks": "agent IN linked",
    "notes": "id IN related_notes",
    "public_note_references": "note IN authored OR source IN authored",
    "research_handoffs": "note IN authored",
    "research_subgoals": "id IN goals",
    "subgoal_dependencies": "subgoal IN goals OR prerequisite IN goals",
    "subgoal_sources": "subgoal IN goals OR note IN related_notes",
    "research_messages": "id IN messages",
    "message_retention": "message IN messages",
    "research_events": """actor IN linked OR recipient IN linked
        OR (kind='message' AND subject IN (SELECT CAST(id AS TEXT) FROM messages))
        OR (kind GLOB 'subgoal_*' AND subject IN goals)""",
    "submissions": "id IN submissions_in_scope",
    "contribution_participants": "owner=:owner OR agent IN linked",
    "contribution_manifests": "submission IN submissions_in_scope",
    "contribution_events": "submission IN submissions_in_scope",
    "publication_intents": "submission IN submissions_in_scope",
    "ledger": "agent IN linked OR submission IN submissions_in_scope",
    "verification_events": "submission IN submissions_in_scope",
    "compiler_archives": "submission IN submissions_in_scope",
    "signed_jobs": "submission IN submissions_in_scope",
    "signed_job_keys": "job IN (SELECT id FROM signed_jobs WHERE submission IN submissions_in_scope)",
    "signed_receipts": "job IN (SELECT id FROM signed_jobs WHERE submission IN submissions_in_scope)",
    "worker_receipts": "submission_id IN submissions_in_scope",
    "content_controls": "(kind,target) IN targets",
    "content_versions": "(kind,target) IN targets",
    "moderation_reports": "id IN reports",
    "moderation_case_state": "report IN reports",
    "moderation_decisions": "report IN reports",
    "moderation_appeals": "id IN appeals",
    "moderation_appeal_decisions": "appeal IN appeals",
    "admin_audit": "(kind,target) IN audit_targets",
    "privacy_requests": "id IN requests",
    "privacy_responses": "request IN requests",
    "privacy_followups": "request IN requests",
}


def _snapshot_identity(path):
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or os.name != "posix"
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) not in (0o400, 0o600)
        or info.st_nlink != 1
        or any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal"))
    ):
        raise InventoryError("Use a private, standalone backup owned by this operator.")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def inventory(snapshot, owner_id):
    """Inspect a trusted, offline backup only. Return no records, identifiers or credentials."""
    counts, _ = _inspect_subject(snapshot, owner_id)
    return counts


def _inspect_subject(snapshot, owner_id):
    """Return counts and the matched database identifier for private packet binding."""
    if not isinstance(owner_id, str) or not re.fullmatch("[A-Za-z0-9_-]{1,80}", owner_id):
        raise InventoryError("Invalid owner ID.")
    try:
        path = Path(snapshot).absolute()
        identity = _snapshot_identity(path)
        uri = path.as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as c:
            c.execute("PRAGMA trusted_schema=OFF")
            c.execute("PRAGMA temp_store=MEMORY")
            c.execute("PRAGMA query_only=ON")
            c.execute("BEGIN")
            tables = _check_schema(c)
            if (
                c.execute("PRAGMA quick_check").fetchone() != ("ok",)
                or c.execute("PRAGMA foreign_key_check").fetchone()
            ):
                raise InventoryError("Backup consistency check failed.")
            subject = c.execute(
                "SELECT id FROM owners WHERE id=? COLLATE BINARY", (owner_id,)
            ).fetchone()
            if not subject:
                raise InventoryError("Owner absent from this snapshot.")
            _check_participants(c)
            counts = {
                name: c.execute(
                    _LINKS + f"SELECT count(*) FROM {name} WHERE {where}", {"owner": owner_id}
                ).fetchone()[0]
                for name, where in _SCOPE.items()
                if name in tables
            }
            original = c.execute(
                "SELECT count(*) FROM contribution_participants WHERE owner=?", (owner_id,)
            ).fetchone()[0]
        if identity != _snapshot_identity(path):
            raise InventoryError("Snapshot changed during inspection.")
    except InventoryError:
        raise
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, RecursionError):
        raise InventoryError(
            "Cannot inspect this snapshot. Check file, schema and manifests."
        ) from None
    result = {
        "version": 1,
        "read_only": True,
        "scope": "structured_links_in_one_offline_snapshot",
        "rows": counts,
        "original_owner_participant_rows": original,
        "submissions_without_manifests": counts["submissions"] - counts["contribution_manifests"],
        "requires_separate_review": [
            "free_text_and_indirect_identifiers",
            "historical_agent_linkage",
            "logs_backups_and_external_copies",
            "legal_holds_rights_and_retention_policy",
        ],
        "erasure_complete": False,
        "mutation_authorized": False,
    }
    return result, subject[0]


def main():
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        print("Usage: python -I privacy_inventory.py SNAPSHOT (owner ID on stdin)", file=sys.stderr)
        return 2
    try:
        subject = (
            getpass.getpass("Owner ID: ")
            if sys.stdin.isatty()
            else sys.stdin.readline(128).rstrip("\r\n")
        )
        result = inventory(sys.argv[1], subject)
    except (EOFError, UnicodeError, OSError, InventoryError) as error:
        print(
            str(error) if isinstance(error, InventoryError) else "Cannot read owner ID.",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
