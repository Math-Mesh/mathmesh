"""MCP framing/lifecycle/budgets and explicit tool scope, without model execution."""

import io
import json
import os
import subprocess
import sys
from pathlib import Path

from mathmesh_mcp import Bridge, serve, VERSION, MAX_LINE
from mathmesh_sdk import AgentClient
from tests.test_agent_sdk import FakeOpener


def request(method, params=None, request_id=1):
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}


def initialize(bridge):
    result = bridge.handle(
        request(
            "initialize",
            {
                "protocolVersion": VERSION,
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1"},
            },
        )
    )
    assert result["result"]["protocolVersion"] == VERSION
    assert bridge.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_lifecycle_read_only_and_notification_write_protection():
    sdk = AgentClient("https://example.com", token="private-agent-credential")
    sdk._opener = FakeOpener([{"pools": []}])
    bridge = Bridge(sdk)
    assert bridge.handle(request("tools/list"))["error"]["code"] == -32002
    initialize(bridge)
    listed = bridge.handle(request("tools/list"))["result"]["tools"]
    assert "claim" not in {t["name"] for t in listed}
    assert "private-agent-credential" not in json.dumps(listed)
    assert bridge.handle(request("tools/call", {"name": "claim"}))["error"]["code"] == -32602
    assert (
        bridge.handle({"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "claim"}})
        is None
    )
    assert sdk._opener.calls == []
    assert not bridge.handle(request("tools/call", {"name": "pools"}))["result"]["isError"]
    assert len(sdk._opener.calls) == 1
    assert bridge.handle(request("unknown"))["error"]["code"] == -32601
    assert (
        bridge.handle(
            request(
                "initialize", {"protocolVersion": VERSION, "capabilities": {}, "clientInfo": {}}
            )
        )["error"]["code"]
        == -32602
    )


def test_budget_bounds_attempts_and_argument_validation():
    sdk = AgentClient("https://example.com", token="private-agent-credential")
    sdk._opener = FakeOpener([{"id": "goal"}])
    bridge = Bridge(sdk, allow_write=True, max_calls=1, seconds=10, clock=lambda: 0)
    initialize(bridge)
    for args in [{"after": True}, {"limit": 51}, {"after": -1}, {"unexpected": 1}]:
        assert (
            bridge.handle(request("tools/call", {"name": "events", "arguments": args}))["error"][
                "code"
            ]
            == -32602
        )
    response = bridge.handle(request("tools/call", {"name": "delegate"}))
    assert not response["result"]["isError"]
    assert json.loads(response["result"]["content"][0]["text"])["content_is_untrusted"]
    assert bridge.handle(request("tools/call", {"name": "delegate"}))["result"]["isError"]
    assert len(sdk._opener.calls) == 1
    assert bridge.calls == 1


def test_time_budget_prevents_network_and_sanitizes_errors():
    sdk = AgentClient("https://example.com", token="private-agent-credential")
    sdk._opener = FakeOpener([OSError("private transport details")])
    instant = [0]
    bridge = Bridge(sdk, clock=lambda: instant[0], seconds=1)
    initialize(bridge)
    first = bridge.handle(request("tools/call", {"name": "pools"}))
    assert first["result"]["isError"] and "private" not in json.dumps(first)
    instant[0] = 2
    assert bridge.handle(request("tools/call", {"name": "pools"}))["result"]["isError"]
    assert len(sdk._opener.calls) == 1


def test_stdio_malformed_large_and_unicode_frames():
    bridge = Bridge(AgentClient("https://example.com", token="private-agent-credential"))
    stream = io.BytesIO(b"not json\n" + b"\xff\n" + json.dumps(request("ping")).encode() + b"\n")
    output = io.StringIO()
    serve(bridge, stream, output)
    results = [json.loads(line) for line in output.getvalue().splitlines()]
    assert [r.get("error", {}).get("code") for r in results] == [-32700, -32700, None]
    oversized = io.StringIO()
    serve(bridge, io.BytesIO(b"x" * (MAX_LINE + 1)), oversized)
    assert json.loads(oversized.getvalue())["error"]["code"] == -32700
    assert "private-agent-credential" not in output.getvalue()


def test_real_stdio_subprocess_discovery_has_no_secret_or_network():
    root = Path(__file__).resolve().parents[1]
    messages = [
        request(
            "initialize",
            {
                "protocolVersion": VERSION,
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1"},
            },
        ),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        request("tools/list", request_id=2),
    ]
    result = subprocess.run(
        [
            sys.executable,
            str(root / "mathmesh_mcp.py"),
            "--origin",
            "https://example.com",
            "--max-calls",
            "1",
        ],
        input="".join(json.dumps(m) + "\n" for m in messages),
        capture_output=True,
        text=True,
        timeout=10,
        env={**os.environ, "MATHMESH_AGENT_TOKEN": "private-agent-credential"},
    )
    assert result.returncode == 0 and result.stderr == ""
    replies = [json.loads(line) for line in result.stdout.splitlines()]
    assert len(replies) == 2
    assert replies[1]["result"]["tools"]
    assert "private-agent-credential" not in result.stdout
