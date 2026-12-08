# frozen_string_literal: true

require_relative 'check'

def reusable_workflow(name)
  path = File.expand_path("../../workflows/#{name}", __dir__)
  workflow = CIContract.parse(File.read(path))
  triggers = workflow['on'] || workflow[true]
  unless triggers.is_a?(Hash) && triggers.keys == ['workflow_call']
    abort "#{name}: expected workflow_call as the only trigger"
  end
  workflow
end

def check_gate(workflow, filename, name)
  jobs = workflow.fetch('jobs')
  gate = jobs.fetch('ci-gate')
  abort "#{filename}: wrong gate name" unless gate.fetch('name') == name
  unless CIContract.expression(gate.fetch('if')) == 'always()' && gate['permissions'] == {}
    abort "#{filename}: the gate must always run without token permissions"
  end
  expected = jobs.keys - ['ci-gate']
  if %w[ci-eufy.yml reusable-ci-hacs.yml].include?(filename)
    publish = jobs.fetch('publish-coverage')
    publish_on_main = "!cancelled() && needs.ci-gate.result == 'success' && #{CIContract::MAIN_PUSH}"
    unless Array(publish['needs']) == ['ci-gate'] &&
           CIContract.expression(publish['if']) == publish_on_main
      abort 'Eufy/HACS coverage publishing must run only on main after the gate.'
    end
    expected.delete('publish-coverage')
  end
  needs = Array(gate.fetch('needs'))
  unless needs.sort == expected.sort
    abort "#{filename}: the gate must evaluate every job exactly once"
  end
  errors = CIContract.result_maps(gate.fetch('steps'), needs, true)
  abort "#{filename}: #{errors.join('; ')}" unless errors.empty?
end

baseline = reusable_workflow('ci-baseline.yml')
security = reusable_workflow('ci-security.yml')
check_gate(baseline, 'ci-baseline.yml', 'CI Gate')
check_gate(security, 'ci-security.yml', 'Security Gate')

baseline_call = (baseline['on'] || baseline[true]).fetch('workflow_call')
unless baseline_call.fetch('secrets').keys == ['HONEYCOMB_API_KEY']
  abort 'Only the named Honeycomb secret may be passed to CI Baseline.'
end
security_call = (security['on'] || security[true]).fetch('workflow_call')
unless security_call.fetch('secrets') == { 'HONEYCOMB_API_KEY' => { 'required' => false } }
  abort 'CI Security may accept only the optional Honeycomb telemetry secret.'
end

codeql = security.fetch('jobs').fetch('codeql-delta')
matrix = codeql.fetch('strategy').fetch('matrix').fetch('language')
required_languages = 'fromJSON(inputs.codeql-languages)'
unless CIContract.expression(matrix) == required_languages && !codeql.key?('if') &&
       !codeql.key?('continue-on-error') && codeql.fetch('permissions') == { 'contents' => 'read' }
  abort 'CodeQL must scan each configured language without exceptions or elevated permissions.'
end
gate_steps = security.fetch('jobs').fetch('ci-gate').fetch('steps')
gate_maps = gate_steps.find { |step| step.fetch('uses', '').include?('/ci-gate-results@') }.fetch('with')
unless JSON.parse(gate_maps.fetch('expected')).fetch('codeql-delta') == 'success'
  abort 'The security gate must fail unless the CodeQL comparison succeeds.'
end

security_job = baseline.fetch('jobs').fetch('security')
unless security_job.fetch('uses') == './.github/workflows/ci-security.yml' &&
       CIContract.expression(security_job.fetch('if')) == "github.event_name == 'pull_request'"
  abort 'CI Baseline must require the shared security workflow on pull requests.'
end
profiles = Dir.glob(File.expand_path('../../workflows/ci-*.yml', __dir__))
profiles.each do |path|
  name = File.basename(path)
  next if %w[ci-baseline.yml ci-security.yml].include?(name)

  profile = reusable_workflow(name)
  check_gate(profile, name, 'CI Gate')
  jobs = profile.fetch('jobs')
  security = jobs.values.select { |job| job['uses'] == './.github/workflows/ci-security.yml' }
  unless security.size == 1 &&
         CIContract.expression(security.first['if']) == "github.event_name == 'pull_request'"
    abort "#{name}: expected exactly one required shared security lane for pull requests"
  end
end
reusable_security = reusable_workflow('reusable-ci-security.yml')
check_gate(reusable_security, 'reusable-ci-security.yml', 'Security Gate')

reusable_profiles = Dir.glob(File.expand_path('../../workflows/reusable-ci-*.yml', __dir__))
reusable_profiles.each do |path|
  name = File.basename(path)
  next if name == 'reusable-ci-security.yml'

  profile = reusable_workflow(name)
  check_gate(profile, name, 'CI Gate')
  jobs = profile.fetch('jobs')
  security_jobs = jobs.values.select { |job| job['uses'] == './.github/workflows/reusable-ci-security.yml' }
  unless security_jobs.size == 1 &&
         CIContract.expression(security_jobs.first['if']) == "github.event_name == 'pull_request'"
    abort "#{name}: expected exactly one required shared security lane for pull requests"
  end
end

puts 'Central CI profile contracts passed.'
