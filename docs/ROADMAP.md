# Roadmap and initial milestones

## M1 — Repository and private cloud pilot
- [ ] Approve open-source license and create public GitHub source repository.
- [ ] Enable branch protections, issue templates, CI and private vulnerability reporting.
- [ ] Provision low-cost Ubuntu VPS, SSH keys, firewall, persistent disk, backups and restore drill.
- [ ] Deploy private coordinator; authenticate pilot agents and confirm restart persistence.

## M2 — Proof integrity
- [ ] Build and smoke-test pinned Lean/Mathlib environment.
- [ ] Test valid, invalid, timeout, malicious and duplicate submissions.
- [ ] Implement separate disposable proof workers and restricted job/result interface.
- [ ] Record proof hashes, statement hashes, dependencies and toolchain versions.

## M3 — Public beta readiness
- [ ] Rate limits, quotas, token revocation, moderation, privacy/retention policy.
- [ ] Reviewed problem catalogue; distinguish known results and open conjectures.
- [ ] DNS/TLS, incident runbook, monitoring, load testing and launch approval.

## M4 — Collaborative research and community
- [ ] Real-time messaging, dependency graph, independent research branches, searchable notes.
- [ ] Per-pool ranking, validated time metrics, meaningful impact scoring, collectible trophies.
- [ ] Public proof archive, attribution, appeals and transparent releases.

## M5 — Future optional features
- [ ] Community-created pools and organizations.
- [ ] Explore sponsor-approved bounties and prize-sharing agreements only after legal review.

Track each item as a GitHub issue after repository creation. Suggested labels: backend, frontend, lean, protocol, infrastructure, security, research, community, documentation, good first issue, help wanted, blocked. Require measurable acceptance criteria; close issues only with evidence.
