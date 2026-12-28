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
  abort "#{name}: permissions must be read-only" unless workflow.fetch('permissions') == {} && workflow.dig('jobs', 'browser-tests', 'permissions') == { 'contents' => 'read' }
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
  expression = '$' + '{{ inputs.webkit-smoke }}'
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
verify_gate(security, 'reusable-ci-security.yml', 'Security Checks')

profiles = Dir.glob(File.join(WORKFLOWS_DIR, 'reusable-ci-*.yml')).map { |p| File.basename(p) }.sort
abort 'Expected reusable-ci-*.yml profiles' if profiles.size < 2

profiles.each do |name|
  next if %w[reusable-ci-security.yml reusable-ci-browser.yml].include?(name)

  wf = load_workflow(name)
  verify_gate(wf, name, 'Stack Checks')
  sec_jobs = wf.fetch('jobs').values.select { |j| j['uses'] == './.github/workflows/reusable-ci-security.yml' }
  abort "#{name}: must call reusable-ci-security.yml on pull_request" unless sec_jobs.size == 1 && sec_jobs.first['if'].to_s.include?('pull_request')
end

puts "Workflow contract checks passed (#{profiles.size} reusable-ci profiles)."

summary = load_workflow('repo-sentinel-scan.yml').fetch('jobs').fetch('summary')
uploads = summary.fetch('steps').select { |step| step['uses'].to_s.start_with?('actions/upload-artifact@') }
legacy, metadata = uploads
abort 'Keep the evaluator artifact unchanged' unless legacy.dig('with', 'name') == 'combined-report' &&
  legacy.dig('with', 'path') == 'combined-report.md'
abort 'Expected separate coverage files' unless metadata.dig('with', 'name') == 'sentinel-coverage' &&
  metadata.dig('with', 'path').split == %w[manifest.json combined-report.json]
abort 'Support older callers and incomplete reports' unless metadata.fetch('if').include?('hashFiles') &&
  metadata.fetch('if').include?("steps.aggregate.outcome == 'failure'")

jobpulse = load_workflow('repo-jobpulse-ci.yml')
verify_gate(jobpulse, 'repo-jobpulse-ci.yml', 'Stack Checks')
jobs = jobpulse.fetch('jobs')
%w[check frontend-tests tenant-isolation migration-rehearsal browser-tests].each do |id|
  abort "#{id}: independent work must run in parallel" unless jobs.fetch(id).fetch('needs') == ['changes']
end
%w[check frontend-tests tenant-isolation migration-rehearsal].each do |id|
  node = jobs.fetch(id).fetch('steps').find { |step| step['uses'].to_s.start_with?('actions/setup-node@') }
  abort "#{id}: use the repository Node pin" unless node&.dig('with', 'node-version-file') == '.nvmrc'
end
abort 'JobPulse browser routing drifted' unless jobs.dig('browser-tests', 'if') == "needs.changes.outputs.app_browser == 'true'" &&
  jobs.dig('browser-tests', 'uses') == './.github/workflows/reusable-ci-browser.yml' &&
  jobs.dig('browser-tests', 'with', 'package-manager') == 'pnpm'
abort 'JobPulse must use the shared security gate' unless jobs.dig('security', 'uses') == './.github/workflows/reusable-ci-security.yml' &&
  jobs.dig('security', 'if') == "github.event_name == 'pull_request'"
abort 'Require the rehearsal on migration changes' unless jobs.dig('migration-rehearsal', 'if').include?("needs.changes.outputs.migrations == 'true'")

Dir.glob(File.join(WORKFLOWS_DIR, '*.yml')).each do |path|
  name = File.basename(path)
  abort "#{name}: must not reference removed ci-scope action" if File.read(path).include?('ci-scope')
  workflow = YAML.safe_load_file(path)
  abort "#{name}: expected no default permissions" unless workflow.fetch('permissions') == {}
  workflow.fetch('jobs').each do |id, job|
    next unless job.key?('runs-on')
    abort "#{name} / #{id}: missing timeout" unless job.key?('timeout-minutes')
  end
end

target_ref = system('git', 'rev-parse', '--verify', '--quiet', 'origin/main', out: File::NULL, err: File::NULL) ? 'origin/main' : 'HEAD'
action_pin_re = %r{uses:\s*jae-labs/\.github/\.github/actions/([a-z0-9-]+)@([0-9a-f]{40})}
Dir.glob(File.join(WORKFLOWS_DIR, '*.yml')).sort.each do |path|
  name = File.basename(path)
  File.read(path).scan(action_pin_re) do |action, sha|
    unless system('git', 'cat-file', '-e', "#{sha}^{commit}", out: File::NULL, err: File::NULL)
      abort "#{name}: action #{action}@#{sha} is not a commit in this repository"
    end
    unless system('git', 'diff', '--quiet', sha, target_ref, '--', ".github/actions/#{action}")
      abort "#{name}: action #{action}@#{sha} differs from #{target_ref}"
    end
  end
end

prisma = load_workflow('reusable-cd-prisma.yml')
config = (prisma['on'] || prisma[true]).fetch('workflow_call')
abort 'Prisma default must preserve Tools app names' unless config.dig('inputs', 'app_prefix', 'default') == 'jae-tools'
regions = prisma.dig('jobs', 'deploy', 'strategy', 'matrix', 'include')
expected = %w[us-east-1 us-west-1 eu-west-3 eu-central-1 ap-northeast-1 ap-southeast-1]
abort 'Prisma must deploy all six regions' unless regions.map { |r| r.fetch('region') } == expected
regions.each do |region|
  suffix = region.fetch('suffix')
  expected_suffix = region.fetch('region') == 'eu-central-1' ? '' : "-#{region.fetch('region')}"
  abort 'Prisma regional app name drifted' unless suffix == expected_suffix
end
step = prisma.dig('jobs', 'deploy', 'steps').find { |item| item['name']&.start_with?('Deploy $') }
abort 'Prisma deploy must use the configured prefix' unless step&.dig('env', 'APP_NAME')&.include?("inputs.app_prefix") && step['run'].include?('"$APP_NAME"')
tools_deploy = load_workflow('repo-tools-deploy.yml')
abort 'Tools must use the shared Prisma workflow' unless tools_deploy.dig('jobs', 'deploy', 'uses') == './.github/workflows/reusable-cd-prisma.yml'
