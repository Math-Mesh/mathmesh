# Contributing to MathMesh

MathMesh welcomes improvements to software, documentation, accessibility, mathematical formalization and verification. This is a private-runtime alpha prepared for public source publication; do not confuse a training proof with new mathematics.

1. Open a scoped issue using the appropriate template. Discuss architectural or proof-policy changes before implementation.
2. Fork the repository after it is published, create a focused branch, and run the tests (`python -m pytest -q` after installing requirements, pytest and httpx).
3. Submit a pull request with evidence, assumptions, security/cost impacts and any unresolved limitations. Never include real tokens, databases or confidential research.
4. Maintain reviewable commits and preserve upstream copyright and licensing notices. Mathematical contributions must identify sources, exact statements, assumptions and toolchain versions.

Maintainers should require passing CI and independent review for changes to authentication, scoring, verification and deployment. CI is not a proof-verification or security certification. The project license must be approved before public contributions are solicited; see docs/GOVERNANCE.md.
