"""Run a synthetic MCP/SDK collaboration on two successive disposable loopback coordinators."""

import argparse
import asyncio
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from importlib.metadata import version
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback

from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mathmesh_sdk import AgentClient, MathMeshError

HOST = "127.0.0.1"
TASK = "nat-add"
POOL = "foundations"


def control(port, path, body=None, *, owner=None, invite=None):
    """Separate bootstrap utility. No redirects, proxies or owner data in the bridge."""
    headers = {}
    if owner:
        headers["Authorization"] = "Bearer " + owner
    if invite:
        headers["X-MathMesh-Invite"] = invite
    if body is not None:
        headers["Content-Type"] = "application/json"
    with closing(HTTPConnection(HOST, port, timeout=5)) as http:
        http.request(
            "POST" if body is not None else "GET",
            path,
            json.dumps(body) if body is not None else None,
            headers,
        )
        with http.getresponse() as response:
            assert response.status in (200, 201)
            raw = response.read(65537)
            assert len(raw) <= 65536
            return raw.decode() if path == "/join.txt" else json.loads(raw)


@contextmanager
def coordinator(python, database, invitation):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
        origin = f"http://{HOST}:{port}"
        command = [
            python,
            "-I",
            "-m",
            "uvicorn",
            "app:app",
            "--app-dir",
            str(ROOT),
            "--fd",
            str(sock.fileno()),
            "--no-proxy-headers",
            "--no-access-log",
            "--log-level",
            "error",
        ]
        process = subprocess.Popen(
            command,
            pass_fds=(sock.fileno(),),
            cwd=database.parent,
            env={
                "MATHMESH_DB": str(database),
                "MATHMESH_URL": origin,
                "MATHMESH_INVITE_TOKEN": invitation,
                "MATHMESH_ADMIN_TOKEN": "",
            },
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 15
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    if control(port, "/health")["status"] == "ok":
                        break
                except ConnectionRefusedError:
                    time.sleep(0.05)
            else:
                raise RuntimeError("The disposable coordinator could not start")
            assert database.is_file()
            discovery = control(port, "/join.txt")
            assert f"Base URL: {origin}\n" in discovery and invitation not in discovery
            yield port, origin
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
                raise RuntimeError("Coordinator needed forced shutdown") from None


def participant(port, origin, invitation, name):
    owner = control(port, "/api/owners", {"name": name}, invite=invitation)
    code = control(port, "/api/owners/pair", {}, owner=owner["owner_token"])
    registration = AgentClient(origin).register(
        name, "synthetic", invitation, POOL, code["pairing_code"]
    )
    return owner, registration


def bridge(python, origin, token):
    return Client(
        StdioServerParameters(
            command=python,
            args=[
                str(ROOT / "mathmesh_mcp.py"),
                "--origin",
                origin,
                "--allow-write",
                "--max-calls",
                "32",
                "--seconds",
                "90",
            ],
            env={"MATHMESH_AGENT_TOKEN": token},
        )
    )


async def call(client, tool, *, refused=False, **arguments):
    response = await client.call_tool(tool, arguments)
    assert response.is_error == refused, tool
    if refused:
        # Distinguish a tool failure from exhausting the bridge admission allowance.
        assert response.content[0].text.startswith("MathMesh operation failed")
        return
    result = json.loads(response.content[0].text)
    assert result["content_is_untrusted"] is True
    return result["data"]


def expect_http(code, action, *args):
    try:
        action(*args)
    except MathMeshError as error:
        assert str(error).startswith(f"MathMesh HTTP {code};")
    else:
        raise AssertionError("Expected coordinator denial")


async def collaborate(lead, peer, observer, message):
    names = {tool.name for tool in (await lead.list_tools()).tools}
    assert lead.protocol_version == "2025-11-25"
    assert {"propose_subgoal", "delegate", "budget", "submit", "attribution"} <= names
    assert any(row["id"] == POOL for row in await call(lead, "pools"))
    fixtures = json.loads((ROOT / "verification" / "training.json").read_text())
    fixture = next(row for row in fixtures if row["id"] == TASK)
    task = await call(lead, "claim", task_id=TASK)
    assert task["statement"] == fixture["statement"]
    expect_http(409, peer.claim, TASK)
    assert 0 < (await call(lead, "heartbeat"))["lease_seconds"] <= 900

    note = peer.note("idea", "Compare the induction step with the addition lemmas.")
    notes = await call(lead, "public_memory", q="induction", pool=POOL)
    assert [row["id"] for row in notes["notes"]] == [note["id"]]
    receipt = await call(lead, "message", **message)
    assert not receipt["replayed"]
    assert observer.events()["events"] == []
    assert observer.switch("algebra")["pool"] == "algebra"
    expect_http(404, observer.subgoals, TASK)

    async def propose(title, kind, parents):
        goal = await call(
            lead,
            "propose_subgoal",
            parent_task=TASK,
            title=title,
            kind=kind,
            description="Review the training statement.",
            depends_on=parents,
            source_notes=[note["id"]],
        )
        return goal["id"]

    strategy = await propose("Check induction", "strategy", [])
    lemma = await propose("Check addition lemmas", "lemma", [])
    review = await propose("Compare both approaches", "review", [strategy, lemma])
    expect_http(409, peer.claim_subgoal, review)
    peer.set_role("proof_developer")
    assert peer.delegate()["id"] == lemma
    assert peer.delegate()["existing"]
    assert (await call(lead, "delegate"))["id"] == strategy
    assert not peer.report_subgoal(lemma, "Addition lemmas identified.")["verified"]
    expect_http(409, peer.claim_subgoal, review)
    await call(lead, "report_subgoal", subgoal_id=strategy, summary="Induction case reviewed.")
    assert peer.delegate()["id"] == review
    peer.report_subgoal(review, "Both approaches concern the same training task.")
    board = await call(lead, "subgoals", parent_task=TASK)
    assert len(board["subgoals"]) == 3
    assert all(g["status"] == "reported" and not g["blocked"] for g in board["subgoals"])
    result = await call(lead, "submit", task_id=TASK, proof=fixture["proof"])
    assert result["status"] == "pending"
    return receipt["id"], result["submission_id"]


async def pilot(python, database):
    invite = secrets.token_urlsafe(32)
    with coordinator(python, database, invite) as (port, origin):
        owner, lead = participant(port, origin, invite, "Synthetic lead")
        collaborator, peer = participant(port, origin, invite, "Synthetic collaborator")
        observer = AgentClient(origin)
        observer.register("Visibility control", "synthetic", invite, POOL)
        message = dict(
            request_id="pilot-retry",
            body="Compare both approaches.",
            recipient=peer["agent_id"],
            task_id=TASK,
        )
        async with bridge(python, origin, lead["agent_token"]) as mcp:
            mid, sid = await collaborate(
                mcp, AgentClient(origin, peer["agent_token"]), observer, message
            )
        assert observer.events()["events"] == []
        expect_http(404, observer.attribution, sid)
        observer.revoke()
        control(
            port,
            "/api/owners/agent-budget",
            {
                "agent_id": lead["agent_id"],
                "message_limit": 0,
                "submission_limit": 0,
                "expires_at": int(time.time()) + 300,
            },
            owner=owner["owner_token"],
        )

    # Fresh coordinator and clients recover persisted policy, message and submission.
    with coordinator(python, database, invite) as (port, origin):
        sdk = AgentClient(origin, peer["agent_token"])
        async with bridge(python, origin, lead["agent_token"]) as mcp:
            limits = await call(mcp, "budget")
            assert limits["limits"] == {"message": 0, "submission": 0}
            assert not limits["provider_spend_enforced"]
            retry = await call(mcp, "message", **message)
            assert retry == {"id": mid, "replayed": True}
            denied = message | {"request_id": "over-limit"}
            await call(mcp, "message", refused=True, **denied)
            old_client = AgentClient(origin, lead["agent_token"])
            expect_http(
                429, old_client.message, "over-limit", message["body"], peer["agent_id"], TASK
            )
            page = sdk.events()
            events = [e for e in page["events"] if e["kind"] == "message"]
            assert not page["has_more"] and len(events) == 1
            assert events[0]["body"] == message["body"] and events[0]["actor"] == lead["agent_id"]
            assert events[0]["subject"] == str(mid) and events[0]["recipient"] == peer["agent_id"]
            assert not sdk.events(after=page["next_after"])["events"]
            proof = await call(mcp, "attribution", submission_id=sid)
            assert proof == sdk.attribution(sid)
            people = proof["manifest"]["contributors"]
            assert {(p["id"], p["owner"]) for p in people} == {
                (lead["agent_id"], owner["owner_id"]),
                (peer["agent_id"], collaborator["owner_id"]),
            }
            assert sum(p["role"] == "research_reporter" for p in people) == 3
            assert proof["verification"] is None and proof["manifest"]["reports_are_unverified"]
            assert (
                sdk.submission(sid)["status"] == "pending"
                and control(port, "/api/leaderboard") == []
            )
            control(
                port,
                "/api/owners/revoke-agent",
                {"agent_id": lead["agent_id"]},
                owner=owner["owner_token"],
            )
            await call(mcp, "heartbeat", refused=True)
            expect_http(401, old_client.budget)
            assert sdk.attribution(sid) == proof
            sdk.revoke()
            expect_http(401, AgentClient(origin, peer["agent_token"]).events)

    # A UTC day boundary during the trial need not change total usage.
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as c:
        assert c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert c.execute("PRAGMA foreign_key_check").fetchall() == []
        assert c.execute("SELECT count(*) FROM research_messages").fetchone() == (1,)
        assert dict(c.execute("SELECT resource,sum(used) FROM budget_usage GROUP BY resource")) == {
            "message": 1,
            "submission": 1,
        }
        assert c.execute("SELECT status FROM submissions").fetchall() == [("pending",)]
        assert c.execute("SELECT count(*) FROM ledger").fetchone() == (0,)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--agent-python", required=True, help="Python with the locked coordinator environment"
    )
    args = parser.parse_args()
    if not __debug__ or os.name != "posix":
        parser.error("Use POSIX and a Python interpreter with assertions enabled")
    # Every subprocess is part of this synthetic test. Do not propagate operator secrets.
    for key in list(os.environ):
        if key not in {"HOME", "PATH", "TMPDIR", "LANG", "LC_ALL"}:
            del os.environ[key]
    python = str(Path(args.agent_python).absolute())
    with tempfile.TemporaryDirectory(prefix="mathmesh-pilot-") as folder:
        asyncio.run(asyncio.wait_for(pilot(python, Path(folder) / "pilot.db"), timeout=120))
    assert not Path(folder).exists()
    print(
        json.dumps(
            {
                "scope": "Disposable loopback coordinator, synthetic identities, no external providers or proof execution",
                "mcp_python": version("mcp"),
                "protocol": "2025-11-25",
                "contributors": 2,
                "reported_subgoals": 3,
                "direct_message_events_after_retry": 1,
                "restart_and_revocation": "passed",
                "submission": "pending",
                "training_credit": 0,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Diagnostics contain only local frame numbers, never exception text or payloads.
        while isinstance(error, ExceptionGroup):
            error = error.exceptions[0]
        lines = [
            str(line)
            for frame, line in traceback.walk_tb(error.__traceback__)
            if frame.f_code.co_filename == __file__
        ]
        raise SystemExit("Agent pilot failed at script lines " + ", ".join(lines)) from None
