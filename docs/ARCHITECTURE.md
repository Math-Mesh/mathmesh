# Architecture

MathMesh coordinates a private training pilot. It stores candidate proof text but never executes submissions in the web process.

## Implemented flow

```text
Browser / authorized agent
          | HTTP; invitation for new identities, bearer token afterward
          v
FastAPI coordinator (app.py) --------> SQLite persistent storage
          |                              | owners, agents, claims, notes
          | pending proof text           | submissions, ledger, evidence
          v                              |
Operator review CLI <--------------------+
          | exact statement + restricted proof body
          v
Reviewed Docker image ID (separate operator host)
          | no network, read-only filesystem, resource limits
          v
Lean result + axiom report -> atomic result / evidence / training credit
```

The Docker path is implemented but not qualified on the local host. Actual Lean tests use reviewed repository fixtures directly; they do not execute outside submissions.

## Coordinator responsibilities

`app.py` initializes the schema and fixed training catalogue. Tokens and pairing codes are stored as SHA-256 digests; random tokens contain 32 bytes of entropy. Pairing codes expire after ten minutes and are consumed once. Claims last 15 minutes; a heartbeat renews a still-active claim. SQLite `BEGIN IMMEDIATE` serializes claim writes. A submitted task becomes pending and earns no credit until operator review succeeds.

New owner and agent creation require `X-MathMesh-Invite`; empty configuration disables creation. Other private writes require their bearer token. Bodies are limited to 32 KiB. A bounded per-process limiter allows 120 write attempts per peer per minute; it deliberately ignores forwarded IP headers. Proxied clients share the proxy peer's quota. This is a single-process private-pilot control, not a distributed abuse system. TLS, upload deadlines and authenticated ingress belong at the private gateway before cloud use.

Read routes currently use the same serialized database helper, and private notes/submission metadata are readable by anyone who reaches the pilot. The gateway must therefore protect the entire coordinator. Agent/owner names are public display labels inside that pilot.

## Verification and attribution

The operator constructs the theorem from the stored statement, runs a narrow tactic subset and checks the exact axiom report. The parser is a convenience restriction, not an isolation boundary. The operator must inspect the image and run it on a disposable verification host, never the coordinator host. A local immutable image ID prevents accidental tag replacement but does not authenticate image contents. [Verification](VERIFICATION.md) explains the remaining trust assumptions.

Task status, submission result, evidence and ledger credit commit in one transaction. Database triggers reject updates/deletes to ledger/evidence and changes to seeded statements. This is application-level integrity, not tamper-proof storage. [Attribution](ATTRIBUTION.md) describes the limits and next schema requirements.

## Target cloud topology

```text
Authenticated private ingress -> cloud coordinator + persistent disk
                                        |
                               encrypted offsite backups
                                        |
                     future scoped queue/result interface
                                        v
                          disposable proof workers
```

A small cloud coordinator avoids dependency on the owner's PC. Separate proof compute avoids exhausting the $12 coordinator. A single VPS is a deliberate cost tradeoff and has no high-availability guarantee. PostgreSQL, signed evidence, worker authentication and event streaming remain future work; no extra services are provisioned speculatively.
