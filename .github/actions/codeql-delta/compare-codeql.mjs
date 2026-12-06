import { readFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';

export function inventory(report) {
  if (report?.version !== '2.1.0' || !Array.isArray(report.runs) || !report.runs.length)
    throw new Error('Missing CodeQL SARIF runs.');
  const counts = new Map();
  for (const run of report.runs) {
    if (!Array.isArray(run.results) ||
        run.invocations?.some(invocation => invocation.executionSuccessful === false))
      throw new Error('CodeQL did not complete successfully.');
    const rules = new Map();
    for (const component of [run.tool?.driver, ...(run.tool?.extensions ?? [])]) {
      for (const rule of component?.rules ?? []) {
        const severity = rule.properties?.['security-severity'];
        const security = rule.properties?.tags?.includes('security');
        const score = severity == null ? null : Number(severity);
        if (!rule.id || (score !== null && (!Number.isFinite(score) || score < 0 || score > 10)) ||
            (security && score === null))
          throw new Error('Unclassified CodeQL rule.');
        if (rules.has(rule.id) && rules.get(rule.id) !== score)
          throw new Error('Conflicting CodeQL rule severity.');
        rules.set(rule.id, score);
      }
    }
    for (const item of run.results) {
      if (!rules.has(item.ruleId)) throw new Error('CodeQL result missing rule metadata.');
      if ((rules.get(item.ruleId) ?? 0) < 7) continue;
      const location = item.locations?.[0]?.physicalLocation?.artifactLocation;
      const uri = location?.uri ?? run.artifacts?.[location?.index]?.location?.uri;
      const fingerprint = item.partialFingerprints?.primaryLocationLineHash;
      if (!uri || !fingerprint || uri.startsWith('/') || /^[a-z]+:/i.test(uri))
        throw new Error('High-severity CodeQL result missing a stable source fingerprint.');
      const key = JSON.stringify([item.ruleId, uri.replace(/^\.\//, ''), fingerprint]);
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
  }
  return counts;
}

export function newHighFindings(base, candidate) {
  const prior = inventory(base);
  let count = 0;
  for (const [key, occurrences] of inventory(candidate))
    count += Math.max(0, occurrences - (prior.get(key) ?? 0));
  return count;
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  const [base, candidate] = await Promise.all(process.argv.slice(2).map(async path =>
    JSON.parse(await readFile(path, 'utf8'))));
  const newFindings = newHighFindings(base, candidate);
  if (newFindings) throw new Error(newFindings + ' new High/Critical CodeQL finding(s).');
  console.log('No new High/Critical CodeQL findings.');
}
