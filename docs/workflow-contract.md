# Organization workflow contract

- Keep consumer workflows declarative: canonical triggers, explicit permissions, named inputs and secrets, an org reusable workflow at `@main`, and a fail-closed CI Gate using `jae-labs/.github/.github/actions/ci-gate-results@main`.
- Use canonical concurrency in consumer `ci.yml` files: `group: ci-${{ github.event.pull_request.number || github.ref }}` with `cancel-in-progress: ${{ github.event_name == 'pull_request' }}` so `main` pushes are never cancelled.
- Preserve required check names (`CI Gate`). Manual and non-main branch validation must not impersonate the protected CI Gate.
- Declare gate dependencies as lists and grant the gate `permissions: {}`. Use a fixed runner OS family (`ubuntu-24.04`).
- Pin third-party actions and workflows to full commit SHAs with `# ratchet:` comments. Use `@main` (or same-revision relative `./.github/workflows/...`) for internal `jae-labs/.github` workflows and actions.
- Keep repo-unique build and test logic behind `Makefile` targets (`make ci`, etc.) invoked by ecosystem reusable workflows.
- Use lockfiles, frozen installs, dependency caches, and explicit `timeout-minutes` on every runnable job.
- Validate workflow changes with `actionlint`, security checks, and the CI Gate before merging. Keep infrastructure applies serialized.
