import { pathToFileURL } from 'node:url'

const jobId = /^[a-zA-Z_][a-zA-Z0-9_-]*(?![\s\S])/
const expectedStatuses = new Set(['success', 'skipped'])
const actualStatuses = new Set(['success', 'skipped', 'failure', 'cancelled'])

function parseMap(json) {
  try {
    const value = JSON.parse(json)
    if (value !== null && typeof value === 'object' && !Array.isArray(value)) return value
  } catch {
    // Never print parse errors, which can include snippets of the input.
  }
  return null
}

export function checkResults(expectedJson, actualJson) {
  const expected = parseMap(expectedJson)
  const actual = parseMap(actualJson)
  if (!expected || !actual) return ['Expected and actual results must be JSON objects.']

  const jobs = Object.keys(expected)
  if (!jobs.length || jobs.some(id => !jobId.test(id) || !expectedStatuses.has(expected[id]))) {
    return ['Expected results must declare at least one valid job ID with status success or skipped.']
  }
  if (Object.keys(actual).some(id => !jobId.test(id))) {
    return ['Actual results contain an invalid job ID.']
  }

  const errors = []
  const extras = Object.keys(actual).filter(id => !Object.hasOwn(expected, id)).length
  if (extras) errors.push(`Actual results contain ${extras} job(s) not declared in the expected results.`)
  for (const id of jobs) {
    // GitHub renders a missing property as an empty string in a projected map.
    const value = Object.hasOwn(actual, id) ? actual[id] : undefined
    const status = value === undefined || value === null || value === '' ? 'missing'
      : actualStatuses.has(value) ? value : 'invalid'
    if (status !== expected[id]) errors.push(`${id}: expected ${expected[id]}, got ${status}.`)
  }
  return errors
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const errors = checkResults(process.env.CI_GATE_EXPECTED, process.env.CI_GATE_ACTUAL)
  for (const error of errors) console.error(`::error::${error}`)
  if (errors.length) process.exitCode = 1
  else console.log('All CI jobs matched their expected results.')
}
