# AGENTS.md

## Overview

Central GitHub organization repository for `jae-labs`. This repository hosts org-wide community health and governance files (`profile/`, `CODEOWNERS`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`), shared reusable workflows, centrally hosted repo workflows, composite actions, and policy tests.

## Engineering Principles

Every repository and workflow in `jae-labs` follows six core principles:

- **Reusability**: One place to update. Shared CI/CD, security, auditing, governance, and telemetry live in `jae-labs/.github` and are called at `@main`; consumer repos stay thin and declarative.
- **Predictability**: Pin toolchains, lockfiles, and third-party action commit SHAs. Workflows fail closed on missing checks or ambiguous inputs.
- **Consistency**: Standardize repo layout, `README.md` structure, `Makefile` (`make ci`), `lefthook.yml`, `.gitignore`, `CODEOWNERS` (`* @jae-labs/maintainers`), `.markdownlint-cli2.yaml`, and daily grouped `dependabot.yml`.
- **Idempotency**: Scripts, hooks, builds, and CI jobs must produce the same result when re-run without unintended side effects.
- **Correctness**: All changes go through pull requests with a passing `CI Gate`; never bypass branch protections.
- **Simplicity**: Avoid unnecessary abstractions, dead code, inline workflow boilerplate, comments in workflow YAML files, and extra `docs/` directories (keep `docs/` only in complex multi-service projects like `jobpulse`).

## Architecture & Conventions

### CI and Security

1. **Ecosystem-first CI, `Makefile` for repo-unique logic**: Shared `reusable-ci-<ecosystem>.yml` workflows handle toolchain setup, caching, path-filtered change detection, security gating, and `CI Gate`. Repo-specific build/lint/test commands live in each repo's `Makefile` (`make ci`).
2. **Zero inline telemetry boilerplate**: `reusable-ops-telemetry.yml` runs on `workflow_run: completed` (no PR code checkout) and publishes workflow SLO events (`ci.signal=workflow`) and per-job diagnostic root spans (`ci.signal=job`) to Honeycomb (`gha-builds`).
3. **Fail-closed & least-privilege**: Use top-level `permissions: {}` and scoped per-job permissions by default. Pin third-party actions to commit SHAs. PR CI runs for drafts and ready PRs on `opened`, `synchronize`, and `reopened`, not when draft status or the PR description changes. The permissionless `CI Gate` uses `ci-gate-results` and rejects failures, cancellations, and unexpected skips of required jobs.
4. **Default security coverage**: Bandit is enabled by default in `reusable-ops-security-advisory.yml` and `reusable-ops-security-delta.yml` (auto-scanning tracked non-test `*.py` files using Python 3.14 and skipping cleanly on non-Python repos).
5. **Secrets**: Never commit credentials. Use the repository's existing Doppler or GitHub Secrets setup.

## Workflow Naming Convention

| Prefix | Scope | Examples |
| :--- | :--- | :--- |
| *(none)* | Runs on `jae-labs/.github` itself | `ci.yml`, `ci-telemetry.yml`, `dependabot-auto-merge.yml`, `license-report.yml`, `security-advisory.yml`, `link-checks.yml` |
| `reusable-ci-*.yml` | Org-wide ecosystem CI & security | `reusable-ci-baseline.yml`, `reusable-ci-python.yml`, `reusable-ci-node.yml`, `reusable-ci-go.yml`, `reusable-ci-hacs.yml`, `reusable-ci-terraform.yml`, `reusable-ci-homebrew.yml`, `reusable-ci-security.yml` |
| `reusable-cd-*.yml` | Org-wide ecosystem CD | `reusable-cd-hacs-release.yml` |
| `reusable-ops-*.yml` | Org-wide governance, auditing & telemetry | `reusable-ops-telemetry.yml`, `reusable-ops-dependabot-automerge.yml`, `reusable-ops-dependency-review.yml`, `reusable-ops-license-report.yml`, `reusable-ops-security-advisory.yml`, `reusable-ops-security-delta.yml`, `reusable-ops-workflow-audit.yml`, `reusable-ops-link-checks.yml`, `reusable-ops-govulncheck.yml` |
| `repo-<repo>-*.yml` | Repo-specific workflows hosted centrally | `repo-pages-deploy.yml`, `repo-tools-deploy.yml`, `repo-jobpulse-coverage.yml`, `repo-template-release.yml`, `repo-sentinel-scan.yml`, `repo-flashcards-release-build.yml`, `repo-flashcards-release-attest.yml`, `repo-terraform-apply.yml`, `repo-terraform-honeycomb-diagnose.yml` |

## Shared Composite Actions (`.github/actions/`)

Only create a composite action when logic is shared across multiple workflows or needs to run without checking out `jae-labs/.github` in callers:

- `ci-gate-results` — Fail-closed evaluator for `CI Gate` `needs` maps.
- `codeql-delta` — PR vs base CodeQL comparison.
- `stable-releases` — Blocks newly introduced prerelease dependencies.
- `link-checks` — Runs pinned `lychee` + `.github/scripts/check_links.py`.
- `publish-telemetry` — Runs `.github/scripts/publish_telemetry.py` with `actions: read` only.

## Standard Consumer Repo Baseline

Every consumer repository in `jae-labs` should maintain:

- **Consistent `README.md`**: Title, CI/license badges, concise overview, quick start, contributing link, agent notes (`AGENTS.md`), and license link.
- **`AGENTS.md`**: Repo-specific layout/commands plus adherence to these org standards.
- **`Makefile`**: Exposes `make ci` for repo-unique lint/test/build checks (where applicable).
- **`lefthook.yml`** (`.lefthook.yml` in `dotfiles`): Pre-commit hooks (`markdownlint-cli2`, `actionlint`, `gitleaks`, plus ecosystem linters). Install locally with `lefthook install`.
- **`.gitignore`**: Tailored to the repo's stack (build artifacts, caches, OS/IDE files, `.env*` with `!.env.example`, AI tooling state).
- **Governance**: `CODEOWNERS` (`* @jae-labs/maintainers`), `.markdownlint-cli2.yaml`, daily grouped `.github/dependabot.yml`, MIT `LICENSE`.
- **5 canonical thin workflows**: `ci.yml`, `ci-telemetry.yml`, `dependabot-auto-merge.yml`, `license-report.yml`, `security-advisory.yml` (all sentence-case `name:`, zero comments).

## Dependencies and Releases

- Use stable versions for new dependency and toolchain changes. Do not expand or remove existing exceptions without approval. Keep the repository's pins and lockfiles consistent.
- Use the repository's existing release workflow and follow its release rules.
- Agents must not enable auto-merge or merge Dependabot PRs without explicit approval. This guidance does not change any configured GitHub automation.

## Honeycomb Telemetry Contract (`gha-builds`)

Managed in `jae-labs/terraform/honeycomb/` (2 boards, 2 SLOs). Do not rename or drop these fields without updating Terraform:

- **Workflow SLOs (`CI Success`, `CI Speed` ≤ 10m) & `CI Reliability` board:** `ci.signal="workflow"`, `ci.workflow.result` (`success`|`failure`|`timed_out`), `ci.workflow.elapsed_ms` (integer ≥ 0), `ci.workflow.name="CI"`.
- **`CI job diagnostics` board:** root spans (`trace.parent_id` absent), `ci.signal="job"`, `job.status`, `duration_ms` (> 0), `github.repository`, `github.workflow`, `github.job`, `branch` (`refs/heads/<branch>`), `runner.os` (`Linux`|`macOS`|`Windows`).

## CRUD Guidelines

- **Onboard a new consumer repo**: Start from `jae-labs/template`, switch `ci.yml` to the matching `reusable-ci-<ecosystem>.yml@main`, set `concurrency.cancel-in-progress: ${{ github.event_name == 'pull_request' }}`, and put repo-unique checks in `Makefile` (`ci` target).
- **Create a workflow here**: Choose the right prefix (`reusable-{ci,cd,ops}-*.yml` if shared, `repo-<name>-*.yml` if single-repo). Include `timeout-minutes` on every runnable job, explicit `permissions:`, SHA-pinned third-party actions, zero comments, and `--retry 3` on network downloads.
- **Update a workflow here**: Changes to `@main` take effect immediately for all callers. Keep backwards compatibility or migrate callers in a 2-wave PR sequence.
- **Delete a workflow here**: Search the org (`gh search code`) to confirm zero callers before removing.

## Naming Conventions

Use names that describe behavior or domain concepts, are easy to search, and follow the language and framework. Apply these defaults to product code and tests. Preserve names required by a language, framework, platform, external API, protocol, environment variable, or public compatibility contract. Existing names do not require a repository-wide rename; when changing a name, update its references and verify discovery and compatibility in the same focused change.

- **Python** ([PEP 8](https://peps.python.org/pep-0008/#naming-conventions)): use short lowercase package names, lowercase module names with underscores where useful, `snake_case` functions and variables, `PascalCase` classes, and `UPPER_SNAKE_CASE` constants. Name pytest and unittest files `test_<subject>.py`, test functions and methods `test_<behavior>`, and test classes `Test<Subject>`.
- **Go** ([Effective Go](https://go.dev/doc/effective_go#names), [testing](https://pkg.go.dev/testing)): use short lowercase single-word package and directory names, matching each other. Use `MixedCaps` for exported names and `mixedCaps` for unexported names. Use descriptive lowercase source filenames, with underscores where helpful. Use `<subject>_test.go`, `Test<Behavior>`, `Benchmark<Behavior>`, and `Fuzz<Invariant>`; retain Go's platform and build suffix rules.
- **TypeScript and JavaScript**: use `camelCase` for functions, methods, variables and properties, `PascalCase` for classes, types and UI components, and `UPPER_SNAKE_CASE` for true constants. Use `kebab-case` for ordinary source filenames and directories. Use `PascalCase` for files named after UI components, with a matching component name. Name tests `<subject>.test.<ext>`, using the subject's case; retain runner-specific suffixes such as `.node-test.mjs` when discovery requires them. Use behavior-focused test descriptions.
- **Shell**: use `kebab-case.sh` for scripts and `<subject>-test.sh` for shell tests, `snake_case` for functions and local variables, and `UPPER_SNAKE_CASE` for exported environment variables and constants. Give functions descriptive names that do not shadow commands.
- **Ruby**: use `snake_case.rb` files, methods and variables, `PascalCase` classes and modules, and `UPPER_SNAKE_CASE` constants. Name Minitest files `test_<subject>.rb` and methods `test_<behavior>`.
- **Terraform and SQL**: use descriptive `snake_case` for identifiers, variables, outputs and resource labels. Follow platform-required filenames and naming of existing migrations. For Terraform, use standard names such as `main.tf`, `variables.tf` and `outputs.tf` when applicable. Follow [HashiCorp's Terraform style guide](https://developer.hashicorp.com/terraform/language/style).
- **Tests and folders**: name tests after observable behavior or the invariant under test. Prefer a `tests/` directory or the framework's established colocated layout, and organize directories by product domain or package rather than by arbitrary naming. Keep fixtures and reusable helpers clearly named and separate from executable tests. Preserve language- and framework-required directory names.

## Testing

- Keep tests aligned with behavior changes. Add tests for new behavior, update tests when behavior changes, and remove tests for deleted behavior while keeping coverage for behavior that remains. For bug fixes, show the regression test failing before the fix when practical.
- Use the smallest test that proves the behavior. Use real boundaries in focused integration tests and reserve end-to-end tests for critical user journeys. Assert observable outcomes, including relevant failure and recovery cases.
- Keep tests isolated and deterministic. Use synthetic fixtures, control time when needed, and replace external I/O when it is not the boundary under test. Wait for observable conditions rather than fixed sleeps.
- Use property-based tests as a standard testing technique when generated examples meaningfully exercise a clear, observable invariant, such as a round trip, idempotency, or ordering. Keep focused example tests for known behavior and regressions. Do not add a property test or a dependency just to meet a quota or duplicate an already well-tested behavior.
- Use the existing test stack and prefer established tools: [Hypothesis](https://hypothesis.readthedocs.io/en/latest/) for Python, [fast-check](https://fast-check.dev/docs/configuration/) with Vitest for TypeScript, and native [`testing.F`](https://pkg.go.dev/testing#F) with seed replay under ordinary `go test` for Go. In other languages, choose the idiomatic tool or reuse an appropriate one already in the repository.
- Keep property tests in the required PR suite bounded and deterministic. Limit example counts and input sizes and use reproducible generation or a checked-in seed corpus. Save minimized failures as explicit regression cases or checked-in seeds and replay them in the normal test suite. Run longer exploration outside the required PR gate.
- Keep these rules centralized here. Consumer `AGENTS.md` files link to this Testing section and document only repository-specific commands, seed locations, or budgets.
- Aim for 100% meaningful coverage and report line and branch coverage separately where available. Coverage shows execution, not assertion strength. Use targeted mutation when helpful to verify that an assertion detects a broken rule.
- Prioritize tests for critical user journeys, security boundaries, data integrity, and previously observed failures. Treat coverage gaps as a prompt to assess risk, not an instruction to manufacture tests. When reviewing coverage, check that CI actually executes the relevant suite, including documentation-only changes when Markdown is itself a product artifact.
- Explain unreachable paths rather than hiding them. Do not weaken assertions or CI gates, narrow measured scope, or add tests solely to reach a number. The coverage goal does not add a blanket merge threshold.

## Local Validation Commands

Run the relevant checks before submitting changes.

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

### Pull Requests

- Keep changes focused. Require a passing `CI Gate` and squash-merge without bypassing protections. Branches auto-delete on merge.
- Keep existing `AGENTS.md`, `README.md`, and `Makefile` guidance accurate when commands or structure change.
