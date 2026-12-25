# Contributing to OpenSource Radar

Thank you for helping improve Radar! Bug fixes, features, documentation, tests,
performance, accessibility and security-related improvements are welcome.

## Getting started

1. Look for an existing issue or pull request before opening a new one. Discuss
   substantial changes in an issue first; avoid duplicate work.
2. Fork the repository, clone your fork, and create a focused branch from the
   current `main`.
3. Follow the [local setup instructions](README.md#local-setup). Use your own
   OAuth applications, test accounts and optional service credentials. Never
   submit credentials, local database files, private repository contents,
   personal data or generated build artifacts.
4. Make the smallest useful change, including regression tests where appropriate.
   Run backend tests and the frontend test/build commands in the README.
5. Open a pull request with a clear description, linked issue where applicable,
   exact validation commands, and any limitations or untested cases.

## Contribution and AI safeguards

- Radar is a contribution copilot, not a bulk pull-request bot. Preserve manual,
  explicit approval before opening GitHub Compare URLs.
- Preserve public-repository visibility checks, read-only GitHub OAuth scopes,
  authentication and CSRF enforcement; do not execute downloaded repository code.
- Respect each target repository's contribution and AI policies, maintainer
  guidance, assignments and concurrent work; never use Radar to send spam.
- AI-assisted changes are welcome when disclosed, verifiable and reviewed by
  the contributor. Do not present generated material as human-written or claim
  tests were run when they were not.
- Use mocks and synthetic fixtures in tests. Do not call the live Radar service
  or another person's GitHub account for integration testing without permission.
- Report suspected vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

By contributing, you agree that your original contribution is provided under
the [MIT License](LICENSE). Third-party material keeps its original license
and associated notices.
