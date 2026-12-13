import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { checkResults } from './check-results.mjs'

const run = (expected, actual) => checkResults(JSON.stringify(expected), JSON.stringify(actual))

test('accepts green jobs and declared skips', () => {
  const statuses = { checks: 'success', 'security-delta': 'skipped' }
  assert.deepEqual(run(statuses, statuses), [])
})

test('reports all distinct job failures instead of stopping at the first', () => {
  assert.deepEqual(
    run(
      { failed: 'success', cancelled: 'success', skipped: 'success', missing: 'success' },
      { failed: 'failure', cancelled: 'cancelled', skipped: 'skipped' },
    ),
    [
      'failed: expected success, got failure.',
      'cancelled: expected success, got cancelled.',
      'skipped: expected success, got skipped.',
      'missing: expected success, got missing.',
    ],
  )
})

test('rejects projected missing values and unexpected success', () => {
  assert.deepEqual(run({ checks: 'success' }, { checks: '' }), ['checks: expected success, got missing.'])
  assert.deepEqual(run({ checks: 'skipped' }, { checks: null }), ['checks: expected skipped, got missing.'])
  assert.deepEqual(run({ checks: 'skipped' }, { checks: 'success' }), ['checks: expected skipped, got success.'])
})

test('rejects extra jobs, including inherited-property names', () => {
  assert.deepEqual(run(
    { checks: 'success' }, { checks: 'success', constructor: 'success' },
  ), ['Actual results contain 1 job(s) not declared in the expected results.'])
})

test('rejects invalid input without echoing raw keys, values or outputs', () => {
  const marker = 'DO-NOT-PRINT-ME'
  const errors = [
    checkResults(`{${marker}`, '{}'),
    run([], {}),
    run({}, {}),
    run({ checks: 'failure' }, {}),
    run({ 'evil\n': 'success' }, {}),
    run({ checks: 'success' }, { 'evil\n': 'success' }),
    run({ checks: 'success' }, { checks: { outputs: { token: marker } } }),
    run({ checks: 'success' }, { checks: marker }),
  ]
  assert.ok(errors.every(error => error.length))
  assert.doesNotMatch(JSON.stringify(errors), new RegExp(marker))
})

test('CLI reports via Actions annotations and sets failure exit code', () => {
  const script = fileURLToPath(new URL('./check-results.mjs', import.meta.url))
  const result = spawnSync(process.execPath, [script], {
    encoding: 'utf8',
    env: { CI_GATE_EXPECTED: '{"checks":"success"}', CI_GATE_ACTUAL: '{"checks":"cancelled"}' },
  })
  assert.equal(result.status, 1)
  assert.match(result.stderr, /::error::checks: expected success, got cancelled\./)
})

test('rejects matching forbidden expected and actual statuses', () => {
  for (const status of ['failure', 'cancelled']) {
    assert.deepEqual(run({ checks: status }, { checks: status }), [
      'Expected results must declare at least one valid job ID with status success or skipped.',
    ])
  }
  const script = fileURLToPath(new URL('./check-results.mjs', import.meta.url))
  const result = spawnSync(process.execPath, [script], {
    encoding: 'utf8',
    env: { CI_GATE_EXPECTED: '{"checks":"failure"}', CI_GATE_ACTUAL: '{"checks":"failure"}' },
  })
  assert.equal(result.status, 1)
  assert.match(result.stderr, /::error::Expected results must declare/)
  assert.doesNotMatch(result.stdout, /All CI jobs matched/)
})

test('CLI reports successful validation without annotations', () => {
  const script = fileURLToPath(new URL('./check-results.mjs', import.meta.url))
  const result = spawnSync(process.execPath, [script], {
    encoding: 'utf8',
    env: { CI_GATE_EXPECTED: '{"checks":"success"}', CI_GATE_ACTUAL: '{"checks":"success"}' },
  })
  assert.equal(result.status, 0)
  assert.equal(result.stderr, '')
  assert.match(result.stdout, /All CI jobs matched their expected results\./)
})
