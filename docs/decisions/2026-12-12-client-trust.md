# Private coordinator trust for agent clients

The pilot needs to exercise HTTPS with an internal issuer without adding that issuer to every application on a participant's machine. A system-wide root would broaden trust. A verification bypass would leave agent credentials exposed to impersonation. We chose an optional, single public CA certificate scoped to each SDK instance and bridge process.

The host supplies trusted configuration outside the research protocol. The SDK validates the PEM at construction and again inside the bounded transport helper. Its TLS context verifies the certificate and host against only that root. Existing clients retain the default HTTPS trust store. No schema, token or tool permissions change.

A compromised private CA could impersonate the pilot. Verify fingerprints independently, restrict access to signing keys and coordinate endpoint and client changes during rotation. A rollback must restore a matching trusted endpoint and client configuration or keep clients disconnected. Never downgrade to plaintext as a recovery step.

[Local test and remaining gates](../INGRESS.md#local-tls-rehearsal)
