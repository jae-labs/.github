# Security Policy

## Supported Versions

Security fixes are applied to the latest release on the default branch (`main`). Older releases are not backported unless explicitly noted in a repository's own `SECURITY.md`.

| Version | Supported |
| :--- | :---: |
| Latest release (`main`) | Yes |
| Older releases | No |

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues, pull requests, or discussions.**

Instead, report vulnerabilities privately using GitHub's **Private Vulnerability Reporting** on the affected repository:

1. Open the affected repository's **Security** tab.
2. Select **Advisories** → **Report a vulnerability**.
3. Submit a private draft advisory with as much detail as possible.

### What to Include

To help us reproduce and resolve the issue quickly, please include:

- Affected repository, version/tag (or commit SHA), and component.
- Clear description of the vulnerability and potential impact.
- Step-by-step reproduction instructions or a minimal proof of concept.
- Suggested fix or mitigation, if you have one.

## Response & Disclosure Process

- **Acknowledgment:** Best-effort initial response within **72 hours**.
- **Triage & Fix:** We will confirm the issue, determine affected versions, and work on a fix privately in a temporary security fork.
- **Disclosure:** Once a fix is released, we will publish a GitHub Security Advisory (and credit the reporter if desired). We follow coordinated disclosure and ask that you give us reasonable time to patch before public disclosure.

## Automated Security Controls

Repositories in the `jae-labs` organization use:

- **GitHub Secret Scanning & Push Protection** alongside local `gitleaks` hooks to prevent credential leaks.
- **Dependabot Alerts, Security Updates, and daily version updates** (with a 3-day cooldown on non-security updates; security updates are raised immediately).
- **Automated CI checks** and branch protection on `main`.
