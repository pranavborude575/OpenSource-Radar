# Security policy

## Reporting a vulnerability

Please do not open a public issue containing vulnerability details, private user
data, tokens, passwords or exploit payloads.

Use [GitHub private vulnerability reporting](https://github.com/pranavborude575/OpenSource-Radar/security/advisories/new)
when it is available on this repository. If it is not available, request a private
reporting channel from the maintainer without posting sensitive details publicly.
Include the affected component, commit/version, impact, safe reproduction steps
using synthetic data, and any proposed mitigation.

Only test systems you own or are explicitly authorized to test. Do not attempt
to access another user's GitHub data, account or deployment.

## Deployment precautions

- Set a strong, unique `SESSION_SECRET` on production HTTPS deployments.
- Store all OAuth, email, database, GitHub and AI credentials server-side; never
  put them in a `VITE_*` frontend variable or a Git commit.
- Use your own OAuth apps, database and backend URL when self-hosting.
- Report or revoke exposed keys through their provider promptly and review
  affected sessions. Keep production dependencies up to date.
- Review the [README](README.md) for supported configuration and existing
  application safeguards.

This project is provided without a security-response-time guarantee.
