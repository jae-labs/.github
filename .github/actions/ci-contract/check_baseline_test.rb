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
abort 'CI Security must not accept secrets.' if security_call.key?('secrets')

security_job = baseline.fetch('jobs').fetch('security')
unless security_job.fetch('uses') == './.github/workflows/ci-security.yml' &&
       CIContract.expression(security_job.fetch('if')) == "github.event_name == 'pull_request'"
  abort 'CI Baseline must require the shared security workflow on pull requests.'
end
puts 'Central CI Baseline and Security contracts passed.'
