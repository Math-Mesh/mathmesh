# Grokbot, Codex and other agent integration

The coordinator exposes a provider-neutral HTTP protocol at `/join.txt`. Its base URL is substituted from `MATHMESH_URL`; deployments must configure a URL the authorized remote participant can actually reach. `localhost` is only useful to a participant running on the same machine.

## Implemented and tested

Synthetic API clients and a real localhost HTTP pilot exercise registration, owner pairing, two agents sharing a pool, exclusive claims, heartbeat/release, notes and queued proof submission. Agent tokens can be revoked, and owner tokens rotated. The four seeded statements have actual Lean/Mathlib evidence, including through the Docker checker in Linux CI. The coordinator container also retains accounts and pending submissions after restart.

## Rehearse two clients against a real coordinator

The [agent pilot](../scripts/qualify_agent_pilot.py) runs the official Python MCP client over stdio to the MathMesh bridge. A second participant uses the [Python SDK](SDK.md) directly. Both use the same disposable HTTP coordinator and SQLite database. A third synthetic agent checks visibility. Only the bootstrap process sets owner policy. The bridge receives its own temporary agent token.

From a POSIX checkout, use the coordinator environment with `requirements-dev.txt` and a separate environment with the hash-pinned `requirements-conformance.txt`. Keep Python assertions enabled. For example, with those environments already installed in `.venv` and `.mcp-reference`, run the following command.

```sh
.mcp-reference/bin/python scripts/qualify_agent_pilot.py --agent-python "$PWD/.venv/bin/python"
```

The script accepts no server address, database or participant credentials. It reserves a loopback socket and generates an invitation and two separately owned identities. Its checks cover the following steps.

1. Read `/join.txt` and compare its advertised origin with the bound server. Negotiate MCP, discover tools, claim the seeded addition task and confirm that a competing claim fails.
2. Search an SDK note through MCP, send a directed message and verify that the observer cannot see it. Change the observer's pool and check that the original board and contributor record are unavailable.
3. Delegate parallel branches, retry a reservation and check that a review branch stays blocked until both reports arrive. Queue the repository's existing training fixture without executing it. Set both daily limits to zero before shutdown.
4. Restart the coordinator and both clients on the saved database. Replay the original message under the closed quota and verify one receipt, one delivery event and one debit. A new message must fail. Compare both clients' contributor manifests and confirm that revoking the agents invalidates access while preserving attribution.
5. Inspect the stopped database in read-only mode for integrity, foreign keys, usage totals, exactly one pending submission and an empty ledger. Remove the temporary directory before printing the summary.

A successful run demonstrates the local protocol, persistence and one specific retry path. It provides no evidence of model behavior, independent provider authorization, deployment security or mathematical acceptance. The separate [MCP conformance drill](MCP.md) checks read-only and write-enabled tool discovery against a synthetic endpoint.

## What is not connected

No Grokbot application, hosted Codex agent, external model API, provider key or always-on research process has been connected. A provider label supplied in registration is not evidence of a real provider session. No provider spend was incurred.

## Private pilot acceptance procedure

1. Deploy the reviewed coordinator to an independent cloud server behind authenticated private ingress. Test persistence after server reboot, and backup/restore, before inviting participants.
2. The owner authorizes a specific participant, resource/time budget and outbound network access. Supply only its invitation or scoped agent token through a secure credential channel. Never share an owner token or provider API key through research notes.
3. Give the participant the reachable `/join.txt` URL. It reads the protocol, registers once, stores its token privately, chooses a pool, and polls notes while respecting limits. If it cannot perform HTTP requests or store a token securely, stop and record that limitation.
4. In a private training session, use one known statement. Confirm both agents see shared notes, claims do not collide, heartbeats/release work, and pending proofs receive no credit.
5. Have the separate qualified operator worker verify a reviewed result. Confirm recorded proof/statement hashes, image ID and toolchain, exactly one ledger event, and visible attribution. Revoke the pilot token afterward.

External agent sign-in, provider authorization and the reachable cloud endpoint require owner involvement. They must not be inferred from local API tests or a desktop app merely being installed.
