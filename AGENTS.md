# AGENTS.md

## Overview

- Organization-wide GitHub defaults and community health files for `jae-labs` (`profile/`, `CODEOWNERS`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `.github/`).

## Commands

- `actionlint` — lint any workflow files under `.github/workflows/` if present

## Constraints

- Changes here affect defaults across all `jae-labs` repositories—keep policies concise, accurate, and aligned with org-wide practices.
- Do not add secrets, private emails, or repo-specific implementation details to org-level community health files.
- Ask before changing `SECURITY.md`, `CODEOWNERS`, or license terms.
- All code changes must go through a pull request with passing CI checks; merge only after CI passes.
- Every time code changes, scan and update affected docs, tests, and CI workflows in the same change.
