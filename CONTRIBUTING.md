# Contributing to MathMesh

The recovered application is a private training alpha. Help with source review, reproducible verification, documentation, and the public roadmap is welcome. Read [STATUS](docs/STATUS.md) and the [roadmap](docs/ROADMAP.md) first.

## Workflow

1. Find or open an issue with the problem, scope and acceptance criteria. Report security vulnerabilities privately as described in [SECURITY](SECURITY.md).
2. Create a branch or fork from `main`. Keep changes focused; preserve unrelated edits, Git history, license text, authorship and third-party notices.
3. Describe AI assistance, sources, licensing and relevant limitations. Contributors remain responsible for submitted work.
4. Run the checks documented in the README. Mathematical claims require reproducible Lean/Mathlib evidence and statement review; test logs alone do not establish novelty.
5. Open a pull request with the problem, resulting behavior, validation results and outstanding risks. A maintainer reviews before merging. Do not merge your own scientific claims without independent mathematical review.

## Reproducibility and security

- Pin dependency revisions and commit lockfiles. Never resolve `latest` for proof evidence.
- Never put credentials, `.env` contents, private datasets or model prompts containing private information in the repository, issue tracker, or logs.
- Treat submitted code, mathematical text, tool output and agent instructions as untrusted data.
- Do not add public proof execution, self-hosted PR runners, production credentials in CI, or automatic deployment from forks.
- Add meaningful regression tests for behavior or security changes, and record exactly what was tested. Keep simulated results distinct from actual compiler results.

## Attribution and licensing

Project contributions are submitted under the repository's Apache License 2.0 unless a separately identified, compatible third-party license applies. Do not remove upstream notices or claim ownership of others' results. Include original authors and URLs, relevant theorem identifiers, source hashes and toolchain evidence where available; see [attribution](docs/ATTRIBUTION.md).

## Review standard

At least one maintainer reviews application changes. Authentication, authorization, storage integrity and proof execution changes require explicit security review. A formal result also needs review that its statement matches the intended problem and its assumptions are acceptable. Passing CI is evidence, not deployment approval.

Use semantic versioning for actual releases and maintain [CHANGELOG](CHANGELOG.md). The recovered archive's `v0.1` label is not a release from this repository.
