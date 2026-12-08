# Shared workflow references

Organization reusable workflows use `jae-labs/.github/.github/workflows/<file>@main` so new runs receive centrally reviewed changes. Protect main with required CI and review changes for downstream compatibility. Third-party workflows and actions remain pinned to full commit SHAs; existing internal composite action pins are unchanged.

A mutable workflow reference trades exact historical replay for centralized rollout. Record the resolved workflow revision when investigating historical runs. Roll back regressions centrally through a reviewed revert.
