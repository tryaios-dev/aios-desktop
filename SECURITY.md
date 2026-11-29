# Security

## Reporting a vulnerability

Please report security problems privately, not in a public issue or pull request.

Use **Security → Report a vulnerability** on this repository
(https://github.com/tryaios-dev/aios-windows/security/advisories/new). The report goes to the
security reviewers (`@tryaios-dev/security-reviewers`), who aim to reply within 2 working days.

Include:

- the AIOS version and Windows build,
- what an attacker can do, and the steps to reproduce it.

Do not include conversation content, documents, keys or recovery keys, even your own. If a log or
support bundle helps, say so and we will ask for it.

## What to expect

We confirm the report, agree a fix and a disclosure date with you, and credit you in the advisory
unless you prefer not to be named.

## Scope

The MVP (Phase 1a) uses application-level controls only. It does not claim protection against other
software running as the same Windows user, and it records project classifications without enforcing
them (see the Developer Brief, section 1). Reports in those areas are still welcome, but they are
known limits of this phase, not vulnerabilities.
