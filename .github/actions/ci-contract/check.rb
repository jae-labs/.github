# frozen_string_literal: true

require 'json'
require 'yaml'

module CIContract
  BASELINE = %w[ci.yml security-advisory.yml license-report.yml].freeze
  AUDIT = 'workflow-audit.yml'
  LOCAL_AUDIT = "./.github/workflows/#{AUDIT}"
  PINNED_AUDIT = %r{\Ajae-labs/\.github/\.github/workflows/workflow-audit\.yml@[a-f0-9]{40}\z}
  EVALUATOR_PATH = 'jae-labs/.github/.github/actions/ci-gate-results@'
  CONTRACT_PATH = 'jae-labs/.github/.github/actions/ci-contract@'
  PINNED_EVALUATOR = /\A#{Regexp.escape(EVALUATOR_PATH)}[a-f0-9]{40}\z/
  GATE_IDS = %w[ci-gate repository-checks].freeze
  MAIN_PUSH = "github.event_name == 'push' && github.ref == 'refs/heads/main'"
  # These names distinguish non-PR branch validation from the protected check.
  BRANCH_SUMMARY = "(github.event_name == 'pull_request' || (#{MAIN_PUSH})) && " \
                   "'CI Gate' || 'Branch validation summary'"

  def self.expression(value)
    return unless value.is_a?(String)

    value = value.strip
    return value unless value.start_with?('$' + '{{') && value.end_with?('}}')

    value[3...-2].strip
  end

  def self.parse(source)
    document = Psych.parse_stream(source)
    raise ArgumentError, 'expected one YAML document' unless document.children.length == 1

    pending = [document]
    until pending.empty?
      node = pending.pop
      if node.is_a?(Psych::Nodes::Mapping)
        keys = node.children.each_slice(2).map(&:first)
        unless keys.all? { |key| key.is_a?(Psych::Nodes::Scalar) && key.value != '<<' }
          raise ArgumentError, 'expected scalar YAML keys; YAML merges are not supported'
        end
        names = keys.map(&:value)
        raise ArgumentError, 'duplicate YAML mapping key' unless names.uniq == names
      end
      pending.concat(node.children) if node.children
    end

    YAML.safe_load(source)
  end

  class UniqueResultMap < Hash
    def []=(key, value)
      raise ArgumentError, 'duplicate CI result job ID' if key?(key)

      super
    end
  end

  def self.result_maps(gate_steps, needs, required)
    evaluators = gate_steps.select do |step|
      step.is_a?(Hash) && step['uses'].to_s.start_with?(EVALUATOR_PATH)
    end
    return [] if evaluators.empty? && !required

    unless evaluators.size == 1 && evaluators.first['uses'].match?(PINNED_EVALUATOR)
      return ['CI Gate must call exactly one SHA-pinned shared result evaluator']
    end

    inputs = evaluators.first['with']
    return ['CI Gate evaluator must declare expected and actual maps'] unless inputs.is_a?(Hash)

    maps = %w[expected actual].map { |name| JSON.parse(inputs.fetch(name), object_class: UniqueResultMap) }
    unless maps.all? { |map| map.is_a?(Hash) && map.keys.sort == needs.sort }
      return ['CI Gate expected and actual maps must each cover exactly the jobs listed in needs']
    end

    expected, actual = maps
    errors = []
    actual.each do |job, result|
      reference = '(source, available)
    missing = BASELINE.reject { |file| available.include?(file) }
    errors = missing.map { |file| "missing .github/workflows/#{file}" }
    return errors unless available.include?('ci.yml')

    ci = parse(source)
    jobs = ci.is_a?(Hash) && ci['jobs']
    unless jobs.is_a?(Hash) && jobs.all? { |id, job| id.is_a?(String) && job.is_a?(Hash) }
      return errors << 'ci.yml must define a job mapping with string job IDs'
    end

    audit = jobs.fetch('workflow-audit', {})['uses']
    unless audit.is_a?(String) && (PINNED_AUDIT.match?(audit) ||
      (audit == LOCAL_AUDIT && available.include?(AUDIT)))
      errors << 'workflow-audit must call the SHA-pinned org audit (or an existing local audit during migration)'
    end

    gates = jobs.select do |_, job|
      job['name'] == 'CI Gate' || expression(job['name']) == BRANCH_SUMMARY
    end
    return errors << 'ci.yml must have exactly one recognizable CI Gate job' unless gates.length == 1

    gate_id, gate = gates.first
    errors << "unexpected CI Gate job ID: #{gate_id.inspect}" unless GATE_IDS.include?(gate_id)
    errors << 'CI Gate must use if: always()' unless expression(gate['if']) == 'always()'

    needs = gate['needs']
    needs = [needs] if needs.is_a?(String)
    unless needs.is_a?(Array) && !needs.empty? && needs.all? { |id| id.is_a?(String) } && needs.uniq == needs
      return errors << 'CI Gate must declare explicit, unique job IDs in needs'
    end

    unknown = needs - (jobs.keys - [gate_id])
    errors << "CI Gate needs invalid job IDs: #{unknown.inspect}" unless unknown.empty?

    uncovered = jobs.keys - needs - [gate_id]
    coverage_guard = expression(jobs.fetch('publish-coverage', {})['if'])
    # Do not infer event eligibility from arbitrary Actions expressions.
    if [MAIN_PUSH, "!cancelled() && needs.#{gate_id}.result == 'success' && #{MAIN_PUSH}"].include?(coverage_guard)
      uncovered.delete('publish-coverage')
    end
    errors << "CI Gate does not depend on: #{uncovered.sort.join(', ').inspect}" unless uncovered.empty?
    uses_contract = jobs.values.any? do |job|
      Array(job['steps']).any? { |step| step.is_a?(Hash) && step['uses'].to_s.start_with?(CONTRACT_PATH) }
    end
    errors.concat(result_maps(Array(gate['steps']), needs, uses_contract))
  rescue Psych::Exception, ArgumentError => error
    errors << "could not validate ci.yml: #{error.message.inspect}"
  end
