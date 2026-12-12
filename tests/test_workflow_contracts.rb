# frozen_string_literal: true

require 'json'
require 'yaml'

WORKFLOWS_DIR = File.expand_path('../.github/workflows', __dir__)

def load_workflow(name)
  path = File.join(WORKFLOWS_DIR, name)
  workflow = YAML.safe_load_file(path)
  triggers = workflow['on'] || workflow[true]
  abort "#{name}: expected workflow_call as the only trigger" unless triggers.is_a?(Hash) && triggers.keys == ['workflow_call']
  workflow
end

def verify_gate(workflow, filename, expected_name)
  jobs = workflow.fetch('jobs')
  gate = jobs.fetch('ci-gate')
  abort "#{filename}: expected gate name #{expected_name.inspect}" unless gate.fetch('name') == expected_name
  abort "#{filename}: gate must have permissions: {}" unless gate['permissions'] == {}
  abort "#{filename}: gate must use if: always()" unless gate.fetch('if').to_s.include?('always()')

  expected_needs = jobs.keys - ['ci-gate']
  needs = Array(gate.fetch('needs'))
  abort "#{filename}: gate needs #{needs.sort} != #{expected_needs.sort}" unless needs.sort == expected_needs.sort

  step = gate.fetch('steps').find { |s| s['uses'].to_s.start_with?('jae-labs/.github/.github/actions/ci-gate-results@') }
  abort "#{filename}: gate must call ci-gate-results" unless step

  expected = JSON.parse(step.fetch('with').fetch('expected'))
  actual = JSON.parse(step.fetch('with').fetch('actual'))
  abort "#{filename}: gate expected/actual keys mismatch needs" unless expected.keys.sort == needs.sort && actual.keys.sort == needs.sort

  needs.each do |id|
    projection = '$' + "{{ needs.#{id}.result }}"
    abort "#{filename}: gate must read #{id}'s own result" unless actual.fetch(id) == projection

    condition = jobs.fetch(id)['if']
    status = if condition.nil?
               'success'
             else
               expression = condition.to_s.sub(/\A\$\{\{\s*/, '').sub(/\s*\}\}\z/, '').strip
               '$' + "{{ #{expression} && 'success' || 'skipped' }}"
             end
    abort "#{filename}: gate expectation for #{id} must match its job condition" unless expected.fetch(id) == status
  end
end

def verify_browser_workflow
  name = 'reusable-ci-browser.yml'
  workflow = load_workflow(name)
  abort "#{name}: permissions must be read-only" unless workflow.fetch('permissions') == { 'contents' => 'read' }
  jobs = workflow.fetch('jobs')
  abort "#{name}: expected one dedicated job" unless jobs.keys == ['browser-tests']
  job = jobs.fetch('browser-tests')
  abort "#{name}: browser tests must not be skipped" if job.key?('if') || job.key?('continue-on-error')
  trigger = (workflow['on'] || workflow[true]).fetch('workflow_call')
  input = trigger.fetch('inputs').fetch('webkit-smoke')
  unless input['type'] == 'boolean' && input['default'] == false && input['required'] != true
    abort "#{name}: WebKit must remain a default-off opt-in"
  end

  steps = job.fetch('steps')
  install, suite, diagnostics = steps.last(3)
  unless [install, suite].none? { |step| step.key?('if') || step.key?('continue-on-error') }
    abort "#{name}: Chromium installation and the full browser suite must remain mandatory"
  end
  expression = '  invocation = <<~BASH
    if [[ "$WEBKIT_SMOKE" == true ]]; then
      export PLAYWRIGHT_WEBKIT_SMOKE=true
    fi
    "$PACKAGE_MANAGER" run test:browser
  BASH
  expression = '
end

verify_browser_workflow

security = load_workflow('reusable-ci-security.yml')
verify_gate(security, 'reusable-ci-security.yml', 'Security Gate')

profiles = Dir.glob(File.join(WORKFLOWS_DIR, 'reusable-ci-*.yml')).map { |p| File.basename(p) }.sort
abort 'Expected reusable-ci-*.yml profiles' if profiles.size < 2

profiles.each do |name|
  next if %w[reusable-ci-security.yml reusable-ci-browser.yml].include?(name)

  wf = load_workflow(name)
  verify_gate(wf, name, 'CI Gate')
  sec_jobs = wf.fetch('jobs').values.select { |j| j['uses'] == './.github/workflows/reusable-ci-security.yml' }
  abort "#{name}: must call reusable-ci-security.yml on pull_request" unless sec_jobs.size == 1 && sec_jobs.first['if'].to_s.include?('pull_request')
end

