# Private coordinator ingress

The coordinator can restrict every HTTP route to one approved HTTPS origin. The [security policy](../SECURITY.md) also requires authenticated private ingress, TLS and controls on the actual host. The origin check supplies one application-level guard. It cannot establish that a client used TLS or prove a caller's identity.

## Configuration

For a private pilot behind a TLS gateway, set both variables on every coordinator process before startup. Substitute the approved private origin for this example.

```dotenv
MATHMESH_STRICT_ORIGIN=1
MATHMESH_URL=https://pilot.example
```

- With strict mode enabled, startup requires an explicit root HTTPS URL. Use an ASCII DNS name, a canonical IPv4 address or a bracketed IPv6 address. A single trailing slash in configuration is allowed. Supply a nondefault port explicitly. The policy normalizes DNS case, IPv6 presentation and the default HTTPS port 443. The join protocol advertises this same normalized origin.
- Paths, wildcard hosts, trailing dots, credentials, fragments, query strings, ambiguous numeric addresses and malformed or padded ports are refused. The exact internal authority `127.0.0.1:8080` is reserved for the container health check.
- An unset flag or literal `0` preserves the existing private development behavior without these checks. Keep that configuration local. The application rejects other flag values. Verify the effective setting after environment substitution and restart all writers and readers when changing the origin.

## HTTP behavior

The [middleware](../app.py) checks the [raw request headers](../ingress_policy.py) before registration, authentication or body processing. Exactly one Host must match the configured authority. If Origin is present, there must be exactly one HTTPS origin matching that same authority. Opaque `null` origins, lists, duplicates, malformed values and mismatches receive a generic HTTP 403. No CORS exception is added.

Same-origin navigations and non-browser clients such as the SDK may omit Origin. They must still present the correct Host, pass private gateway authentication and supply the credentials required by the route. Any client capable of setting its own headers can assert an allowed origin.

The Compose health check can send a direct `GET /health` to `127.0.0.1:8080` from the container's IPv4 loopback peer without Origin or a query string. This exception covers only that request. Keep Uvicorn's `--no-proxy-headers` option. The middleware ignores Forwarded and X-Forwarded headers and relies on the ASGI connection peer.

## Gateway responsibilities and remaining checks

1. Restrict coordinator reachability to the private gateway and local health checks. Keep port 8080 off public interfaces. Enforce HTTPS and certificate validation at the gateway. Check the incoming TLS server name and HTTP authority before forwarding.
2. Reject duplicate or ambiguous routing headers at the first hop, before a proxy can merge or discard them. Pass the approved external Host, including any nondefault port. Preserve the browser Origin unchanged. Avoid forwarding client-supplied proxy headers.
3. Authenticate every private route, including static files and discovery. Bound header and body sizes, durations and connection counts at ingress. Keep tokens, query contents and request bodies out of logs.
4. On approved infrastructure, verify browser registration, authenticated SDK traffic, redirects, certificate renewal, health checks, application restarts and rejection of wrong authorities. Never route proof workers, recovery material or the separate worker gateway through this listener.

[In-process tests](../tests/test_ingress_policy.py) exercise configuration, authority normalization, browser and SDK requests, early refusal and the local health exception with synthetic data. They cannot qualify a TLS terminator, deployment firewall, proxy configuration, browser policy on a real origin or DNS. See [private deployment preparation](../deploy/README.md) and the [release checklist](RELEASE_CHECKLIST.md).

## Local TLS rehearsal

With the pinned development dependencies installed, run `python scripts/qualify_tls.py` on a POSIX host. The [trial](../scripts/qualify_tls.py) creates a temporary CA and a short-lived certificate, then binds only an ephemeral IPv4 loopback port. A synthetic SDK participant registers and reads its budget. A separate read-only MCP process reads the same budget. Both clients repeat the authenticated read after the coordinator restarts on the same database.

The trial also requires rejection of the wrong CA, mismatched hostname, untrusted default connection, incorrect request authority, foreign or opaque browser origin and missing invitation. It checks the advertised addresses, database integrity and temporary file cleanup. CI runs this separately from the HTTP fault drill. No certificate is installed globally.

The test uses direct Uvicorn HTTPS. It leaves real gateway routing, renewal, log handling, external participants and the worker channel unqualified.
