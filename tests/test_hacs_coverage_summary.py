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
    def summarize(self, files, totals):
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
            subprocess.run(['bash', '-c', script], cwd=directory, check=True, env={
                **os.environ, 'GITHUB_STEP_SUMMARY': str(output),
            })
            return output.read_text(encoding='utf-8')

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


if __name__ == '__main__':
    unittest.main()
