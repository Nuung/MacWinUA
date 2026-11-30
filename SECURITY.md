# Security policy

## Supported versions

Security fixes are released for the 1.0 series only.

| Version | Security fixes |
|---|---|
| `1.0.x` | Supported |
| `< 1.0` | Not supported. No fixes will be released. |

On Python 3.10, pip picks 0.5.250826. The 0.5 series gets no more releases, including security fixes. To get security fixes, upgrade to Python 3.11 or later and move to 1.0 (see "Migrating from 0.5 to 1.0" in the README).

## Reporting a vulnerability

Do not report vulnerabilities in public issues or PRs. Report them privately: on the repository's Security tab, click "Report a vulnerability" (<https://github.com/Nuung/MacWinUA/security/advisories/new>). Only the repository maintainers can see the report.

Useful details to include:

- The affected version and Python version
- Steps to reproduce (a short code sample if possible)
- The impact you expect

Follow-up discussion happens in the private thread of the report. If the maintainers decide to fix the issue, they release a fixed version, then publish the security advisory and record the fix in the changelog (`CHANGELOG.md`).
