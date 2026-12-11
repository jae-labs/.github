import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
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

test('CLI reports the baseline comparison and rejects additional findings', () => {
  const dir = mkdtempSync(join(tmpdir(), 'codeql-delta-test-'));
  const cli = fileURLToPath(new URL('./compare-codeql.mjs', import.meta.url));
  const baseline = join(dir, 'baseline.sarif');
  const candidate = join(dir, 'candidate.sarif');
  try {
    writeFileSync(baseline, JSON.stringify(sarif([violation])));
    writeFileSync(candidate, JSON.stringify(sarif([violation])));
    const clean = spawnSync(process.execPath, [cli, baseline, candidate], { encoding: 'utf8' });
    assert.equal(clean.status, 0);
    assert.equal(clean.stderr, '');
    assert.match(clean.stdout, /No new High\/Critical CodeQL findings\./);

    writeFileSync(candidate, JSON.stringify(sarif([violation, violation])));
    const increased = spawnSync(process.execPath, [cli, baseline, candidate], { encoding: 'utf8' });
    assert.equal(increased.status, 1);
    assert.match(increased.stderr, /1 new High\/Critical CodeQL finding/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
