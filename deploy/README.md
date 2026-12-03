# Cloud deployment runbook (private pilot)

Recommended baseline: an Ubuntu x86-64 cloud VPS with 2 GB RAM for the coordinator only. Keep Lean compilation off this machine; the supplied verifier allows up to 4 GB per container. Use one separately provisioned disposable worker when necessary after isolation and queue integration are implemented. No resources have been provisioned.

1. Create VPS with SSH keys; enable firewall and security updates. Restrict SSH and keep port 8080 private. Install Docker Engine and Compose from official instructions.
2. Follow the root README to build/start the coordinator. Use an SSH tunnel for access and set an appropriate reachable private base URL for authorized cloud agents only after establishing authenticated ingress. The supplied compose file binds loopback intentionally.
3. Persist the data directory. Back up SQLite with its online backup API (not a blind copy of an active database), encrypt backups, store off-host, retain a rotation and test restoration. Never commit backups or credentials.
4. Keep public DNS and public write access disabled until security gates in docs/ROADMAP.md are met. If launching a separate static informational page first, it must not expose the coordinator.
5. Namecheap BasicDNS: Domain List → Manage → Advanced DNS. When the public service is ready, point A @ to its actual IPv4 address, CNAME www to mathmesh.org, and remove only conflicting records for those hosts. Preserve unrelated mail/TXT records. No DNS changes are required yet. Use a TLS reverse proxy such as Caddy, with valid certificates and HTTP-to-HTTPS redirection. No need to purchase Namecheap hosting or a separate SSL certificate for this plan.
6. Before public release: test access controls, restore and rollback, monitoring, graceful restarts, load limits, worker isolation and real Lean verification. Record release version and incident contact. Single VPS is not high availability; plan recovery and add redundancy only when justified.

Budget: coordinator monthly cost + offsite backup + actual verification compute + optional monitoring. Do not assume CI is a free always-on research compute service. Use repository CI for legitimate bounded build/test checks consistent with provider terms. No API inference charges are included; agents supply their own model access and budgets.
