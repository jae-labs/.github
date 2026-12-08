# frozen_string_literal: true

require_relative 'check'

def assert(condition, description)
  raise description unless condition
end

baseline = CIContract::BASELINE
local = baseline + [CIContract::AUDIT]
pin = 'jae-labs/.github/.github/workflows/workflow-audit.yml@' + 'a' * 40
source = <<~YAML
  jobs:
    lint:
      runs-on: ubuntu-latest
    workflow-audit:
      uses: #{pin}
    ci-gate:
      name: CI Gate
      if: always()
      needs: [lint, workflow-audit]
YAML

assert(CIContract.violations(source, baseline).empty?, 'accept a pinned central caller')
legacy = source.sub(pin, CIContract::LOCAL_AUDIT)
assert(CIContract.violations(legacy, local).empty?, 'accept an existing local audit')
assert(CIContract.violations(legacy, baseline).any?, 'reject a missing local audit')
assert(CIContract.violations(source.sub('a' * 40, 'main'), baseline).empty?, 'accept the central main branch')
assert(CIContract.violations(source.sub('a' * 40, 'feature'), baseline).any?, 'reject arbitrary mutable branches')
assert(CIContract.violations(source, baseline - ['license-report.yml']).any?, 'reject missing baseline')
assert(CIContract.violations(source.sub('[lint, workflow-audit]', 'lint'), baseline).any?, 'reject omitted audit')
assert(CIContract.violations(source.sub('[lint, workflow-audit]', '[lint, workflow-audit, unknown]'), baseline).any?,
       'reject unknown dependencies')
assert(CIContract.violations(source.sub('always()', 'success()'), baseline).any?, 'reject a skipped gate')
assert(CIContract.violations(source + "  other:\n    name: CI Gate\n", baseline).any?, 'reject duplicate gate')
assert(CIContract.violations(source + "  lint:\n    runs-on: ubuntu-latest\n", baseline).any?, 'reject duplicate key')
dynamic = source.sub('ci-gate:', 'repository-checks:').sub('name: CI Gate', "name: #{CIContract::BRANCH_SUMMARY}")
assert(CIContract.violations(dynamic, baseline).empty?, 'accept established branch-only summary naming')
coverage = "  publish-coverage:\n    if: #{CIContract::MAIN_PUSH}\n"
assert(CIContract.violations(source + coverage, baseline).empty?, 'allow coverage for main pushes only')
gate_guard = "!cancelled() && needs.ci-gate.result == 'success' && #{CIContract::MAIN_PUSH}"
assert(CIContract.violations(source + "  publish-coverage:\n    if: ${{ #{gate_guard} }}\n", baseline).empty?,
       'allow coverage after a successful CI Gate on main')
assert(CIContract.violations(source + coverage.sub('&&', '||'), baseline).any?, 'reject loose event guard')
assert(CIContract.violations(source + coverage.sub('publish-coverage', 'unrelated'), baseline).any?,
       'do not generalize the coverage exception')
evaluator = CIContract::EVALUATOR_PATH + 'b' * 40
actual = '{"lint":"${{ needs.lint.result }}","workflow-audit":"${{ needs.workflow-audit.result }}"}'
expected = '{"lint":"success","workflow-audit":"${{ github.event_name == \'pull_request\' && \'success\' || \'skipped\' }}"}'
migrated = source + <<~YAML.gsub(/^/, '    ')
  steps:
    - uses: #{evaluator}
      with:
        expected: >-
          #{expected}
        actual: >-
          #{actual}
YAML
assert(CIContract.violations(migrated, baseline).empty?, 'accept complete projected maps')
assert(CIContract.violations(migrated.sub(actual, '{"lint":"${{ needs.lint.result }}"}'), baseline).any?,
       'reject an omitted actual job')
assert(CIContract.violations(migrated.sub(expected, '{"lint":"success"}'), baseline).any?,
       'reject an omitted expected job')
assert(CIContract.violations(migrated.sub('needs.lint.result', 'needs.workflow-audit.result'), baseline).any?,
       'reject a wrong result source')
assert(CIContract.violations(migrated.sub('b' * 40, 'main'), baseline).empty?, 'accept @main evaluator pins')
assert(CIContract.violations(migrated.sub('b' * 40, 'v1'), baseline).any?, 'reject non-main mutable evaluator pins')
assert(CIContract.violations(migrated.sub(expected, '{"lint":"success","lint":"skipped","workflow-audit":"success"}'),
                             baseline).any?, 'reject duplicate result keys')
checking_source = source.sub('    runs-on: ubuntu-latest', "    runs-on: ubuntu-latest\n    steps:\n" \
                             "      - uses: #{CIContract::CONTRACT_PATH}#{'a' * 40}")
assert(CIContract.violations(checking_source, baseline).any?, 'require evaluator in contract-enabled callers')
puts 'CI workflow contract fixtures passed.'

profile = 'jae-labs/.github/.github/workflows/ci-baseline.yml@' + 'c' * 40
wrapper = <<~YAML
  jobs:
    ci:
      uses: #{profile}
    ci-gate:
      name: CI Gate
      if: always()
      needs: [ci]
      steps:
        - uses: #{evaluator}
          with:
            expected: '{"ci":"success"}'
            actual: '{"ci":"${{ needs.ci.result }}"}'
YAML
assert(CIContract.violations(wrapper, baseline).empty?, 'accept a SHA-pinned thin wrapper')
assert(CIContract.violations(wrapper.sub('c' * 40, 'main'), baseline).empty?, 'accept central main profile refs')
assert(CIContract.violations(wrapper.sub('ci-baseline.yml@' + 'c' * 40, 'reusable-ci-python.yml@main'), baseline).empty?,
       'accept canonical reusable-ci-* profile refs')
assert(CIContract.violations(wrapper.sub(evaluator, 'other/action@' + 'b' * 40), baseline).any?,
       'reject thin wrapper without a shared gate evaluator')
