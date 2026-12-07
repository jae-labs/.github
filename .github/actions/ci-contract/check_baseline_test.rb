# frozen_string_literal: true

require_relative 'check'

path = File.expand_path('../../workflows/ci-baseline.yml', __dir__)
source = File.read(path)
violations = CIContract.violations(source, CIContract::BASELINE)
if violations.any?
  abort "Central CI Baseline contract: #{violations.join('; ')}"
end

workflow = CIContract.parse(source)
entry = workflow['on'] || workflow[true]
raise 'Expected a reusable CI baseline' unless entry.is_a?(Hash) && entry.keys == ['workflow_call']
call = entry.fetch('workflow_call')
unless call.fetch('secrets').keys == ['HONEYCOMB_API_KEY']
  raise 'Only the named Honeycomb secret may be passed from a consumer'
end
raise 'Keep privileged PR checkout out of the baseline' if workflow.key?('pull_request_target')
puts 'Central CI Baseline structure passed.'
