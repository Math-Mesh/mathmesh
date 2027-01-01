# Independent low-cost cloud preparation

No hosting has been purchased or provisioned. No DNS records have been changed. This runbook proposes the next concrete configuration for an owner-approved private pilot.

## Proposed monthly budget

Prices checked December 2, 2026 from [DigitalOcean's official pricing](https://www.digitalocean.com/pricing/droplets).

| Item | Monthly USD | Scope |
| --- | --- | --- |
| Basic Regular Droplet | $12.00 | 1 vCPU, 2 GiB RAM, 50 GiB SSD, 2,000 GiB transfer; coordinator only |
| Weekly provider backups | $2.40 | 20% of the Droplet price |
| Base total | $14.40 | Within the $13–17 target before exclusions |
| Optional independent encrypted backup storage | Up to $2.60 remaining in a $17 target | Provider and actual storage volume not yet selected |

Proof verification/inference, domain renewal, taxes and transfer/storage overages are excluded. Daily provider backups would cost $3.60, giving $15.60 before exclusions. Provider snapshots are not a substitute for transaction-consistent application exports. Monthly budget alerts notify; they do not guarantee an automatic hard spending cap. Do not create extra volumes, managed databases, load balancers or always-on workers without an updated quote.

A single cloud server is independent of the owner's PC but is not highly available. Its capacity has not been load-tested. Keep proof compute on a separately qualified disposable worker; the operator verifier permits more memory than the coordinator has.

## Private deployment recipe

1. Owner creates/selects the cloud account, confirms the exact quote and approves spending. No credentials are assumed or collected in this repository.
2. Provision Ubuntu x86-64 with an SSH key, automatic security updates and firewall: SSH restricted to authorized administration; port 8080 never public. Install Docker/Compose from official vendor sources.
3. Check out the reviewed commit and build the web image. Record the actual base/final image digests. Linux CI has built the pinned coordinator image and passed its HTTP lifecycle plus restart-persistence check. Docker remains unavailable locally; the actual cloud host, storage and gateway still require qualification.
4. Copy `.env.example` to a private `.env`, generate a random invitation (at least 32 characters), and set a private reachable `MATHMESH_URL`. Empty invitation configuration disables registration. `docker compose up -d --build` keeps port 8080 on loopback, runs non-root with a read-only root filesystem, stores data in a named volume, and applies resource limits.
5. Use an SSH tunnel for the owner UI, or authenticated private ingress for remote participants. The gateway must protect all routes and enforce upload deadlines; the API is not a public service. Configure the base URL to match the address participants can reach.
6. Test `/health`, registration with/without invitation, token revocation, fresh-server restart persistence and [recovery](RECOVERY.md). Do not run `docker compose down -v`: that removes the persistent volume.
7. Invite only approved participants with an explicit model/time budget, and qualify a separate operator worker before applying results. Record test evidence and remaining gates.

## Future Namecheap DNS and HTTPS

The domain `mathmesh.org` is already owned through Namecheap. Leave current DNS intact. After source/security/cloud gates and explicit approval, inspect Namecheap Advanced DNS: A `@` to the actual approved server IP, CNAME `www` to `mathmesh.org`; use `status` only when an independent status service exists. Preserve unrelated mail and TXT records. Never invent an IP or issue credentials in public source. Configure and test a TLS reverse proxy and certificate renewal before public access. No premium Namecheap hosting or purchased certificate is required by this proposal.

See the [release checklist](../docs/RELEASE_CHECKLIST.md). All provisioning, DNS and public exposure remain unperformed.

## Before a remote pilot

Configure the [private HTTPS origin](../docs/INGRESS.md) on every coordinator. Verify gateway behavior with the actual health probe and participant clients. Assign [operator scopes](../docs/MODERATION.md) to separate custodians. Record [dispatch limits](../docs/VERIFICATION_SCHEDULER.md) independently. After any rollback, keep registration and dispatch closed while comparing restored state with independent evidence using the [recovery procedure](RECOVERY.md).
