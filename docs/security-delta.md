# Pull request security gate

This check compares the base commit and the proposed merge result, not the
number of lines changed. It fails on new policy-level occurrences: HIGH or
CRITICAL secrets, dependency vulnerabilities and infrastructure findings,
and HIGH Bandit findings of medium confidence or higher where Bandit is
enabled. A newly detected vulnerability whose Trivy ID matches CISA KEV also
fails regardless of severity. Existing occurrences do not fail a PR.

The workflow checks out the two Git objects with read-only permissions. It
does not run scanned code, package installs from the scanned project, or
builds. Both sides use one Trivy database and one KEV snapshot. Raw reports
and scanner logs are kept out of artifacts and annotations. Public summaries
only show counts by category. A scanner failure or invalid report is not a
pass. Re-run transient infrastructure failures rather than bypassing CI.

## What this covers

- Trivy scans checked-in source for exposed credentials, recognized
  dependency manifests and lockfiles, and supported infrastructure files.
  Trivy rule coverage and supported lockfiles vary. A zero delta is not a
  zero-vulnerability attestation.
- Opt in to scoped Bandit scanning in the three Home Assistant integrations.
- Existing CodeQL, Dependency Review, zizmor, and ecosystem-specific checks
  continue to run. This does not replace them or Repo Sentinel's scheduled
  OSV, Semgrep, Hadolint, or published-image scans. It also does not replace
  native push protection, secret history scanning, or deployed-image
  inventory.
- This is an occurrence-based comparison; moving an affected file to a new
  path can require review. KEV matching does not resolve vulnerability aliases
  that Trivy has not returned as a matching CVE.

## Rollout

1. Verify the policy tests and the real clean scan in the central pilot on
   GitHub Actions. Retain the existing advisory workflow for post-merge
   scans and for comparison during rollout.
2. Adopt the reusable workflow at a reviewed commit SHA in each repository,
   with no pull request path filters. Validate the stable check name and a
   fresh result in each repository before configuring required checks.
3. Add the check to protected default branches through the Terraform-managed
   GitHub settings; do not replace the existing Repository checks context or
   change merge bypasses. A failed job is not a merge block until protection
   requires it. Prefer an organization-required workflow where supported;
   otherwise review repository workflow changes as security-sensitive and
   recognize that a named status context alone is not workflow immutability.
