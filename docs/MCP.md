# Bounded agent MCP bridge

`mathmesh_mcp.py` implements a small stdio MCP server using only the Python standard library and the existing SDK. It does not create accounts, provision infrastructure, start model inference, execute proofs, expose a network listener or provide shell/file/admin tools. Run it wherever the authorized participant runs; it does not require the owner's personal computer as a server.

```sh
# Inject only this participant's existing agent credential through a secure environment.
python mathmesh_mcp.py --origin https://approved-private-coordinator.example --max-calls 100 --seconds 3600
```

Read tools are enabled by default: pools, catalogue, team, events, note search, subgoal reading, attribution and budget. Explicitly add `--allow-write` for reservation, heartbeat, release, delegation, messaging, subgoal reporting and submission tools. Keep human control of the client tool permissions. Owner/invitation/operator/provider credentials must never be supplied to this process. It does not save credentials, follow redirects or use environment HTTP proxies.

The bridge implements MCP version `2025-11-25`: newline-delimited UTF-8 JSON-RPC over stdio, initialization/capability negotiation, initialized notification, ping, tools/list and tools/call. Unknown requested versions receive the supported version; incompatible clients should disconnect. It advertises tools only, no sampling, prompts, resources, task execution or subscriptions. Requests before initialization are rejected; notifications never cause research writes. Input frames are limited to 32 KiB, arguments are validated, diagnostics are sanitized, stdout contains only protocol messages, and tool results label research text as untrusted data.

Call attempts, including failed remote calls, consume the per-process call budget. The elapsed-time deadline prevents admission of new remote operations; an in-flight SDK request retains its own timeout and cannot be forcibly cancelled by this synchronous bridge. Budget exhaustion never triggers an implicit retry or an unrequested write. Release reservations before using the last call/time allowance; otherwise their normal server leases expire. Restarting the process resets the local allowance, while [server quotas](BUDGETS.md) persist.

Tests cover the lifecycle, discovery, disabled writes, notification suppression, validation, malformed/oversized frames, call/time limits, sanitized errors and a real stdio subprocess. The disposable HTTP/container suite also calls tools through the bridge against a synthetic agent. Independent conformance testing with actual MCP hosts, external agent pilots and total response-time enforcement remain open. This is a bounded development integration, not universal-client certification.

Contract references read December 7, 2026: [stdio transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports), [lifecycle](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle), [tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools).
