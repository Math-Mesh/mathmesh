"""Read-only subject review packet. No deletion, redaction or approval authority."""

import argparse
import getpass
import hashlib
import json
from pathlib import Path
import sys

if __name__ == "__main__" and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from privacy_inventory import InventoryError, _SCOPE, _snapshot_identity, _inspect_subject

# Classifications are review queues, NOT authorized per-record dispositions.
# Keep this explicit: when the inventory mapping changes, a reviewer must classify
# every new table before a packet is produced. Shared records may have other subjects.
CATEGORIES = {
    "credential_and_account": (
        "owners agents pairs owner_recovery owner_retirements owner_privacy "
        "agent_roles agent_budgets budget_usage data_acknowledgements"
    ),
    "shared_research": (
        "community_proposals community_state community_reviews pools tasks notes "
        "public_note_references research_handoffs research_subgoals subgoal_dependencies "
        "subgoal_sources research_events"
    ),
    "message_and_receipt": "research_messages message_retention",
    "proof_and_provenance": (
        "submissions contribution_participants contribution_manifests contribution_events "
        "publication_intents ledger verification_events compiler_archives signed_jobs "
        "signed_job_keys signed_receipts worker_receipts"
    ),
    "security_moderation_and_casework": (
        "owner_security_events content_controls content_versions moderation_reports "
        "moderation_case_state moderation_decisions moderation_appeals "
        "moderation_appeal_decisions admin_audit privacy_requests privacy_responses "
        "privacy_followups"
    ),
}
POLICY_PATH = (
    Path(__file__).resolve().parent
    / "docs/decisions/2026-12-08-retention-and-publication-proposal.md"
)
REVIEW_REQUIRED = [
    "confirm_requester_and_authority_independently",
    "approve_retention_purposes_intervals_and_exceptions",
    "review_other_contributors_and_shared_record_rights",
    "check_open_cases_appeals_disputes_and_external_holds",
    "review_immutable_evidence_and_indirect_identifiers",
    "inventory_logs_backups_participant_copies_and_provider_copies",
    "design_record_level_dispositions_and_post_restore_reconciliation",
    "obtain_separate_legal_privacy_security_review_and_exact_operation_approval",
]


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _hash_file(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _classification():
    pairs = [
        (table, category) for category, tables in CATEGORIES.items() for table in tables.split()
    ]
    mapping = dict(pairs)
    if len(pairs) != len(mapping) or mapping.keys() != _SCOPE.keys():
        raise InventoryError("Review-category mapping is incomplete or ambiguous.")
    return mapping


def preflight(snapshot, owner_id):
    """Bind review counts to exact offline snapshot bytes, subject and draft policy.

    The receipt is a deterministic fingerprint, not a signature, authorization,
    row-level action plan or proof of erasure. Privileged operators must keep it private.
    """
    mapping = _classification()
    path = Path(snapshot).absolute()
    try:
        identity = _snapshot_identity(path)
        before = _hash_file(path)
        policy = _hash_file(POLICY_PATH)
        scoped, matched_id = _inspect_subject(path, owner_id)
        if (
            identity != _snapshot_identity(path)
            or before != _hash_file(path)
            or identity != _snapshot_identity(path)
            or policy != _hash_file(POLICY_PATH)
        ):
            raise InventoryError("Snapshot or draft policy changed during preflight.")
    except InventoryError:
        raise
    except (OSError, ValueError, TypeError):
        raise InventoryError("Cannot prepare review packet from this private snapshot.") from None

    groups = {category: {} for category in CATEGORIES}
    for table, count in scoped["rows"].items():
        groups[mapping[table]][table] = count
    packet = {
        "version": 1,
        "scope": "training_only_private_pilot_subject_review",
        "read_only": True,
        "draft_policy_sha256": policy,
        "snapshot_sha256": before,
        "inventory": scoped,
        "review_queues": {
            key: {"rows_by_table": rows, "disposition": "undecided_pending_review"}
            for key, rows in groups.items()
        },
        "requires_review": REVIEW_REQUIRED,
        "policy_approved": False,
        "record_level_plan_complete": False,
        "mutation_authorized": False,
        "erasure_complete": False,
    }
    # Only the database identity matched in the count transaction enters the packet
    # fingerprint. Operator input is solely a lookup key. Never emit a bare ID.
    packet["review_packet_sha256"] = hashlib.sha256(
        _canonical({"subject": matched_id, "packet": packet})
    ).hexdigest()
    return packet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", help="Trusted private standalone SQLite backup")
    args = parser.parse_args()
    try:
        subject = (
            getpass.getpass("Owner ID: ")
            if sys.stdin.isatty()
            else sys.stdin.readline(128).rstrip("\r\n")
        )
        packet = preflight(args.snapshot, subject)
    except (EOFError, OSError, UnicodeError, InventoryError) as error:
        print(
            str(error) if isinstance(error, InventoryError) else "Cannot prepare review packet.",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(packet, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
