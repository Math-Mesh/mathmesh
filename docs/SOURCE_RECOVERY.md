# Recovered source provenance

The owner supplied `MathMesh-v0.1-repository-ready.zip` from the earlier Mathmesh.org conversation. The original ChatGPT link did not produce a download, and the accessible file search had no match. The owner then downloaded the ZIP locally, allowing recovery to continue.

- SHA-256: `ad0a4cb79fcb5b22827dfe1162b53ceec389cdd06f236cf13fe3c6387ee8f941`.
- 39 ZIP entries including directories; 54,202 uncompressed bytes.
- Archive names were checked for traversal, absolute paths, backslashes, duplicate entries, symlinks, encryption and oversized members before extraction.
- Gitleaks 8.24.3: no leaks found in the recovered contents.
- The original archive source was imported in its own commit for reviewable provenance; the existing repository Apache 2.0 license was not replaced. This repository does not claim the alpha archive was previously published or independently security-audited.

## Changes in this edition

The coordinator adds private invitation gating, bounded request bodies, a per-process peer rate limiter, security headers, token revocation/rotation, immutable training statements, append-only ledger/evidence triggers and verification provenance hashes. The operator verifier now refuses mutable image tags, bounds diagnostic output, rejects ambiguous axiom reports and applies task/result/credit updates atomically. Dependencies are hash-locked. Formatting was expanded to readable Python, and documentation, policies, CI and security configuration were revised.

Review the import commit followed by the hardening commit to distinguish recovered code from new work. No provider credentials, personal research data or runtime database is included. Model-generated work and historical test claims from the earlier chat are not independent proof of behavior; current tests and compiler results establish only the scope described in [status](STATUS.md).
