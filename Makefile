.PHONY: ci lint test

ACTIONLINT ?= actionlint

ci: lint test

lint:
	"$(ACTIONLINT)"
	ruby -r yaml -e 'ARGV.each { |f| YAML.parse_file(f) }' .github/*.yml .github/ISSUE_TEMPLATE/*.yml

test:
	ruby tests/test_workflow_contracts.rb
	node --test .github/actions/ci-gate-results/check-results.test.mjs .github/actions/codeql-delta/compare-codeql.test.mjs
	python3 -m unittest discover -s tests -v
