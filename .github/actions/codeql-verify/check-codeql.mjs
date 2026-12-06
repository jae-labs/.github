import { readFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';
import { setTimeout as sleep } from 'node:timers/promises';

const shaPattern = /^[a-f0-9]{40}$/;
const managedPath = 'dynamic/github-code-scanning/codeql';

export function scanState(runs, checks, revision) {
  const relevantRuns = runs.filter(run =>
    run.head_sha === revision.sha &&
    run.path === managedPath &&
    (revision.pr
      ? run.event === 'dynamic' && run.head_branch === 'refs/pull/' + revision.pr + '/head'
      : ['dynamic', 'merge_group'].includes(run.event) &&
        [revision.ref, revision.ref.replace(/^refs\/heads\//, '')].includes(run.head_branch)));
  const scan = relevantRuns.sort((a, b) => b.id - a.id)[0];
  const result = checks.filter(check =>
    check.head_sha === revision.sha &&
    check.name === 'CodeQL' && check.app?.slug === 'github-advanced-security')
    .sort((a, b) => b.id - a.id)[0];
  if (!scan || scan.status !== 'completed') return 'waiting for the current CodeQL workflow';
  if (scan.conclusion !== 'success') throw new Error('CodeQL workflow: ' + scan.conclusion);
  if (!result || result.status !== 'completed') return 'waiting for the CodeQL result';
  if (result.conclusion !== 'success') throw new Error('CodeQL result: ' + result.conclusion);
  return 'success';
}

async function main() {
  const name = process.env.GITHUB_EVENT_NAME;
  const event = JSON.parse(await readFile(process.env.GITHUB_EVENT_PATH, 'utf8'));
  const revision = name === 'pull_request'
    ? { sha: event.pull_request?.head?.sha, pr: event.number }
    : { sha: event.merge_group?.head_sha, ref: event.merge_group?.head_ref };
  if (!shaPattern.test(revision.sha) ||
      (name === 'pull_request' ? !Number.isSafeInteger(revision.pr)
        : name !== 'merge_group' || !revision.ref?.startsWith('refs/heads/gh-readonly-queue/') ||
          revision.sha !== process.env.GITHUB_SHA)) {
    throw new Error('No valid PR or merge-group revision.');
  }

  const repo = process.env.GITHUB_REPOSITORY;
  if (!/^jae-labs\/[a-z0-9._-]+$/.test(repo)) throw new Error('Unexpected repository.');
  async function get(path) {
    const response = await fetch('https://api.github.com/repos/' + repo + '/' + path, {
      headers: {
        Authorization: 'Bearer ' + process.env.GH_TOKEN,
        Accept: 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
      },
      redirect: 'error',
      signal: AbortSignal.timeout(10000),
    });
    if (!response.ok) throw new Error('GitHub API status ' + response.status);
    return response.json();
  }

  for (let attempt = 0; attempt < 48; attempt++) {
    const [runs, checks] = await Promise.all([
      get('actions/runs?head_sha=' + revision.sha + '&per_page=100'),
      get('commits/' + revision.sha + '/check-runs?check_name=CodeQL&per_page=100'),
    ]);
    if (!Array.isArray(runs.workflow_runs) || !Array.isArray(checks.check_runs) ||
        runs.total_count > runs.workflow_runs.length || checks.total_count > checks.check_runs.length) {
      throw new Error('GitHub returned an incomplete check listing.');
    }
    const state = scanState(runs.workflow_runs, checks.check_runs, revision);
    if (state === 'success') {
      console.log('CodeQL passed for the exact revision.');
      return;
    }
    if (attempt % 6 === 0) console.log(state);
    await sleep(10000);
  }
  throw new Error('No successful CodeQL result before the deadline.');
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  await main();
}
