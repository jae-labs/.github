# AGENTS.md

Shared engineering standards for all `jae-labs` repositories. Consumer `AGENTS.md` files link here once and document only repository-specific layout, commands, and constraints.

## Engineering Principles

- **Reusability**: Centralize shared CI/CD, security, governance, and telemetry in `jae-labs/.github` (`@main`); keep consumer repos thin and declarative.
- **Predictability**: Pin toolchains, lockfiles, and third-party action commit SHAs; fail closed on missing checks or ambiguous inputs.
- **Consistency**: Follow shared repo layout, naming, testing, release, and validation conventions across all ecosystems.
- **Idempotency**: Scripts, hooks, builds, and CI jobs must be safe to re-run without unintended side effects.
- **Correctness**: Evidence before completion—never report checks as passing without running them after the final edit.
- **Simplicity**: Avoid speculative abstractions, duplicate logic, dead code, inline workflow boilerplate, and comments inside workflow YAML.

## Code Quality, Reliability & Compatibility

- **Verify external APIs**: Check pinned lockfiles and official documentation before writing or changing external SDK, CLI, API, or IaC syntax—never guess parameters from memory.
- **Validate at trust boundaries**: Validate untrusted inputs (HTTP requests, forms, env config, third-party APIs, LLM output) once at system boundaries with typed schemas; avoid redundant checks across trusted internal calls.
- **Fail closed & bound I/O**: Never swallow errors or report success on partial failure. Bound network, subprocess, and I/O calls with explicit timeouts; retry only idempotent operations with backoff; release temp files, locks, and connections explicitly.
- **Preserve compatibility**: Treat applied database migrations as append-only. Preserve public APIs, CLI flags, config formats, and IaC state addresses unless making an intentional breaking change with a migration path.
- **Clean deprecation**: When retiring code, workflows, or interfaces, verify zero active callers (`gh search code`) and remove old code, tests, and docs together.
- **Comments & docs**: Explain *why* (invariants and non-obvious tradeoffs), not *what*; prefer named constants over magic values; keep `README.md`, `AGENTS.md`, and `Makefile` in sync; never embed local paths (`/Users/...`) or emojis in code or docs.

## Naming & Language Conventions

Apply these defaults to new code and tests while preserving platform- or API-required identifiers:

