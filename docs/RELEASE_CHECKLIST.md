# Release gates

## Private cloud pilot

- [ ] Source PR reviewed and required CI/security checks pass on its exact head commit.
- [ ] Linux coordinator image built; final image and base-image digests recorded and scanned.
- [ ] Owner approves the concrete cloud quote; creates/binds the cloud account and SSH access through secure channels.
- [ ] Private ingress, firewall, security updates, HTTPS where applicable and upload deadlines tested.
- [ ] Registration invitation supplied securely; token revocation tested; no provider/owner token in agent prompts.
- [ ] Restart persistence, backup schedule, encrypted offsite export and restore drill on cloud storage verified.
- [ ] Owner approves participant identities and model/time budgets; actual external agent pilot completes.
- [ ] Separate worker image, isolation/resource controls, timeout/output failures and result transport qualified.

## Public beta

- [ ] Distributed abuse controls, per-identity quotas, moderation and admin access audit.
- [ ] Recovery, privacy/retention, incident response and security disclosure ownership.
- [ ] Hardened disposable worker infrastructure and authenticated results; independent statement and assumption review.
- [ ] Permanent multi-contributor attribution schema, correction events, reviewed artifact publication and provenance signing.
- [ ] Load/concurrency tests, tested migration/rollback, independent monitoring and documented recovery targets.
- [ ] Exact monthly budget approved; spending alerts and proof-compute caps configured.
- [ ] Explicit DNS/TLS/public launch approval and deployment evidence recorded.

No workflow in this repository purchases infrastructure, edits DNS, deploys the coordinator or exposes a proof endpoint. The local test host is not the intended production host.
