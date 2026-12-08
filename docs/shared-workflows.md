# Shared workflow references

Organization reusable workflows and internal composite actions under `jae-labs/.github` use `@main` (for example `jae-labs/.github/.github/workflows/reusable-ci-python.yml@main` and `jae-labs/.github/.github/actions/ci-gate-results@main`) so new runs receive centrally reviewed changes immediately.

Reusable workflows follow a canonical prefix taxonomy:

- `reusable-ci-*.yml`: ecosystem CI profiles (`baseline`, `python`, `node`, `go`, `hacs`, `terraform`, `homebrew`, `security`)
- `reusable-cd-*.yml`: shared release and deployment workflows
- `reusable-ops-*.yml`: shared governance, auditing, telemetry, and scheduled operations

Protect `main` with required CI and review changes for downstream compatibility. Third-party workflows and actions remain pinned to full commit SHAs with `# ratchet:` annotations. Roll back regressions centrally through a reviewed revert.
