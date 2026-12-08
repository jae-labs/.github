# AGENTS.md

## Overview

Central GitHub organization repository for `jae-labs` (`profile/`, `CODEOWNERS`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, shared workflows, composite actions, and policy tests).

## Philosophy

1. **One place to update:** Consumer repos stay thin and declarative; shared CI/CD, security, auditing, and telemetry live here and are called at `@main`.
2. **Ecosystem-first CI, `Makefile` for repo-unique logic:** Shared `reusable-ci-<ecosystem>.yml` workflows handle toolchain setup, caching, security gating, and `CI Gate`. Repo-specific build/test commands live in each repo's `Makefile` (`make ci`).
3. **Zero inline telemetry boilerplate:** `reusable-ops-telemetry.yml` runs on `workflow_run: completed` (no PR code checkout) and publishes both workflow SLO events (`ci.signal=workflow`) and per-job diagnostic root spans (`ci.signal=job`, via GitHub Actions Jobs API) to Honeycomb (`gha-builds`) in one batch call.
4. **Fail-closed & least-privilege:** Top-level `permissions: {}`, scoped per-job permissions, SHA-pinned third-party actions with `# ratchet:` annotations, and a permissionless `CI Gate` using `ci-gate-results@main`.

## Workflow Naming Convention

| Prefix | Scope | Examples |
| :--- | :--- | :--- |
| *(none)* | Runs on `jae-labs/.github` itself | `ci.yml`, `ci-telemetry.yml`, `dependabot-auto-merge.yml`, `license-report.yml`, `security-advisory.yml`, `link-checks.yml` |
| `reusable-ci-*.yml` | Org-wide ecosystem CI & security | `reusable-ci-baseline.yml`, `reusable-ci-python.yml`, `reusable-ci-node.yml`, `reusable-ci-go.yml`, `reusable-ci-hacs.yml`, `reusable-ci-terraform.yml`, `reusable-ci-homebrew.yml`, `reusable-ci-security.yml` |
| `reusable-cd-*.yml` | Org-wide ecosystem CD | `reusable-cd-hacs-release.yml` |
| `reusable-ops-*.yml` | Org-wide governance, auditing & telemetry | `reusable-ops-telemetry.yml`, `reusable-ops-dependabot-automerge.yml`, `reusable-ops-dependency-review.yml`, `reusable-ops-license-report.yml`, `reusable-ops-security-advisory.yml`, `reusable-ops-security-delta.yml`, `reusable-ops-workflow-audit.yml`, `reusable-ops-link-checks.yml` |
| `repo-<repo>-*.yml` | Repo-specific workflows hosted centrally | `repo-pages-deploy.yml`, `repo-tools-deploy.yml`, `repo-jobpulse-coverage.yml`, `repo-template-release.yml`, `repo-sentinel-scan.yml`, `repo-flashcards-release-build.yml`, `repo-flashcards-release-attest.yml`, `repo-terraform-apply.yml`, `repo-terraform-honeycomb-plan.yml`, `repo-terraform-honeycomb-diagnose.yml` |

## Shared Composite Actions (`.github/actions/`)

Only create a composite action when logic is shared across multiple workflows or needs to run without checking out `jae-labs/.github` in callers:

- `ci-gate-results` — Fail-closed evaluator for `CI Gate` `needs` maps.
- `codeql-delta` — PR vs base CodeQL comparison.
- `stable-releases` — Blocks newly introduced prerelease dependencies.
- `link-checks` — Runs pinned `lychee` + `.github/scripts/check-links.py`.
- `publish-telemetry` — Runs `.github/scripts/publish-telemetry.py` with `actions: read` only.

## Honeycomb Telemetry Contract (`gha-builds`)

Managed in `jae-labs/terraform/honeycomb/` (3 boards, 2 SLOs). Do not rename or drop these fields without updating Terraform:

- **Workflow SLOs (`CI Success`, `CI Speed` ≤ 10m) & `CI Reliability` board:** `ci.signal="workflow"`, `ci.workflow.result` (`success`|`failure`|`timed_out`), `ci.workflow.elapsed_ms` (integer ≥ 0), `ci.workflow.name="CI"`.
- **`GHA Buildevents` & `CI job diagnostics` boards:** root spans (`trace.parent_id` absent), `ci.signal="job"`, `job.status`, `duration_ms` (> 0), `github.repository`, `github.workflow`, `github.job`, `branch` (`refs/heads/<branch>`), `runner.os` (`Linux`|`macOS`|`Windows`).

## CRUD Guidelines

- **Onboard a new consumer repo:** Copy the 5 canonical workflow files (`ci.yml`, `ci-telemetry.yml`, `dependabot-auto-merge.yml`, `license-report.yml`, `security-advisory.yml`), call the matching `reusable-ci-<ecosystem>.yml@main`, set `concurrency.cancel-in-progress: ${{ github.event_name == 'pull_request' }}`, and put repo-unique checks in `Makefile` (`ci` target).
- **Create a workflow here:** Choose the right prefix (`reusable-{ci,cd,ops}-*.yml` if shared across repos, `repo-<name>-*.yml` if single-repo). Include `timeout-minutes` on every runnable job, `permissions:` explicitly, `# ratchet:` comments on every SHA-pinned third-party action, and `--retry 3` on network downloads.
- **Update a workflow here:** Changes to `@main` take effect immediately for all callers. Keep backwards compatibility or migrate callers in a 2-wave PR sequence (add new → migrate callers → delete old).
- **Delete a workflow here:** Search the org (`gh search code`) to confirm zero callers before removing.

## Local Validation Commands

```bash
actionlint -ignore '^unexpected key "queue" for "concurrency" section\. expected one of "cancel-in-progress", "group"$'
ruby tests/test_workflow_contracts.rb
ruby tests/test_terraform_state_diagnosis.rb
node --test .github/actions/ci-gate-results/check-results.test.mjs .github/actions/codeql-delta/compare-codeql.test.mjs
python3 -m unittest discover -s tests -v
```

## Constraints

- Do not add secrets, private emails, or repo-specific implementation details to org-level community health files.
- Ask before changing `SECURITY.md`, `CODEOWNERS`, or license terms.
- All changes must go through a PR with passing CI checks; merge only after `CI Gate` passes.