end

if $PROGRAM_NAME == __FILE__
  workflows = File.join(ENV.fetch('GITHUB_WORKSPACE'), '.github', 'workflows')
  available = (CIContract::BASELINE + [CIContract::AUDIT]).select do |file|
    path = File.join(workflows, file)
    File.file?(path) && !File.symlink?(path)
  end
  source = File.read(File.join(workflows, 'ci.yml')) if available.include?('ci.yml')
  errors = CIContract.violations(source, available)
  if errors.empty?
    puts 'CI workflow contract passed.'
  else
    errors.each { |error| warn "CI workflow contract: #{error}" }
    exit 1
  end
end
 + "{{ needs.#{job}.result }}"
      errors << "CI Gate actual result for #{job} must read its own needs result" unless result == reference
    end
    expected.each do |job, result|
      next if %w[success skipped].include?(result)
      next if result.is_a?(String) && result.start_with?('(source, available)
    missing = BASELINE.reject { |file| available.include?(file) }
    errors = missing.map { |file| "missing .github/workflows/#{file}" }
    return errors unless available.include?('ci.yml')

    ci = parse(source)
    jobs = ci.is_a?(Hash) && ci['jobs']
    unless jobs.is_a?(Hash) && jobs.all? { |id, job| id.is_a?(String) && job.is_a?(Hash) }
      return errors << 'ci.yml must define a job mapping with string job IDs'
    end

    audit = jobs.fetch('workflow-audit', {})['uses']
    unless audit.is_a?(String) && (PINNED_AUDIT.match?(audit) ||
      (audit == LOCAL_AUDIT && available.include?(AUDIT)))
      errors << 'workflow-audit must call the SHA-pinned org audit (or an existing local audit during migration)'
    end

    gates = jobs.select do |_, job|
      job['name'] == 'CI Gate' || expression(job['name']) == BRANCH_SUMMARY
    end
    return errors << 'ci.yml must have exactly one recognizable CI Gate job' unless gates.length == 1

    gate_id, gate = gates.first
    errors << "unexpected CI Gate job ID: #{gate_id.inspect}" unless GATE_IDS.include?(gate_id)
    errors << 'CI Gate must use if: always()' unless expression(gate['if']) == 'always()'

    needs = gate['needs']
    needs = [needs] if needs.is_a?(String)
    unless needs.is_a?(Array) && !needs.empty? && needs.all? { |id| id.is_a?(String) } && needs.uniq == needs
      return errors << 'CI Gate must declare explicit, unique job IDs in needs'
    end

    unknown = needs - (jobs.keys - [gate_id])
    errors << "CI Gate needs invalid job IDs: #{unknown.inspect}" unless unknown.empty?

    uncovered = jobs.keys - needs - [gate_id]
    coverage_guard = expression(jobs.fetch('publish-coverage', {})['if'])
    # Do not infer event eligibility from arbitrary Actions expressions.
    if [MAIN_PUSH, "!cancelled() && needs.#{gate_id}.result == 'success' && #{MAIN_PUSH}"].include?(coverage_guard)
      uncovered.delete('publish-coverage')
    end
    errors << "CI Gate does not depend on: #{uncovered.sort.join(', ').inspect}" unless uncovered.empty?
    errors
  rescue Psych::Exception, ArgumentError => error
    errors << "could not validate ci.yml: #{error.message.inspect}"
  end
end

if $PROGRAM_NAME == __FILE__
  workflows = File.join(ENV.fetch('GITHUB_WORKSPACE'), '.github', 'workflows')
  available = (CIContract::BASELINE + [CIContract::AUDIT]).select do |file|
    path = File.join(workflows, file)
    File.file?(path) && !File.symlink?(path)
  end
  source = File.read(File.join(workflows, 'ci.yml')) if available.include?('ci.yml')
  errors = CIContract.violations(source, available)
  if errors.empty?
    puts 'CI workflow contract passed.'
  else
    errors.each { |error| warn "CI workflow contract: #{error}" }
    exit 1
  end
end
 + '{{') && result.end_with?('}}')

      errors << "CI Gate expected result for #{job} must be success, skipped, or an expression"
    end
    errors
  rescue JSON::ParserError, KeyError, TypeError, ArgumentError
    ['CI Gate expected and actual inputs must be valid JSON objects without duplicate job IDs']
  end

  def self.violations(source, available)
    missing = BASELINE.reject { |file| available.include?(file) }
    errors = missing.map { |file| "missing .github/workflows/#{file}" }
    return errors unless available.include?('ci.yml')

    ci = parse(source)
    jobs = ci.is_a?(Hash) && ci['jobs']
    unless jobs.is_a?(Hash) && jobs.all? { |id, job| id.is_a?(String) && job.is_a?(Hash) }
      return errors << 'ci.yml must define a job mapping with string job IDs'
    end

    audit = jobs.fetch('workflow-audit', {})['uses']
    unless audit.is_a?(String) && (PINNED_AUDIT.match?(audit) ||
      (audit == LOCAL_AUDIT && available.include?(AUDIT)))
      errors << 'workflow-audit must call the SHA-pinned org audit (or an existing local audit during migration)'
    end

    gates = jobs.select do |_, job|
      job['name'] == 'CI Gate' || expression(job['name']) == BRANCH_SUMMARY
    end
    return errors << 'ci.yml must have exactly one recognizable CI Gate job' unless gates.length == 1

    gate_id, gate = gates.first
    errors << "unexpected CI Gate job ID: #{gate_id.inspect}" unless GATE_IDS.include?(gate_id)
    errors << 'CI Gate must use if: always()' unless expression(gate['if']) == 'always()'

    needs = gate['needs']
    needs = [needs] if needs.is_a?(String)
    unless needs.is_a?(Array) && !needs.empty? && needs.all? { |id| id.is_a?(String) } && needs.uniq == needs
      return errors << 'CI Gate must declare explicit, unique job IDs in needs'
    end

    unknown = needs - (jobs.keys - [gate_id])
    errors << "CI Gate needs invalid job IDs: #{unknown.inspect}" unless unknown.empty?

    uncovered = jobs.keys - needs - [gate_id]
    coverage_guard = expression(jobs.fetch('publish-coverage', {})['if'])
    # Do not infer event eligibility from arbitrary Actions expressions.
    if [MAIN_PUSH, "!cancelled() && needs.#{gate_id}.result == 'success' && #{MAIN_PUSH}"].include?(coverage_guard)
      uncovered.delete('publish-coverage')
    end
    errors << "CI Gate does not depend on: #{uncovered.sort.join(', ').inspect}" unless uncovered.empty?
    errors
  rescue Psych::Exception, ArgumentError => error
    errors << "could not validate ci.yml: #{error.message.inspect}"
  end
end

if $PROGRAM_NAME == __FILE__
  workflows = File.join(ENV.fetch('GITHUB_WORKSPACE'), '.github', 'workflows')
  available = (CIContract::BASELINE + [CIContract::AUDIT]).select do |file|
    path = File.join(workflows, file)
    File.file?(path) && !File.symlink?(path)
  end
  source = File.read(File.join(workflows, 'ci.yml')) if available.include?('ci.yml')
  errors = CIContract.violations(source, available)
  if errors.empty?
    puts 'CI workflow contract passed.'
  else
    errors.each { |error| warn "CI workflow contract: #{error}" }
    exit 1
  end
end
