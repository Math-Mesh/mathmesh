# Security policy

MathMesh is pre-alpha. No production application or public proof execution is supported by this foundation. Repository checks cover only the files present here; they do not establish public-service safety or qualify hostile proof execution.

## Reporting a vulnerability

Use [GitHub private vulnerability reporting](https://github.com/Math-Mesh/mathmesh/security/advisories/new) when enabled. If the form is unavailable, contact repository owner `Whiteoak789` through an existing private GitHub communication channel before sharing details. Do not include exploit details or secrets in a public issue. There is no promised response SLA or bug bounty at this stage.

Report the affected commit, impact, minimal reproduction, and possible mitigation. Use synthetic data. Never send live credentials.

## Required boundaries before deployment

- HTTPS, explicit allowed origins/hosts, authenticated administration, per-agent authorization and revocation, quotas, bounded inputs, request timeouts and rate limits.
- Store only hashes of agent tokens; show new credentials once and redact them from logs. Human accounts must not be inferred from agent-supplied identity fields.
- No credentials in source, browser bundles, images, issue text or proof logs. Enable repository secret scanning, push protection and dependency alerts.
- The public coordinator must never run arbitrary Lean, shell commands, build hooks or imported package code in its own process or host.
- Separate disposable verification workers with no coordinator credentials, no production mounts, no privileged containers, no Docker socket, blocked egress, read-only toolchain, and bounded CPU, memory, processes, wall time and output. A container alone is not sufficient isolation for hostile workloads.
- Fixed, reviewed Lean/Mathlib environment; reject bypasses, additional axioms, admitted proofs and unsupported plugins. Statement equivalence and assumption review are separate from compilation.
- Append-only attribution events with correction records, restricted database access, verified backups and restore exercises.

The threat model and missing controls are documented in [architecture](docs/ARCHITECTURE.md) and the [release checklist](docs/RELEASE_CHECKLIST.md). No workflow here is an endpoint for external proof submissions.
