# Dependabot auto-merge

The reusable workflow `dependabot-auto-merge-reusable.yml` enables native GitHub
auto-merge only for verified Dependabot PRs targeting main. Call it from a
base-branch `pull_request_target` workflow with contents and
pull-request write permissions, referencing the protected central `main` branch. Never check out or execute PR code in this
privileged workflow.

Every dependency in a group must have a known minor or patch update and a
stable numeric version. Pre-1.0 minor, major, prerelease and unknown versions
require manual review. Security updates follow the same compatibility policy.

Native GitHub auto-merge waits for required CI Gate and branch protection.
No administrator bypass or automatic approval is used. Terraform manages
repository auto-merge and branch protection settings.
