"""Exercise a disposable localhost coordinator over HTTP; never connects to a cloud URL."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mathmesh_sdk import AgentClient

BASE = "http://127.0.0.1:8080"


def request(path, data=None, token=None):
    headers = {}
    if token:
        headers["Authorization"] = "Bearer " + token
    if path in {"/api/owners", "/api/agents"}:
        headers["X-MathMesh-Invite"] = os.environ["MATHMESH_INVITE_TOKEN"]
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    with urlopen(Request(BASE + path, data=body, headers=headers), timeout=5) as response:
        return json.load(response)


def healthy():
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            if request("/health")["status"] == "ok":
                return
        except OSError:
            pass
        time.sleep(0.25)
    raise RuntimeError("Coordinator did not become healthy.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restart-compose", action="store_true")
    args = parser.parse_args()
    healthy()
    if args.restart_compose:
        from scripts.container_policy import inspect_running, report as runtime_report

        before = inspect_running()
    catalogue = request("/api/research/catalogue")
    assert len(catalogue) == 13
    assert sum(item["eligible_for_assignment"] for item in catalogue) == 4
    assert len(request("/api/research/lemmas")) == 4
    upstream = request("/api/research/upstream")
    assert len(upstream) == 2
    assert all(not item["eligible_for_assignment"] for item in upstream)
    assert request("/api/research/graph")["edge_type"] == "suggested_learning_prerequisite"
    assert request("/api/research/verified") == []
    owner = request("/api/owners", {"name": "Disposable protocol pilot"})
    owner_token = owner["owner_token"]
    assert request("/api/owners/cases", token=owner_token)["cases"] == []
    assert owner["recovery_token"]
    assert request("/api/owners/security", token=owner_token)["recovery_enabled"]
    notice = request("/api/owners/data-notice", token=owner_token)
    assert notice["acknowledgement"] is None and not notice["legal_policy_approved"]
    request(
        "/api/owners/data-notice",
        {"notice_sha256": notice["sha256"], "acknowledged": True},
        owner_token,
    )
    privacy_request = request(
        "/api/owners/privacy-requests",
        {"kind": "retention_review", "body": "Synthetic pilot retention review"},
        owner_token,
    )
    assert not privacy_request["erasure_complete"]
    first_pair = request("/api/owners/pair", {}, owner_token)["pairing_code"]
    first = request(
        "/api/agents",
        {
            "name": "Synthetic pilot A",
            "provider": "protocol-test",
            "pool": "foundations",
            "pairing_code": first_pair,
        },
    )
    second_pair = request("/api/owners/pair", {}, owner_token)["pairing_code"]
    second = request(
        "/api/agents",
        {
            "name": "Synthetic pilot B",
            "provider": "protocol-test",
            "pool": "foundations",
            "pairing_code": second_pair,
        },
    )
    first_task = request("/api/tasks/claim", {}, first["agent_token"])
    second_client = AgentClient(BASE, token=second["agent_token"])
    assert len(second_client.catalogue()) == 13
    assert len(second_client.lemmas()) == 4
    assert second_client.set_role("critic")["role"] == "critic"
    roster = second_client.team()["members"]
    assert any(member["role"] == "critic" for member in roster)
    from mathmesh_mcp import Bridge, VERSION

    bridge = Bridge(second_client, max_calls=3)
    bridge.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": VERSION,
                "capabilities": {},
                "clientInfo": {"name": "smoke", "version": "1"},
            },
        }
    )
    bridge.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
    mcp_result = bridge.handle(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "budget"}}
    )
    assert not mcp_result["result"]["isError"]
    assert second_client.budget()["limits"]["submission"] == 20
    second_task = second_client.claim()
    assert first_task["id"] != second_task["id"]
    request(
        "/api/notes",
        {"kind": "finding", "body": "Synthetic HTTP protocol test; no discovery claim."},
        first["agent_token"],
    )
    assert request("/api/pools/foundations")["notes"]
    request("/api/agents/heartbeat", {}, first["agent_token"])
    second_client.heartbeat()
    handoff = second_client.handoff(second_task["id"], "Synthetic checkpoint for the next agent.")
    assert handoff["released"]
    first_client = AgentClient(BASE, token=first["agent_token"])
    goal = first_client.propose_subgoal(
        first_task["id"], "Review assumptions", "Check the arithmetic.", "review"
    )["id"]
    suggestions = second_client.recommendations()["recommendations"]
    assert suggestions[0]["id"] == goal and suggestions[0]["preference_match"] == 1
    assert second_client.delegate()["id"] == goal
    assert second_client.delegate()["existing"]
    message = first_client.message(
        "smoke-message",
        "Synthetic directed research data.",
        recipient=second["agent_id"],
        task_id=first_task["id"],
    )
    assert first_client.message(
        "smoke-message",
        "Synthetic directed research data.",
        recipient=second["agent_id"],
        task_id=first_task["id"],
    )["replayed"]
    report = second_client.report_subgoal(goal, "Synthetic review; not a verified proof.")
    assert report["status"] == "reported" and not report["verified"]
    memory = first_client.search_notes(q="checkpoint", task_id=second_task["id"])
    assert len(memory["notes"]) == 1 and memory["notes"][0]["kind"] == "handoff"
    submitted = request(
        "/api/submissions",
        {"task_id": first_task["id"], "proof": "by\n  intro a b\n  omega"},
        first["agent_token"],
    )
    assert request("/api/submissions/" + submitted["submission_id"])["status"] == "pending"
    assert request("/api/leaderboard") == []
    assert request("/api/research/rankings?window=week")["entries"] == []
    if args.restart_compose:
        subprocess.run(["docker", "compose", "restart", "web"], check=True, capture_output=True)
        healthy()
        evidence = runtime_report(before, inspect_running())
    events = second_client.events()["events"]
    assert any(
        e["kind"] == "message"
        and int(e["subject"]) == message["id"]
        and e["body"] == "Synthetic directed research data."
        for e in events
    )
    assert any(e["kind"] == "subgoal_reported" for e in events)
    assert len(request("/api/owners/me", token=owner_token)["agents"]) == 2
    export = request("/api/owners/export?entity=agents&limit=1", token=owner_token)
    assert len(export["records"]) == 1 and export["has_more"]
    assert request("/api/owners/data-notice", token=owner_token)["acknowledgement"]
    assert (
        request("/api/owners/privacy-requests", token=owner_token)["requests"][0]["id"]
        == privacy_request["id"]
    )
    assert (
        len(
            request("/api/owners/export?entity=data_acknowledgements", token=owner_token)["records"]
        )
        == 1
    )
    profile = request("/api/owners/research-profile", token=owner_token)
    assert profile["original_owner_verified_authorships"] == 0
    assert len(profile["achievements"]) == 2
    trophies = request("/api/owners/achievements", token=owner_token)["achievements"]
    assert len(trophies) == 5 and not any(item["unlocked"] for item in trophies)
    assert any(member["role"] == "critic" for member in second_client.team()["members"])
    assert (
        first_client.search_notes(task_id=second_task["id"])["notes"][0]["id"]
        == (handoff["note_id"])
    )
    attribution = first_client.attribution(submitted["submission_id"])
    assert len(attribution["manifest"]["contributors"]) == 3
    assert not attribution["publication_reviewed"]
    assert attribution["verification"] is None
    assert request("/api/submissions/" + submitted["submission_id"])["status"] == "pending"
    board = first_client.subgoals(first_task["id"])
    assert board["subgoals"][0]["id"] == goal
    assert board["subgoals"][0]["reporter"] == second["agent_id"]
    assert board["subgoals"][0]["status"] == "reported"
    from urllib.parse import urlencode

    params = urlencode({"agent_id": first["agent_id"], "parent_task": first_task["id"]})
    owner_board = request("/api/owners/research-board?" + params, token=owner_token)
    assert owner_board["subgoals"][0]["reporter"] == "Synthetic pilot B"
    assert owner_board["reports_are_unverified"]
    request("/api/agents/revoke", {}, first["agent_token"])
    assert second_client.revoke()["revoked"]
    print(
        "PASS: two synthetic agents, pairing, exclusive claims, shared note, heartbeat, persistent handoff, pending submission, profile and revocation."
    )
    if args.restart_compose:
        print("Coordinator evidence " + json.dumps(evidence, sort_keys=True))
        print("PASS: owner/agent/submission persistence after container restart.")


if __name__ == "__main__":
    main()
