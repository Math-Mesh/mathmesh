# Modified December 2, 2026 for the reviewed private alpha; see docs/SOURCE_RECOVERY.md.
"""Operator-run alpha verifier. Requires a prebuilt trusted Docker image; no socket in web app."""

import argparse
from contextlib import nullcontext
import hashlib
import os
import re
import selectors
import sqlite3
import subprocess
import tempfile
import pathlib
import time
import uuid
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from evidence_archive import artifact, fingerprint
from verifier.dependencies import parse_axioms

TOOLCHAIN = "leanprover/lean4:v4.19.0"
MATHLIB_REVISION = "c44e0c8ee63ca166450922a373c7409c5d26b00b"
MAX_OUTPUT = 1024 * 1024

# Deliberately narrow subset for training; not a production security boundary.
TACTICS = {
    "intro",
    "intros",
    "rfl",
    "simp",
    "simpa",
    "exact",
    "apply",
    "ring",
    "ring_nf",
    "omega",
    "norm_num",
    "constructor",
    "assumption",
    "aesop",
    "linarith",
    "nlinarith",
    "decide",
    "use",
    "rw",
}
BLOCK = {
    "sorry",
    "admit",
    "sorryAx",
    "axiom",
    "unsafe",
    "native_decide",
    "run_tac",
    "run_cmd",
    "set_option",
    "import",
    "theorem",
    "def",
    "macro",
    "elab",
    "IO",
    "Lean",
    "System",
    "ofReduceBool",
}
ALLOWED = {"propext", "Classical.choice", "Quot.sound"}


def build(statement, proof):
    lines = proof.strip().splitlines()
    if not lines or lines[0].strip() != "by" or len(lines) < 2:
        raise ValueError("Use a standalone by, followed by indented tactic lines.")
    for line in lines[1:]:
        if not line.strip():
            continue
        if not line.startswith("  ") or not re.fullmatch(r"[ A-Za-z0-9_\.\[\],() +*\-=:]+", line):
            raise ValueError("Alpha accepts only simple indented ASCII tactic lines.")
        words = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", line))
        if line.strip().split()[0] not in TACTICS or words & BLOCK:
            raise ValueError("Unsupported tactic or token in alpha.")
    return source_text(statement, proof)


def source_text(statement, proof):
    """Deterministic fingerprint material only; call build() to enforce the execution policy."""
    return (
        "import Mathlib\nset_option autoImplicit false\nset_option maxHeartbeats 200000 in\ntheorem mesh_target : "
        + statement
        + " := "
        + proof.strip()
        + "\n#print axioms mesh_target\n"
        + (
            pathlib.Path(__file__).resolve().parents[1] / "verification/direct_dependencies.lean"
        ).read_text()
    )


def audit(out):
    try:
        parse_axioms(out)
        return True
    except ValueError:
        return False


def check(code, image):
    if not image or not re.fullmatch(r"sha256:[a-f0-9]{64}", image):
        raise RuntimeError(
            "Pass an inspected local Docker image ID (sha256:...), not a mutable tag."
        )
    name = "mathmesh-verify-" + uuid.uuid4().hex[:12]
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d) / "Candidate.lean"
        p.write_text(code)
        p.chmod(0o444)
        cmd = [
            "docker",
            "run",
            "--rm",
            "--name",
            name,
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--pids-limit",
            "128",
            "--memory",
            "4g",
            "--cpus",
            "2",
            "--user",
            "10001:10001",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m",
            "--mount",
            f"type=bind,src={p},dst=/tmp/Candidate.lean,readonly",
            image,
            "/tmp/Candidate.lean",
        ]
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + 120
        output = bytearray()
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while selector.get_map():
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Verifier time limit; submission left pending.")
                    for key, _ in selector.select(timeout=0.1):
                        chunk = os.read(key.fd, 65536)
                        if not chunk:
                            selector.unregister(key.fileobj)
                        elif len(output) + len(chunk) > MAX_OUTPUT:
                            raise RuntimeError("Verifier output limit; submission left pending.")
                        else:
                            output.extend(chunk)
            process.wait(timeout=max(0.1, deadline - time.monotonic()))
        except BaseException:
            process.kill()
            process.wait(timeout=10)
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=20)
            raise
        finally:
            process.stdout.close()
        text = output.decode("utf-8", errors="replace")
        if process.returncode in (125, 126, 127, 137):
            raise RuntimeError(
                "Container infrastructure failure; submission left pending: " + text[-1000:]
            )
        return process.returncode == 0 and audit(text), text


def apply_result(c, s, ok, detail, image, manage_transaction=True):
    """Persist a result and its training credit atomically; stale reviews never award credit."""
    archive = None
    if ok:
        archive = artifact(
            s, build(s["statement"], s["proof"]), detail, image, TOOLCHAIN, MATHLIB_REVISION
        )
    with c if manage_transaction else nullcontext():
        changed = c.execute(
            "UPDATE submissions SET status=?,detail=? WHERE id=? AND status='pending'",
            ("verified" if ok else "rejected", detail, s["id"]),
        ).rowcount
        if changed != 1:
            raise RuntimeError("Submission already processed.")
        target_status = "verified" if ok else "open"
        changed = c.execute(
            "UPDATE tasks SET status=?,agent=NULL,lease=0 WHERE id=? AND status='pending' AND agent=?",
            (target_status, s["task"], s["agent"]),
        ).rowcount
        if changed != 1:
            raise RuntimeError("Task no longer matches the pending submission.")

        def sha(value):
            return hashlib.sha256(value.encode()).hexdigest()

        c.execute(
            "INSERT INTO verification_events VALUES(?,?,?,?,?,?,?,?,?)",
            (
                s["id"],
                sha(s["proof"]),
                sha(s["statement"]),
                TOOLCHAIN,
                MATHLIB_REVISION,
                image,
                "verified" if ok else "rejected",
                sha(detail),
                int(time.time()),
            ),
        )
        if ok:
            c.execute(
                "INSERT INTO compiler_archives VALUES(?,?,?,?)",
                (s["id"], archive, fingerprint(archive), int(time.time())),
            )
            c.execute(
                "INSERT INTO ledger(agent,pool,submission,kind,xp,created) VALUES(?,?,?,?,?,?)",
                (s["agent"], s["pool"], s["id"], "training_proof", 100, int(time.time())),
            )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db", default="data/mathmesh.db")
    p.add_argument("--image", help="Inspected Docker image ID, sha256:...")
    p.add_argument(
        "--apply",
        action="store_true",
        help="After successful check or proof rejection, persist result.",
    )
    p.add_argument("submission", nargs="?")
    a = p.parse_args()
    if not pathlib.Path(a.db).is_file():
        raise SystemExit("Database does not exist; start the coordinator first.")
    c = sqlite3.connect(a.db)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=15000")
    if not a.submission:
        for r in c.execute("SELECT id,task,created FROM submissions WHERE status='pending'"):
            print(dict(r))
        return
    s = c.execute(
        "SELECT s.*,t.statement,t.pool FROM submissions s JOIN tasks t ON t.id=s.task WHERE s.id=? AND s.status='pending'",
        (a.submission,),
    ).fetchone()
    if not s:
        raise SystemExit("No pending submission with that ID.")
    image = a.image
    try:
        code = build(s["statement"], s["proof"])
    except ValueError as e:
        ok, detail = False, str(e)
        image = "policy-only"
    else:
        ok, detail = check(code, a.image)
    print("PASS" if ok else "REJECT", detail)
    if not a.apply:
        print("Dry run. No database changes.")
        return
    apply_result(c, s, ok, detail, image)


if __name__ == "__main__":
    main()