| Scope | Code & Files | Constants | Tests |
| :--- | :--- | :--- | :--- |
| **Python** ([PEP 8](https://peps.python.org/pep-0008/#naming-conventions)) | Short lowercase packages, `snake_case` modules/functions/vars, `PascalCase` classes | `UPPER_SNAKE_CASE` | `test_<subject>.py`, `test_<behavior>`, `Test<Subject>` |
| **Go** ([Effective Go](https://go.dev/doc/effective_go#names)) | Short lowercase packages matching dirs, `MixedCaps` / `mixedCaps`, lowercase files | `MixedCaps` / `mixedCaps` | `<subject>_test.go`, `Test<Behavior>`, `Benchmark<Behavior>`, `Fuzz<Invariant>` |
| **TS / JS** | `camelCase` symbols, `PascalCase` types/components, `kebab-case` files (`PascalCase` for UI components) | `UPPER_SNAKE_CASE` | `<subject>.test.<ext>` (or required runner suffix) |
| **Shell** | `kebab-case.sh`, `snake_case` functions/locals (never shadow commands) | `UPPER_SNAKE_CASE` | `<subject>-test.sh` |
| **Ruby** | `snake_case.rb` files/methods/vars, `PascalCase` classes/modules | `UPPER_SNAKE_CASE` | `test_<subject>.rb`, `test_<behavior>` |
| **Terraform & SQL** | Descriptive `snake_case`, standard TF filenames (`main.tf`, `variables.tf`, `outputs.tf`) | Descriptive `snake_case` | Platform-required migration names & test suites |

## Testing

- **Keep tests aligned & minimal**: Add or update tests with every behavior change, keep regression tests for bug fixes, and use the smallest test that proves the behavior (unit tests for logic, focused integration tests at real boundaries, E2E for critical user journeys).
- **Determinism & isolation**: Use synthetic fixtures, control time explicitly, avoid fixed sleeps, and stub external I/O when it is not the boundary under test.
- **Property-based tests**: Use [Hypothesis](https://hypothesis.readthedocs.io/en/latest/) (Python), [fast-check](https://fast-check.dev/docs/configuration/) (TS), or [`testing.F`](https://pkg.go.dev/testing#F) (Go) when invariants (round trips, idempotency, ordering) matter. Keep PR suites bounded and deterministic with checked-in seeds for minimized failures.
- **Meaningful coverage**: Aim for thorough line and branch coverage on critical paths, security boundaries, and data integrity. Explain unreachable paths rather than gaming coverage or weakening assertions.

## Dependencies, SemVer & Releases

- **Semantic versioning**: Tag releases as `vMAJOR.MINOR.PATCH` (`v0.0.1` initial default). Treat `0.x` minor bumps as potentially breaking; `>= 1.0` follows strict SemVer.
- **Stable dependencies**: Keep direct dependencies stable, including dev and optional dependencies. The required `stable-releases` check reports but does not block new betas proven to be transitive by a supported dependency format. It still blocks other new prereleases and betas whose directness cannot be established.
- **Dependabot policy**: Standardize on daily `dependabot.yml` updates with a 3-day cooldown on non-security updates, grouped `minor-and-patch` PRs (`open-pull-requests-limit: 5`). Automated squash-merge applies only to `>= 1.0` minor/patch and `0.x` patch updates; majors and `0.x` minors require manual review. Agents must not manually merge or enable auto-merge on Dependabot PRs without approval.
- **Releases**: Cut releases exclusively through repository release workflows (never ad-hoc local tags or manual uploads).

## Security, CI & Observability

- **Secrets hygiene**: Never commit credentials, private emails, or internal operational details to public repos; use CI secrets or the repo's configured secret store.
- **Least-privilege CI**: Workflows use top-level `permissions: {}`, scoped per-job permissions, `timeout-minutes` on every runnable job, SHA-pinned third-party actions, and `concurrency.cancel-in-progress` restricted to `pull_request`. PR CI runs on `opened`, `synchronize`, and `reopened` and gates merges with fail-closed `CI Gate` (which rolls up `reusable-ci-security.yml`).
- **Observability**: Use structured logging with correlation IDs where runtime operations justify it; keep metric labels low-cardinality (never put user IDs, raw URLs, or error text in labels); never log secrets, tokens, or unredacted PII; keep telemetry non-blocking so observability outages never break core flows.

## Repo Baseline & Pull Requests

- **Consumer repo baseline**: `README.md`, `AGENTS.md` (linking here once), `Makefile` (`make ci`), `lefthook.yml`, `.gitignore`, `CODEOWNERS` (`* @jae-labs/maintainers`), `.markdownlint-cli2.yaml`, `.github/dependabot.yml`, `LICENSE`, and thin baseline workflows (`ci.yml`, `ci-telemetry.yml`, `dependabot-auto-merge.yml`, `license-report.yml`, `security-advisory.yml`).
- **Local validation**: Run `lefthook install` once, then `make ci` (and `lefthook run pre-commit`) before opening a PR.
- **Pull requests**: Keep changes focused, require passing `CI Gate`, squash-merge without bypassing branch protections, and let branches auto-delete on merge.

---

## Maintaining `jae-labs/.github`

Use this section only when modifying `jae-labs/.github` itself.

- **Workflow naming**: Root workflows (`ci.yml`, etc.) run on `.github`; `reusable-{ci,cd,ops}-*.yml` are org-wide reusable workflows; `repo-<repo>-*.yml` are centrally hosted repo-specific workflows.
- **Composite actions (`.github/actions/`)**: Add actions only for logic shared across workflows or needed without checking out `.github` (`ci-gate-results`, `codeql-delta`, `stable-releases`, `link-checks`, `publish-telemetry`).
- **Workflow authoring rules**: Include `--retry 3` on network downloads, keep workflows free of comments, test `@main` backwards compatibility (or migrate callers in a 2-wave PR), and verify zero callers before deleting a workflow.
- **Governance constraints**: Keep org community health files free of secrets, private emails, or repo-specific details; ask before editing `SECURITY.md`, `CODEOWNERS`, or license terms.
- **Local validation commands**:

```bash
actionlint
ruby tests/test_workflow_contracts.rb
node --test .github/actions/ci-gate-results/check-results.test.mjs .github/actions/codeql-delta/compare-codeql.test.mjs
python3 -m unittest discover -s tests -v
```
