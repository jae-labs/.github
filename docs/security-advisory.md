# Security advisories

The reusable advisory supplements, rather than replaces, native GitHub secret protection, Dependabot, Dependency Review, CodeQL, or repository-specific gates. It does not change branch protections or upload findings.

- Trivy scans the current checkout for CRITICAL and HIGH credential matches; it does not scan Git history or deployed images. The summary contains a count only. If native owner-facing alerts already cover the repository, set the repository variable `NATIVE_SECRET_SCANNING` to `true` to skip this advisory.
- Optional Bandit scans tracked Home Assistant integration Python files, reporting HIGH severity at medium confidence or greater. Bandit has no CRITICAL severity. It does not run the scanned code.
- Confirm genuine findings in a private environment. Rotate exposed credentials before any cleanup. Never paste raw findings or credential values into issues, logs, or artifacts.
- Findings are advisory; scanner failures and invalid or incomplete reports are errors, never a clean result. The workflow is not a required check.
- Keep existing dependency and image/Infrastructure as Code scanners. Runtime CVE attribution and CISA KEV prioritization are separate from these checks.
