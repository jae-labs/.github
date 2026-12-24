.DEFAULT_GOAL := help

.PHONY: help ci lint test

ACTIONLINT ?= actionlint

help: ## Show available targets.
	@awk 'BEGIN {FS = ":.*##[[:space:]]*"} /^[a-zA-Z0-9_-]+:.*##/ {printf "  %-16s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

ci: lint test ## Run workflow linting and test suites.

lint: ## Run actionlint and YAML syntax checks.
	"$(ACTIONLINT)" \
		-ignore '^unexpected key "queue" for "concurrency" section\. expected one of "cancel-in-progress", "group"$$' \
		-ignore '^label "ubuntu-26\.04(-arm)?" is unknown\.'
	ruby -r yaml -e 'ARGV.each { |f| YAML.parse_file(f) }' .github/*.yml .github/ISSUE_TEMPLATE/*.yml

test: ## Run contract, action, and Python tests.
	ruby tests/test_workflow_contracts.rb
	node --test .github/actions/ci-gate-results/check-results.test.mjs .github/actions/codeql-delta/compare-codeql.test.mjs
	python3 -m unittest discover -s tests -v
