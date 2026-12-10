# frozen_string_literal: true

require 'open3'
require 'tmpdir'
require 'yaml'

ROOT = File.expand_path('..', __dir__)
path = File.join(ROOT, '.github/workflows/repo-terraform-honeycomb-diagnose.yml')
step = YAML.safe_load_file(path).fetch('jobs').fetch('diagnose').fetch('steps')
           .find { |entry| entry['name'] == 'Classify drift without exposing the plan' }
block = step.fetch('run').split("classify_state_list_failure() {\n", 2).fetch(1)
block = "classify_state_list_failure() {\n" + block.split("\npython3 -", 2).fetch(0)

cases = [
  ['Error loading the state: canary', 42, 'state_read'],
  ['Error selecting workspace: canary', 1, 'workspace_selection'],
  ['Error loading the state: permission denied canary', 2, 'database_access'],
  ['No state file was found! canary', 3, 'state_not_found'],
  ['Required plugins are not installed canary', 1, 'provider_plugins'],
  ['Error: Invalid token canary', 1, 'backend_auth'],
  ['Unsupported Terraform version canary', 1, 'terraform_version'],
  ['Error: Something else canary', 1, 'other_error'],
  ['unexpected canary', 4, 'unclassified'],
  ['', 5, 'unclassified'],
  ['unused canary', 0, nil]
]

fake = <<~'BASH'
  set -euo pipefail
  terraform() {
    [[ "$*" == '-chdir=honeycomb state list -no-color' ]] || return 98
    printf '%s\n' "synthetic.resource.canary"
    printf '%s' "$SYNTHETIC_STDERR" >&2
    return "$SYNTHETIC_STATUS"
  }
BASH

Dir.mktmpdir do |scratch|
  cases.each do |diagnostic, code, category|
    env = { 'scratch' => scratch, 'SYNTHETIC_STDERR' => diagnostic, 'SYNTHETIC_STATUS' => code.to_s }
    out, err, status = Open3.capture3(env, 'bash', '-c', fake + block)
    expected = if category
                 "#{category == 'provider_plugins' ? "Provider directory missing\n" : ''}::error::Terraform state inventory failed (#{category}, exit #{code}); raw output withheld.\n"
               else
                 ''
               end
    abort "state diagnosis fixture failed for #{category || 'success'}" unless out == expected &&
      err.empty? && status.exitstatus == (category ? 1 : 0)
  end
end
puts 'Terraform state diagnosis privacy fixtures passed.'