puts "Workflow contract checks passed (#{profiles.size} reusable-ci profiles)."
 + '{{ inputs.webkit-smoke }}'
  unless suite['shell'] == 'bash' && suite.fetch('env')['WEBKIT_SMOKE'] == expression && suite['run'] == invocation
    abort "#{name}: must run the same browser command and only enable WebKit for opting-in callers"
  end

  artifact = diagnostics.fetch('with')
  unless diagnostics['if'] == "failure() && inputs.webkit-smoke && steps.#{suite.fetch('id')}.outcome == 'failure'" &&
      diagnostics.fetch('uses').match?(/\Aactions\/upload-artifact@[0-9a-f]{40}\z/) &&
      artifact['path'] == 'test-results/' && artifact['retention-days'] == 3
    abort "#{name}: failure diagnostics must be opt-in only, scoped, short-lived, and SHA-pinned"
  end
end

verify_browser_workflow

security = load_workflow('reusable-ci-security.yml')
verify_gate(security, 'reusable-ci-security.yml', 'Security Gate')

profiles = Dir.glob(File.join(WORKFLOWS_DIR, 'reusable-ci-*.yml')).map { |p| File.basename(p) }.sort
abort 'Expected reusable-ci-*.yml profiles' if profiles.size < 2

profiles.each do |name|
  next if %w[reusable-ci-security.yml reusable-ci-browser.yml].include?(name)

  wf = load_workflow(name)
  verify_gate(wf, name, 'CI Gate')
  sec_jobs = wf.fetch('jobs').values.select { |j| j['uses'] == './.github/workflows/reusable-ci-security.yml' }
  abort "#{name}: must call reusable-ci-security.yml on pull_request" unless sec_jobs.size == 1 && sec_jobs.first['if'].to_s.include?('pull_request')
end

puts "Workflow contract checks passed (#{profiles.size} reusable-ci profiles)."
 + '{{ inputs.webkit-smoke }}'
  installation = <<~BASH
    browsers=(chromium)
    if [[ "$WEBKIT_SMOKE" == true ]]; then
      browsers+=(webkit)
    fi
    ./node_modules/.bin/playwright install --with-deps "${browsers[@]}"
  BASH
  unless install['shell'] == 'bash' && install.fetch('env')['WEBKIT_SMOKE'] == expression && install['run'] == installation
    abort "#{name}: must install locked Chromium and add WebKit only on opt-in"
  end

  invocation = <<~BASH
    if [[ "$WEBKIT_SMOKE" == true ]]; then
      export PLAYWRIGHT_WEBKIT_SMOKE=true
    fi
    "$PACKAGE_MANAGER" run test:browser
  BASH
  expression = '
end

verify_browser_workflow

security = load_workflow('reusable-ci-security.yml')
verify_gate(security, 'reusable-ci-security.yml', 'Security Gate')

profiles = Dir.glob(File.join(WORKFLOWS_DIR, 'reusable-ci-*.yml')).map { |p| File.basename(p) }.sort
abort 'Expected reusable-ci-*.yml profiles' if profiles.size < 2

profiles.each do |name|
  next if %w[reusable-ci-security.yml reusable-ci-browser.yml].include?(name)

  wf = load_workflow(name)
  verify_gate(wf, name, 'CI Gate')
  sec_jobs = wf.fetch('jobs').values.select { |j| j['uses'] == './.github/workflows/reusable-ci-security.yml' }
  abort "#{name}: must call reusable-ci-security.yml on pull_request" unless sec_jobs.size == 1 && sec_jobs.first['if'].to_s.include?('pull_request')
end

puts "Workflow contract checks passed (#{profiles.size} reusable-ci profiles)."
 + '{{ inputs.webkit-smoke }}'
  unless suite['shell'] == 'bash' && suite.fetch('env')['WEBKIT_SMOKE'] == expression && suite['run'] == invocation
    abort "#{name}: must run the same browser command and only enable WebKit for opting-in callers"
  end

  artifact = diagnostics.fetch('with')
  unless diagnostics['if'] == "failure() && inputs.webkit-smoke && steps.#{suite.fetch('id')}.outcome == 'failure'" &&
      diagnostics.fetch('uses').match?(/\Aactions\/upload-artifact@[0-9a-f]{40}\z/) &&
      artifact['path'] == 'test-results/' && artifact['retention-days'] == 3
    abort "#{name}: failure diagnostics must be opt-in only, scoped, short-lived, and SHA-pinned"
  end
end

verify_browser_workflow

security = load_workflow('reusable-ci-security.yml')
verify_gate(security, 'reusable-ci-security.yml', 'Security Gate')

profiles = Dir.glob(File.join(WORKFLOWS_DIR, 'reusable-ci-*.yml')).map { |p| File.basename(p) }.sort
abort 'Expected reusable-ci-*.yml profiles' if profiles.size < 2

profiles.each do |name|
  next if %w[reusable-ci-security.yml reusable-ci-browser.yml].include?(name)

  wf = load_workflow(name)
  verify_gate(wf, name, 'CI Gate')
  sec_jobs = wf.fetch('jobs').values.select { |j| j['uses'] == './.github/workflows/reusable-ci-security.yml' }
  abort "#{name}: must call reusable-ci-security.yml on pull_request" unless sec_jobs.size == 1 && sec_jobs.first['if'].to_s.include?('pull_request')
end

puts "Workflow contract checks passed (#{profiles.size} reusable-ci profiles)."
