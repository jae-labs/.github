import test from 'node:test';
import assert from 'node:assert/strict';
import { newHighFindings } from './compare-codeql.mjs';

const violation = { ruleId: 'actions/pinned', partialFingerprints: { primaryLocationLineHash: 'abc:1' },
  locations: [{ physicalLocation: { artifactLocation: { uri: '.github/workflows/ci.yml' } } }] };
const sarif = (results, severity = '8.0') => ({ version: '2.1.0', runs: [{
  tool: { driver: { rules: [{ id: violation.ruleId, properties: {
    tags: ['security'], 'security-severity': severity } }] } }, results,
}] });

test('preserves identical debt and blocks new or duplicate High/Critical findings', () => {
  assert.equal(newHighFindings(sarif([violation]), sarif([violation])), 0);
  assert.equal(newHighFindings(sarif([]), sarif([violation], '7.0')), 1);
  assert.equal(newHighFindings(sarif([violation]), sarif([violation, violation], '9.5')), 1);
  assert.equal(newHighFindings(sarif([]), sarif([violation], '6.9')), 0);
});

test('rejects malformed or incomplete reports instead of reporting clean', () => {
  const base = sarif([]);
  assert.throws(() => newHighFindings(base, {}));
  assert.throws(() => newHighFindings(base, sarif([{ ...violation, ruleId: 'absent' }])));
  assert.throws(() => newHighFindings(base, sarif([{ ...violation, partialFingerprints: {} }])));
});
