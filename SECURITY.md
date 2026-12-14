# Security policy

## Reporting a vulnerability

Please do not open a public issue for security problems.

Report vulnerabilities privately through GitHub: open the repository's **Security** tab and choose
**Report a vulnerability** (GitHub private vulnerability reporting / security advisories). Include:

- the affected version or commit;
- steps to reproduce or a proof of concept;
- the impact you expect (data exposure, privilege escalation, denial of service, …).

We aim to acknowledge a report within 7 days and to agree on a disclosure date with you once a fix is ready.
Credit is given in the advisory unless you ask otherwise.

## Scope

In scope: the backend (`src/bulat`), the web app (`web/`), the installer and Compose files, and the documented
default configuration.

Out of scope: vulnerabilities in third-party dependencies that are already public (please report them upstream;
a note to us is still welcome if Bulat is affected in a specific way), and findings that require an already
compromised server or administrator access.

## Supported versions

Bulat is pre-1.0. Security fixes are made on the `main` branch only.
