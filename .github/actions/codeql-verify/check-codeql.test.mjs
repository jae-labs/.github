import test from 'node:test';
import assert from 'node:assert/strict';
import { scanState } from './check-codeql.mjs';

const sha = 'a'.repeat(40);
const revision = { sha, pr: 13 };
const run = { id: 2, head_sha: sha, path: 'dynamic/github-code-scanning/codeql',
  event: 'dynamic', head_branch: 'refs/pull/13/head', status: 'completed', conclusion: 'success' };
const result = { id: 3, name: 'CodeQL', head_sha: sha, app: { slug: 'github-advanced-security' },
  status: 'completed', conclusion: 'success' };

test('only the exact PR scan and official CodeQL result pass', () => {
  assert.equal(scanState([run], [result], revision), 'success');
  assert.match(scanState([{ ...run, head_branch: 'refs/pull/14/head' }], [result], revision), /waiting/);
  assert.match(scanState([run], [{ ...result, app: { slug: 'github-actions' } }], revision), /waiting/);
  assert.match(scanState([run], [{ ...result, head_sha: 'b'.repeat(40) }], revision), /waiting/);
});

test('missing, pending, skipped, failed or cancelled checks cannot pass', () => {
  assert.match(scanState([], [result], revision), /waiting/);
  assert.match(scanState([run, { ...run, id: 5, status: 'queued' }], [result], revision), /waiting/);
  for (const conclusion of ['skipped', 'failure', 'cancelled', 'timed_out', 'neutral']) {
    assert.throws(() => scanState([{ ...run, conclusion }], [result], revision));
    assert.throws(() => scanState([run], [{ ...result, conclusion }], revision));
  }
});

test('a PR result cannot substitute for a merge-group scan', () => {
  const ref = 'refs/heads/gh-readonly-queue/main/pr-13-abc';
  const group = { sha, ref };
  assert.match(scanState([run], [result], group), /waiting/);
  assert.equal(scanState([{ ...run, event: 'merge_group', head_branch: ref.slice(11) }], [result], group), 'success');
});
