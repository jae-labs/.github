"""Verify the HACS workflow reports line and branch coverage independently."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest

WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/reusable-ci-hacs.yml'


def counts(lines, covered_lines, branches, covered_branches):
    return {
        'num_statements': lines,
        'covered_lines': covered_lines,
        'num_branches': branches,
        'covered_branches': covered_branches,
    }


class HACSCoverageSummaryTests(unittest.TestCase):
    def run_summary(self, files, totals, initial_summary=''):
        source = WORKFLOW.read_text(encoding='utf-8')
        step = source.split('name: Summarize line and branch coverage\n', 1)[1]
        script = textwrap.dedent(step.split('run: |\n', 1)[1].split('\n      - name:', 1)[0])
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            coverage = directory / 'coverage'
            coverage.mkdir()
            (coverage / 'coverage.json').write_text(json.dumps({
                'files': {path: {'summary': summary} for path, summary in files.items()},
                'totals': totals,
            }), encoding='utf-8')
            output = directory / 'summary'
            output.write_text(initial_summary, encoding='utf-8')
            completed = subprocess.run(
                ['bash', '-c', script], cwd=directory, check=False,
                capture_output=True, text=True, env={
                    **os.environ, 'GITHUB_STEP_SUMMARY': str(output),
                },
            )
            return completed, output.read_text(encoding='utf-8')

    def summarize(self, files, totals):
        completed, summary = self.run_summary(files, totals)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return summary

    def test_line_and_branch_percentages_use_separate_denominators(self):
        summary = self.summarize({
            'custom_components/example/__init__.py': counts(6, 6, 0, 0),
            'custom_components/example/client.py': counts(2, 1, 4, 1),
        }, counts(8, 7, 4, 1))
        self.assertIn('| File | Line coverage | Branch coverage |', summary)
        self.assertIn('| custom_components/example/__init__.py | 100.0% | N/A |', summary)
        self.assertIn('| custom_components/example/client.py | 50.0% | 25.0% |', summary)
        self.assertIn('| **Total** | 87.5% | 25.0% |', summary)

    def test_empty_denominators_are_not_reported_as_perfect_coverage(self):
        summary = self.summarize({
            'custom_components/example/empty.py': counts(0, 0, 0, 0),
        }, counts(0, 0, 0, 0))
        self.assertIn('| custom_components/example/empty.py | N/A | N/A |', summary)
        self.assertIn('| **Total** | N/A | N/A |', summary)

    def test_zero_covered_counts_with_positive_denominators_are_zero_percent(self):
        summary = self.summarize({
            'custom_components/example/client.py': counts(2, 0, 4, 0),
        }, counts(2, 0, 4, 0))
        self.assertIn('| **Total** | 0.0% | 0.0% |', summary)

    def test_invalid_counts_leave_the_existing_summary_untouched(self):
        valid = counts(2, 1, 4, 1)
        missing_branch_count = {key: value for key, value in valid.items()
                                if key != 'covered_branches'}
        cases = (
            ('line', counts(2, 3, 4, 1)),
            ('branch', counts(2, 1, 0, 1)),
            ('line', counts(2, -1, 4, 1)),
            ('line', counts(2, True, 4, 1)),
            ('branch', missing_branch_count),
        )
        path = 'custom_components/example/client.py'
        original = 'Earlier summary section\n'
        for metric, malformed in cases:
            for location in ('file', 'total'):
                with self.subTest(metric=metric, location=location, counters=malformed):
                    completed, summary = self.run_summary(
                        {path: malformed if location == 'file' else valid},
                        malformed if location == 'total' else valid,
                        initial_summary=original,
                    )
                    self.assertNotEqual(completed.returncode, 0)
                    self.assertIn(f'Invalid {metric} coverage counts', completed.stderr)
                    self.assertEqual(summary, original)


if __name__ == '__main__':
    unittest.main()
