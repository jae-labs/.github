# Organization workflow contract

- Keep consumer workflows declarative: triggers, explicit permissions, named inputs and secrets, a SHA-pinned reusable profile, and a fail-closed CI Gate.
- Preserve required check names. Manual and non-main branch validation must not impersonate the protected CI Gate.
- Declare gate dependencies as lists and grant the gate no token permissions. Use a fixed runner OS family; hosted runner images themselves are not immutable.
- Pin external actions and reusable workflows to full commit SHAs. Use same-revision relative calls for internal reusable workflows where practical.
- Use lockfiles and frozen installs. Prefer stable toolchain releases; document temporary prerelease exceptions and remove them when a compatible stable release becomes available.
- Group coupled dependency families together, including major updates when packages require matching versions. Keep unrelated major upgrades separate. Do not merge failed dependency updates.
- Keep concurrency, trigger scope and deployment behavior explicit. Document intentional exceptions rather than silently broadening triggers or changing cancellation behavior.
- Validate workflow changes with lint, security checks, and the CI Gate before merging. Deploy production only from the intended validated revision; keep infrastructure applies serialized.
