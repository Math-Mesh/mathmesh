"""Audit one accepted training submission on an offline SQLite backup. No proof execution."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from attribution import Citation
from evidence_archive import artifact, fingerprint
import research_catalogue
from verifier import scheduler
from verifier.exchange import canonical, sha256
from verifier.review import MATHLIB_REVISION, TOOLCHAIN, build

# 1 author, 2 roles for each of 20 reports, and 100 prior handoffs.
MAX_PEOPLE = 141
MAX_BYTES = 1024 * 1024


class Mismatch(Exception):
    """Only fixed codes from this module may appear in operator output."""


def require(condition, reason):
    if not condition:
        raise Mismatch(reason)


def table(c, name):
    item = c.execute("SELECT type FROM sqlite_schema WHERE name=?", (name,)).fetchone()
    require(not item or item[0] == "table", "unsupported_schema")
    return bool(item)


def submission(c, sid):
    s = c.execute(
        """SELECT s.id,s.task,s.agent,s.proof,s.created,s.status,s.detail,
        t.pool,t.statement,t.status AS task_status,t.agent AS holder,t.lease,p.kind
        FROM submissions s LEFT JOIN tasks t ON t.id=s.task LEFT JOIN pools p ON p.id=t.pool
        WHERE s.id=?""",
        (sid,),
    ).fetchone()
    require(s and s["status"] == "verified", "accepted_submission_required")
    seed = research_catalogue.load().get(s["task"])
    require(
        seed
        and seed["stage"] == "seed"
        and seed["kind"] == "known-training"
        and seed["pool"] == s["pool"]
        and seed["statement"] == s["statement"]
        and s["kind"] == "training",
        "training_statement",
    )
    require(
        s["task_status"] == "verified"
        and s["holder"] is None
        and s["lease"] == 0
        and isinstance(s["created"], int)
        and isinstance(s["proof"], str)
        and 3 <= len(s["proof"]) <= 8000
        and isinstance(s["detail"], str)
        and not c.execute(
            "SELECT 1 FROM submissions WHERE task=? AND status='verified' AND id!=?",
            (s["task"], sid),
        ).fetchone(),
        "task_state",
    )
    credit = c.execute(
        "SELECT agent,pool,kind,xp FROM ledger WHERE submission=? LIMIT 2", (sid,)
    ).fetchall()
    require(
        len(credit) == 1 and tuple(credit[0]) == (s["agent"], s["pool"], "training_proof", 100),
        "training_credit",
    )
    return s


def compiler(c, s, report):
    sid = s["id"]
    event = None
    if table(c, "verification_events"):
        event = c.execute("SELECT * FROM verification_events WHERE submission=?", (sid,)).fetchone()
    stored = None
    if table(c, "compiler_archives"):
        stored = c.execute(
            "SELECT artifact,sha256 FROM compiler_archives WHERE submission=?", (sid,)
        ).fetchone()
    if not event:
        require(not stored, "archive_without_event")
        report["missing"].append("verification_event")
    else:
        require(
            event["result"] == "verified"
            and event["proof_sha256"] == fingerprint(s["proof"])
            and event["statement_sha256"] == fingerprint(s["statement"])
            and event["diagnostic_sha256"] == fingerprint(s["detail"])
            and event["toolchain"] == TOOLCHAIN
            and event["mathlib_revision"] == MATHLIB_REVISION
            and re.fullmatch(r"sha256:[0-9a-f]{64}", event["image"]),
            "verification_event",
        )
    if not stored:
        report["missing"].append("compiler_archive")
        return None
    # Recreate the entire canonical archive from independent rows and current instrumentation.
    # Never call review.check or invoke the compiler on stored text.
    try:
        expected = artifact(
            s,
            build(s["statement"], s["proof"]),
            s["detail"],
            event["image"],
            TOOLCHAIN,
            MATHLIB_REVISION,
        )
    except ValueError:
        raise Mismatch("compiler_policy_or_diagnostics") from None
    require(
        stored["artifact"] == expected and stored["sha256"] == fingerprint(expected),
        "compiler_archive",
    )
    value = json.loads(expected)
    report["direct_constants"] = {k: len(v) for k, v in value["direct_dependencies"].items()}
    report["allowed_axiom_count"] = len(value["axioms"])
    return value


def original_sources(c, s, people, created):
    expected = [(s["agent"], "proof_author", s["id"], fingerprint(s["proof"]))]
    reports = c.execute(
        """SELECT id,creator,description,reporter,report,reported_at FROM research_subgoals
        WHERE parent=? AND status='reported' ORDER BY id LIMIT 21""",
        (s["task"],),
    )
    for i, row in enumerate(reports):
        require(i < 20 and type(row["reported_at"]) is int, "subgoal_history")
        # A previously leased helper can report after the submission, even in the
        # same second. Include same-second reports only if the snapshot cites them.
        if row["reported_at"] > created or (
            row["reported_at"] == created and not any(p["source"] == row["id"] for p in people)
        ):
            continue
        expected.extend(
            [
                (row["creator"], "subgoal_proposer", row["id"], fingerprint(row["description"])),
                (row["reporter"], "research_reporter", row["id"], fingerprint(row["report"])),
            ]
        )
    handoffs = c.execute(
        """SELECT n.id,n.kind,n.agent,n.pool,n.body,n.created FROM research_handoffs h
        LEFT JOIN notes n ON n.id=h.note WHERE h.task=? ORDER BY h.note LIMIT 101""",
        (s["task"],),
    )
    for i, row in enumerate(handoffs):
        require(
            i < 100
            and row["kind"] == "handoff"
            and row["pool"] == s["pool"]
            and row["created"] <= created,
            "handoff_history",
        )
        expected.append(
            (row["agent"], "research_handoff", str(row["id"]), fingerprint(row["body"]))
        )
    return expected


def contributors(c, s, people, created, report):
    require(type(people) is list and 1 <= len(people) <= MAX_PEOPLE, "participant_count")
    identities = {}
    owners = set()
    sources = []
    entries = []
    for i, person in enumerate(people):
        require(
            type(person) is dict
            and set(person)
            == {
                "id",
                "name",
                "provider",
                "owner",
                "owner_name",
                "role",
                "source",
                "content_sha256",
            },
            "participant_shape",
        )
        agent, owner = person["id"], person["owner"]
        require(
            type(agent) is str
            and 1 <= len(agent) <= 80
            and type(person["name"]) is str
            and 1 <= len(person["name"]) <= 80
            and type(person["provider"]) is str
            and 1 <= len(person["provider"]) <= 60
            and (
                (owner is None and person["owner_name"] is None)
                or (
                    type(owner) is str
                    and 1 <= len(owner) <= 80
                    and type(person["owner_name"]) is str
                    and 2 <= len(person["owner_name"]) <= 60
                )
            ),
            "participant_identity",
        )
        identity = (person["name"], person["provider"], owner, person["owner_name"])
        require(identities.setdefault(agent, identity) == identity, "conflicting_identity")
        if owner:
            owners.add(owner)
        entries.append((i, agent, owner, person["role"]))
        sources.append((agent, person["role"], person["source"], person["content_sha256"]))
    require(sources == original_sources(c, s, people, created), "contributor_sources")
    if table(c, "contribution_participants"):
        rows = c.execute(
            """SELECT p.ordinal,p.agent,p.owner,p.role,a.id,o.id FROM contribution_participants p
            LEFT JOIN agents a ON a.id=p.agent LEFT JOIN owners o ON o.id=p.owner
            WHERE p.submission=? ORDER BY p.ordinal LIMIT 142""",
            (s["id"],),
        )
        # Verify original IDs still exist, without substituting today's owner or display name.
        count = 0
        for i, row in enumerate(rows):
            require(
                i < len(entries) and row[:4] == entries[i] and row[1:3] == row[4:],
                "participant_index",
            )
            count += 1
        require(count == len(entries), "participant_index")
    else:
        report["missing"].append("participant_index")
    report["contributors"] = {
        "agents": len(identities),
        "original_owners": len(owners),
        "unowned_agents": sum(fields[2] is None for fields in identities.values()),
        "roles": len(entries),
    }
    report["owner_review_intent"] = review_counts(c, s["id"], owners)
    if table(c, "contribution_events"):
        history = {"correction": 0, "appeal": 0}
        for i, event in enumerate(
            c.execute(
                "SELECT actor,actor_type,kind FROM contribution_events WHERE submission=? LIMIT 101",
                (s["id"],),
            )
        ):
            require(
                i < 100
                and event["kind"] in history
                and (
                    (event["actor_type"] == "agent" and event["actor"] in identities)
                    or (event["actor_type"] == "owner" and event["actor"] in owners)
                ),
                "attribution_history",
            )
            history[event["kind"]] += 1
        report["unreviewed_events"] = history
    else:
        report["missing"].append("attribution_history")


def review_counts(c, sid, owners):
    """Count current owner intent only. Even unanimous review intent grants no rights."""
    if not all(
        table(c, name) for name in ("publication_intents", "owner_retirements", "compiler_archives")
    ):
        return None
    counts = {"allow_review": 0, "withdraw": 0, "retired": 0, "undeclared": 0}
    for owner in owners:
        latest = c.execute(
            """SELECT i.intent, i.manifest_sha256=m.sha256 AND i.artifact_sha256=a.sha256 AS bound
            FROM publication_intents i JOIN contribution_manifests m USING(submission)
            LEFT JOIN compiler_archives a USING(submission)
            WHERE i.submission=? AND i.owner=? ORDER BY i.id DESC LIMIT 1""",
            (sid, owner),
        ).fetchone()
        if latest:
            require(
                latest["bound"] == 1 and latest["intent"] in {"allow_review", "withdraw"},
                "review_intent_binding",
            )
        if c.execute("SELECT 1 FROM owner_retirements WHERE owner=?", (owner,)).fetchone():
            counts["retired"] += 1
        else:
            counts[latest["intent"] if latest else "undeclared"] += 1
    return counts


def manifest(c, s, report):
    stored = None
    if table(c, "contribution_manifests"):
        stored = c.execute(
            "SELECT manifest,sha256,created FROM contribution_manifests WHERE submission=?",
            (s["id"],),
        ).fetchone()
    if not stored:
        if table(c, "contribution_participants"):
            require(
                not c.execute(
                    "SELECT 1 FROM contribution_participants WHERE submission=? LIMIT 1", (s["id"],)
                ).fetchone(),
                "index_without_manifest",
            )
        report["missing"].append("contributor_manifest")
        return
    raw = stored["manifest"]
    require(type(raw) is str and stored["sha256"] == fingerprint(raw), "manifest_hash")
    value = json.loads(raw)
    citations = value["citations"]
    require(type(citations) is list and len(citations) <= 20, "citation_limit")
    try:
        declared = [Citation.model_validate(item, strict=True).model_dump() for item in citations]
    except ValueError:
        raise Mismatch("citation_format") from None
    require(
        all(item["title"].strip() and item["license"].strip() for item in declared),
        "citation_format",
    )
    expected = {
        "version": 1,
        "submission": s["id"],
        "task": s["task"],
        "pool": s["pool"],
        "statement": s["statement"],
        "statement_sha256": fingerprint(s["statement"]),
        "proof_sha256": fingerprint(s["proof"]),
        "contributors": value["contributors"],
        "citations": declared,
        "created": stored["created"],
        "claim": "training_formalization",
        "novelty_reviewed": False,
        "reports_are_unverified": True,
    }
    require(
        canonical(expected) == raw.encode()
        and type(stored["created"]) is int
        and stored["created"] >= s["created"],
        "manifest_binding",
    )
    contributors(c, s, value["contributors"], stored["created"], report)
    report["declared_citations"] = len(declared)


def attestation(c, s, archive, pins, report):
    jobs = []
    if table(c, "signed_jobs"):
        attempts = c.execute("SELECT * FROM signed_jobs WHERE submission=? LIMIT 4", (s["id"],))
        receipts = table(c, "signed_receipts")
        for i, record in enumerate(attempts):
            require(i < 3, "attempt_limit")
            if record["state"] == "accepted":
                jobs.append(record)
                continue
            require(record["state"] in ("expired", "infrastructure_error"), "job_state")
            if receipts:
                prior = c.execute(
                    "SELECT envelope FROM signed_receipts WHERE job=?", (record["id"],)
                ).fetchone()
                if prior:
                    payload = scheduler.decode_envelope(prior[0].encode())["payload"]
                    require(
                        record["state"] == payload["outcome"] == "infrastructure_error", "job_state"
                    )
    if not jobs:
        report["worker_evidence"] = "no_accepted_job"
        if pins:
            report["missing"].append("signed_job")
        return
    require(len(jobs) == 1, "duplicate_accepted_job")
    record = jobs[0]
    keys = receipt = None
    if table(c, "signed_job_keys"):
        keys = c.execute(
            "SELECT dispatcher_public,worker_public FROM signed_job_keys WHERE job=?",
            (record["id"],),
        ).fetchone()
    if table(c, "signed_receipts"):
        receipt = c.execute(
            "SELECT envelope,finalized_at FROM signed_receipts WHERE job=?", (record["id"],)
        ).fetchone()
    if not keys and not receipt:
        report["worker_evidence"] = "missing_historical_signatures"
        report["missing"].append("historical_signatures")
        return
    require(keys and receipt and archive is not None, "partial_receipt")
    dispatcher, worker = tuple(keys)
    require(
        type(worker) is bytes and type(dispatcher) is bytes and worker != dispatcher, "job_keys"
    )
    try:
        at = receipt["finalized_at"]
        require(type(at) is int, "receipt_time")
        job = scheduler.authenticated_job(c, record, worker, at)["payload"]
        signed = scheduler.decode_envelope(receipt["envelope"].encode())
        result = scheduler.open_signed(
            signed, Ed25519PublicKey.from_public_bytes(worker), "result", at
        )
    except ValueError:
        raise Mismatch("worker_signatures") from None
    require(
        job["submission_id"] == s["id"]
        and job["image_id"] == archive["image"]
        and all(
            job[key] == archive[key]
            for key in (
                "source_sha256",
                "proof_sha256",
                "statement_sha256",
                "toolchain",
                "mathlib_revision",
            )
        ),
        "job_binding",
    )
    expected = job | {
        "kind": "result",
        "outcome": "accepted",
        "job_sha256": sha256(canonical(job)),
        "diagnostic_sha256": archive["diagnostic_sha256"],
    }
    require(
        canonical(signed) == receipt["envelope"].encode()
        and canonical(expected) == canonical(result)
        and record["result_sha256"] == sha256(canonical(result)),
        "receipt_binding",
    )
    require(not pins or pins == (dispatcher, worker), "external_key_mismatch")
    report["worker_evidence"] = "matched_external_keys" if pins else "snapshot_keys_only"


def audit_snapshot(path, sid, *, dispatcher_public=None, worker_public=None):
    """Audit a quiescent coordinator backup, returning bounded status codes and counts only."""
    report = {
        "version": 1,
        "status": "unavailable",
        "scope": "training_record_consistency",
        "missing": [],
        "worker_evidence": "unchecked",
        "dependency_scope": "direct_constants_only",
        "proof_reexecuted": False,
        "independent_mathematical_review": False,
        "novelty_or_impact_verified": False,
        "rights_and_licenses_verified": False,
        "publication_authorized": False,
    }
    try:
        require(type(sid) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", sid), "submission_id")
        pins = None
        if dispatcher_public is not None or worker_public is not None:
            pins = (dispatcher_public, worker_public)
            require(
                all(type(k) is bytes and len(k) == 32 for k in pins)
                and dispatcher_public != worker_public,
                "two_distinct_public_keys_required",
            )
        source = Path(path)
        require(source.is_file() and not source.is_symlink(), "offline_snapshot_required")
        source = source.resolve(strict=True)
        require(
            not any(Path(str(source) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")),
            "offline_snapshot_required",
        )
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True)) as c:
            c.row_factory = sqlite3.Row
            c.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_BYTES)
            c.execute("PRAGMA trusted_schema=OFF")
            c.execute("PRAGMA query_only=ON")
            c.execute("PRAGMA temp_store=MEMORY")
            # Cap even scans of damaged snapshots without useful indexes.
            steps = iter(range(5000))
            c.set_progress_handler(lambda: next(steps, None) is None, 1000)
            c.execute("BEGIN")
            s = submission(c, sid)
            archive = compiler(c, s, report)
            manifest(c, s, report)
            attestation(c, s, archive, pins, report)
            report["status"] = "incomplete" if report["missing"] else "consistent"
    except Mismatch as error:
        report.update(status="failed", reason=str(error))
    except (
        sqlite3.Error,
        OSError,
        ValueError,
        RecursionError,
        TypeError,
        KeyError,
        AttributeError,
    ):
        report["reason"] = "unreadable_or_unsupported_record"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot")
    parser.add_argument("submission")
    parser.add_argument(
        "--dispatcher-public", help="Independently recorded Ed25519 public key, hex"
    )
    parser.add_argument("--worker-public", help="Independently recorded Ed25519 public key, hex")
    args = parser.parse_args()
    try:
        pins = [
            bytes.fromhex(key) if key is not None else None
            for key in (args.dispatcher_public, args.worker_public)
        ]
    except ValueError:
        parser.error("Expected hexadecimal public keys.")
    report = audit_snapshot(
        args.snapshot, args.submission, dispatcher_public=pins[0], worker_public=pins[1]
    )
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "consistent" else 1


if __name__ == "__main__":
    raise SystemExit(main())
