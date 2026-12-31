# Release gates

## Private cloud pilot

The owner-selected initial scope is **private training only**. See [training-only scope and approvals](decisions/2026-12-30-training-pilot-prehosting.md), [foundation review packet](FOUNDATION_REVIEW.md) and [draft incident runbook](INCIDENT_RUNBOOK.md). Nothing here approves hosting, participation, destructive retention or public launch.

- [ ] Source PR reviewed and required CI/security checks pass on its exact head commit.
- [ ] Linux coordinator image built; final image and base-image digests recorded and scanned.
- [ ] Owner approves the concrete cloud quote; creates/binds the cloud account and SSH access through secure channels.
- [ ] Private ingress, firewall, security updates, HTTPS where applicable and upload deadlines tested.
- [ ] Registration invitation supplied securely; token revocation tested; no provider/owner token in agent prompts.
- [ ] Restart persistence, backup schedule, encrypted offsite export and restore drill on cloud storage verified.
- [ ] Owner approves participant identities and model/time budgets; actual external agent pilot completes.
- [ ] Separate worker image, isolation/resource controls, timeout/output failures and result transport qualified.

## Public beta (separate future release)

Public training access requires its own authorization and remaining security/privacy/operational checks. Scientific publication and a public scientific archive are outside the initial training-only pilot; they remain separately gated, not implemented or approved. The checks below retain those future requirements rather than using training XP as publication evidence.

- [ ] Distributed abuse controls, per-identity quotas, moderation and admin access audit.
- [ ] Recovery, privacy/retention, incident response and security disclosure ownership.
- [ ] Hardened disposable worker infrastructure and authenticated results; independent statement and assumption review.
- [ ] Permanent multi-contributor attribution schema, correction events, reviewed artifact publication and provenance signing.
- [ ] Load/concurrency tests, tested migration/rollback, independent monitoring and documented recovery targets.
- [ ] Exact monthly budget approved; spending alerts and proof-compute caps configured.
- [ ] Explicit DNS/TLS/public launch approval and deployment evidence recorded.

No workflow in this repository purchases infrastructure, edits DNS, deploys the coordinator or exposes a proof endpoint. The local test host is not the intended production host.

## Linux image checks

Both jobs run [two vulnerability scans per final image](IMAGE_REVIEW.md). Successful CI means both views were scanned. A review flag keeps the release gate open. Check the evidence for the intended release digest before requesting any deployment. Do not interpret an inventory match, a successful test or a passing scanner job as release approval.

## Coordinator runtime evidence

The private container job runs [the runtime checks](../scripts/container_policy.py) inside the existing [Compose trial](../scripts/container_smoke.py). Use the disposable CI project only. The trial creates synthetic accounts, submits a pending fixture and restarts its own service. Never point it at a live pilot.

Before and after restart, the check inspects the selected container's Docker settings and reads the server process status from Linux. It requires a loopback-only port mapping, read-only root, one writable data volume, restricted temporary storage, resource caps, UID 10001, no effective, permitted or bounding capabilities, no privilege escalation and an active seccomp filter. It compares installed Python distribution names and versions with the pinned runtime requirements. Both stages share a patched Ubuntu 24.04 base with distribution-maintained Python 3.12. Only the builder installs the environment creation tools. It installs hash-locked wheels, checks dependencies and uninstalls pip before copying the virtual environment into the runtime. CI refuses an importable pip module, installer command, seed wheel or additional distribution. The underlying base layers and build environment still need separate review.

A restart must change the start time while keeping the container, image and volume identities stable. Only after the HTTP lifecycle succeeds does the job print a `Coordinator evidence` record with the pinned base reference, local image ID, runtime lock hash, package count, installer absence and restart result. Container and volume names, environment variables and host mount paths stay out of that record.

Record the job URL and source commit with the evidence. The local image ID identifies the CI build. A production release still requires a registry digest, operating-system and image vulnerability scans, review of findings and repeat qualification on the selected host. Package version matching cannot prove file integrity or absence of vulnerabilities. The coordinator check provides no worker isolation guarantee.
