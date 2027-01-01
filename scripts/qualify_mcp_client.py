"""Official MCP reference-client interoperation over real stdio; synthetic loopback data only."""

import argparse
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import threading

from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "synthetic-reference-client-token"
PROPOSAL = {
    "parent_task": "fixture",
    "title": "Second branch",
    "kind": "review",
    "description": "Check both reports.",
    "depends_on": ["first", "other"],
    "source_notes": [1, 4],
}


async def exercise(origin, agent_python, write=False):
    parameters = StdioServerParameters(
        command=agent_python,
        args=[
            str(ROOT / "mathmesh_mcp.py"),
            "--origin",
            origin,
            "--max-calls",
            "3",
            "--seconds",
            "30",
        ]
        + (["--allow-write"] if write else []),
        env={"MATHMESH_AGENT_TOKEN": TOKEN},
    )
    async with Client(parameters) as client:
        tools = await client.list_tools()
        names = {tool.name for tool in tools.tools}
        assert "budget" in names and "public_memory" in names
        assert ("claim" in names) == write
        assert ("propose_subgoal" in names) == write
        assert not any("owner" in name or "admin" in name or "recovery" in name for name in names)
        response = await client.call_tool("heartbeat" if write else "budget", {})
        assert not response.is_error
        payload = json.loads(response.content[0].text)
        assert payload["content_is_untrusted"]
        assert ("lease_seconds" if write else "limits") in payload["data"]
        if write:
            proposal = await client.call_tool("propose_subgoal", PROPOSAL)
            assert not proposal.is_error
            assert json.loads(proposal.content[0].text)["data"]["id"] == "synthetic-branch"
        assert client.protocol_version == "2025-11-25"
        return {"protocol": client.protocol_version, "tools": len(names), "writes_enabled": write}


def qualify(agent_python):
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append((self.command, self.path, self.headers.get("Authorization")))
            assert self.path == "/api/agents/budget"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"limits":{"message":200,"submission":20}}')

        def do_POST(self):
            received.append((self.command, self.path, self.headers.get("Authorization")))
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            if self.path == "/api/research/subgoals":
                assert json.loads(body) == PROPOSAL
                response = b'{"id":"synthetic-branch"}'
            else:
                assert self.path == "/api/agents/heartbeat"
                response = b'{"lease_seconds":900}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(response)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = "http://127.0.0.1:" + str(server.server_port)
    try:
        reads = asyncio.run(asyncio.wait_for(exercise(origin, agent_python), timeout=20))
        writes = asyncio.run(asyncio.wait_for(exercise(origin, agent_python, True), timeout=20))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    assert len(received) == 3 and all(row[2] == "Bearer " + TOKEN for row in received)
    return {
        "reference_client": "official mcp Python 2.x",
        "read_only": reads,
        "explicit_writes": writes,
        "http_requests": len(received),
        "scope": "Real stdio/reference-client negotiation and synthetic loopback HTTP; no external model/provider host",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-python", default=sys.executable)
    args = parser.parse_args()
    print(json.dumps(qualify(args.agent_python), indent=2))


if __name__ == "__main__":
    main()
