"""Append-only compiler artifacts; no public publication or scientific novelty claim."""

import hashlib
import json
import re

SCHEMA = """
CREATE TABLE IF NOT EXISTS compiler_archives(
 submission TEXT PRIMARY KEY REFERENCES verification_events(submission),
 artifact TEXT NOT NULL, sha256 TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS compiler_archive_no_update BEFORE UPDATE ON compiler_archives
 BEGIN SELECT RAISE(ABORT,'Compiler artifacts are append-only'); END;
CREATE TRIGGER IF NOT EXISTS compiler_archive_no_delete BEFORE DELETE ON compiler_archives
 BEGIN SELECT RAISE(ABORT,'Compiler artifacts are append-only'); END;
"""


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()


def artifact(submission, source, diagnostics, image, toolchain, revision):
    from verifier.dependencies import parse_dependencies, parse_axioms

    if len(diagnostics.encode()) > 32768:
        raise ValueError("Compiler artifact diagnostic limit; leave pending for review")
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
        raise ValueError("Compiler archive needs an immutable image identity")
    value = {
        "version": 1,
        "submission": submission["id"],
        "statement": submission["statement"],
        "proof": submission["proof"],
        "source": source,
        "statement_sha256": fingerprint(submission["statement"]),
        "proof_sha256": fingerprint(submission["proof"]),
        "source_sha256": fingerprint(source),
        "diagnostics": diagnostics,
        "diagnostic_sha256": fingerprint(diagnostics),
        "direct_dependencies": parse_dependencies(diagnostics),
        "axioms": parse_axioms(diagnostics),
        "toolchain": toolchain,
        "mathlib_revision": revision,
        "image": image,
        "dependency_scope": "Direct constants only; not a transitive library graph or semantic equivalence review",
        "claim": "training_formalization",
        "independent_review": False,
        "public_release_authorized": False,
    }
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def router(r):
    from fastapi import APIRouter, Header

    api = APIRouter()

    @api.get("/api/owners/evidence/{submission}")
    def read(submission: str, authorization: str | None = Header(None)):
        r.require(len(submission) <= 80, "Not found", 404)
        with r.db(read_only=True) as c:
            owner = r.auth(c, authorization, "owners")
            r.require(
                r.one(
                    c,
                    "SELECT 1 FROM contribution_participants WHERE submission=? AND owner=?",
                    (submission, owner["id"]),
                ),
                "Not found",
                404,
            )
            stored = r.require(
                r.one(c, "SELECT * FROM compiler_archives WHERE submission=?", (submission,))
            )
            return {
                "artifact": json.loads(stored["artifact"]),
                "sha256": stored["sha256"],
                "created": stored["created"],
                "content_is_untrusted": True,
            }

    return api
