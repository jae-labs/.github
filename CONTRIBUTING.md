# Contributing to jae-labs

Thanks for your interest in contributing to **jae-labs**! Whether you're reporting a bug, suggesting an improvement, updating documentation, or submitting code, your help is welcome.

> **Security vulnerabilities:** Please do **not** open a public issue. Report security concerns privately by following our [Security Policy](SECURITY.md).
>
> **Community standards:** All participation is governed by our [Code of Conduct](CODE_OF_CONDUCT.md).

## Contents

- [Ways to Contribute](#ways-to-contribute)
- [Expectations](#expectations)
- [Reporting Issues](#reporting-issues)
- [Development & Pull Request Workflow](#development--pull-request-workflow)
- [Code Review](#code-review)
- [License](#license)

## Ways to Contribute

- **Bug reports:** Help us track down problems with clear reproduction steps.
- **Feature requests:** Propose new capabilities or improvements to existing behavior.
- **Documentation:** Fix typos, clarify guides, or add missing examples.
- **Code & pull requests:** Implement fixes, tests, or enhancements.

## Expectations

### Please do

- Search existing issues and pull requests first to avoid duplicates.
- Open an issue to discuss major changes or new features with maintainers before writing code.
- Keep pull requests focused on a single issue or logical change.
- Include tests and documentation updates alongside code changes when applicable.

### Please don't

- Open public issues for security vulnerabilities (use our [Security Policy](SECURITY.md)).
- Submit large, unannounced changes without prior discussion.
- Mix unrelated refactoring or formatting changes into a bug fix or feature PR.

## Reporting Issues

Use GitHub Issues in the relevant repository and pick the template that fits best:

- **[Bug Report](.github/ISSUE_TEMPLATE/bug_report.yml):** Include a clear summary, steps to reproduce, expected behavior, and environment details (OS, architecture, version).
- **[Feature Request](.github/ISSUE_TEMPLATE/feature_request.yml):** Describe the problem you're trying to solve, your proposed solution, and any alternatives you've considered.

## Development & Pull Request Workflow

Because this guide applies across `jae-labs` repositories, check the target repository's `README.md` (and any local docs) for language-specific setup, build, test, and linter commands.

1. **Fork and branch:** Fork the repository and create a branch from `main` (e.g., `git checkout -b fix/short-description`).
2. **Make your changes:** Follow the repository's coding style, keep commits focused, and add or update tests as needed.
3. **Verify locally:** Run `make ci` where available, or follow the project's documented checks. Use `make lint` and `make test` for focused checks when the project defines them.
4. **Open a pull request:** Fill out the [pull request template](.github/pull_request_template.md), explain *what* changed and *why*, and link the related issue (e.g., `Fixes #123`).
5. **Check CI:** Ensure all automated CI checks pass before requesting a review.

## Code Review

- Pull requests are reviewed by `@maintainers`.
- Be responsive to review feedback, push follow-up commits or clarifications as needed, and keep discussions constructive.

## License

By contributing, you agree that your contributions will be released under the repository's [LICENSE](LICENSE).
