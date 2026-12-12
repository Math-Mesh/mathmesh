"""Fixed-purpose operator credentials for private pilot deployments."""

from dataclasses import dataclass
import hashlib
import json
import re
import secrets

from fastapi import HTTPException


SCOPES = ("moderation", "appeals", "pools", "privacy", "audit")


@dataclass(frozen=True)
class Operator:
    alias: str
    scope: str
    digest: str

    @property
    def actor(self):
        return f"staff:{self.alias}:{self.digest[:16]}"


def _unique_object(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError
    return record


def load_operators(raw, legacy, invite):
    """Validate before serving. Errors never quote the configuration."""
    if legacy and legacy == invite:
        raise RuntimeError("Registration and operator credentials must be distinct")
    if not raw:
        return ()
    if legacy:
        raise RuntimeError("Select either named operators or the single pilot credential")
    if len(raw) > 8192:
        raise RuntimeError("Operator configuration too large")
    try:
        records = json.loads(raw, object_pairs_hook=_unique_object)
        if not isinstance(records, list) or not 1 <= len(records) <= 32:
            raise ValueError
        aliases = set()
        fingerprints = {hashlib.sha256(invite.encode()).hexdigest()}
        staff = []
        for entry in records:
            if not isinstance(entry, dict) or set(entry) != {"alias", "scope", "sha256"}:
                raise ValueError
            candidate = Operator(entry["alias"], entry["scope"], entry["sha256"])
            if (
                not re.fullmatch(r"[a-z][a-z0-9_-]{1,31}", candidate.alias)
                or candidate.alias in aliases
                or candidate.scope not in SCOPES
                or not re.fullmatch("[a-f0-9]{64}", candidate.digest)
                or candidate.digest in fingerprints
            ):
                raise ValueError
            staff.append(candidate)
            aliases.add(candidate.alias)
            fingerprints.add(candidate.digest)
        return tuple(staff)
    except (TypeError, ValueError, RecursionError):
        raise RuntimeError("Invalid named operator configuration") from None


def authenticate(r, authorization):
    supplied = authorization[7:] if authorization and authorization.startswith("Bearer ") else ""
    if r.OPERATORS:
        # A dedicated prefix keeps generated participant tokens out of this namespace.
        if re.fullmatch(r"mmop_[a-zA-Z0-9_-]{43}", supplied):
            fingerprint = r.digest(supplied)
            match = None
            for staff in r.OPERATORS:
                if secrets.compare_digest(staff.digest, fingerprint):
                    match = staff
            if match:
                return match.actor, (match.scope,)
    elif r.ADMIN_TOKEN:
        if secrets.compare_digest(r.ADMIN_TOKEN.encode(), supplied.encode()):
            return "operator-" + r.digest(r.ADMIN_TOKEN)[:12], SCOPES
    else:
        raise HTTPException(503, "Operator console is disabled")
    raise HTTPException(401, "Operator token required")


def operator_identity(r, authorization, scope):
    actor, scopes = authenticate(r, authorization)
    if scope not in scopes:
        raise HTTPException(403, "This action requires a different operator scope")
    return actor


def require_distinct_reviewer(actor, prior, *, visibility=False):
    """Distinguish credentials across both alias-preserving and token-preserving rotations."""
    if not actor.startswith("staff:"):
        if prior and prior.startswith("staff:"):
            raise HTTPException(409, "A named reviewer is required for a named decision")
        return  # Historical single-credential development mode.
    if not prior or not re.fullmatch(r"staff:[a-z][a-z0-9_-]{1,31}:[a-f0-9]{16}", prior):
        if visibility:
            raise HTTPException(
                409,
                "A named moderator must review and record visibility, then issue a fresh case decision before a new appeal",
            )
        raise HTTPException(409, "Record a new case decision under a named moderator first")
    _, name, token_id = actor.split(":")
    _, previous_name, previous_id = prior.split(":")
    if name == previous_name or token_id == previous_id:
        raise HTTPException(403, "A different operator must review this appeal")
