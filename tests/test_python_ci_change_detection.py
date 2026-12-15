"""Exercise the shared Python CI path classifier against real Git changes."""
import os
from pathlib import Path
import subprocess
import tempfile
import sys
import unittest

CLASSIFIER = Path(__file__).resolve().parents[1] / ".github/actions/ci-scope/scope.py"


class TestPythonCIChangeDetection(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.git('init', '-q')
        self.git('config', 'user.email', 'fixture@example.invalid')
        self.git('config', 'user.name', 'Fixture')
        self.git('commit', '--allow-empty', '-qm', 'base')
        self.base = self.git('rev-parse', 'HEAD').strip()

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.directory, text=True)

    def change(self, name):
        path = self.directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('fixture\n', encoding='utf-8')
        self.git('add', name)
        self.git('commit', '-qm', 'change')

    def classify(self, opt_in=False, event='pull_request'):
        output = self.directory / 'output'
        output.unlink(missing_ok=True)
        subprocess.run([sys.executable, '-I', str(CLASSIFIER)], cwd=self.directory, check=True, env={
            **os.environ, 'CODEQL_LANGUAGES': '[]', 'ALL_MODULES': '[]', 'GITHUB_OUTPUT': str(output), 'BASE_SHA': self.base,
            'EVENT_NAME': event, 'RUN_CHECKS_ON_DOCS': str(opt_in).lower(),
        })
        return output.read_text(encoding='utf-8').splitlines()[0]

    def test_markdown_only_changes_preserve_default_skip_but_opt_in_runs_checks(self):
        self.change('skills/example/SKILL.md')
        self.assertEqual(self.classify(), 'code=false')
        self.assertEqual(self.classify(opt_in=True), 'code=true')

    def test_source_changes_always_run_checks(self):
        self.change('src/example.py')
        self.assertEqual(self.classify(), 'code=true')
        self.assertEqual(self.classify(opt_in=True), 'code=true')

    def test_empty_diff_and_non_pr_run_checks(self):
        self.assertEqual(self.classify(), 'code=true')
        self.change('README.md')
        self.assertEqual(self.classify(event='workflow_dispatch'), 'code=true')

    def test_deleted_source_and_newline_rename(self):
        self.change('src/old\npath.py')
        self.base = self.git('rev-parse', 'HEAD').strip()
        self.git('mv', 'src/old\npath.py', 'README.md')
        self.git('commit', '-qm', 'rename')
        self.assertEqual(self.classify(), 'code=true')
        self.change('src/another.py')
        self.base = self.git('rev-parse', 'HEAD').strip()
        self.git('rm', 'src/another.py')
        self.git('commit', '-qm', 'delete')
        self.assertEqual(self.classify(), 'code=true')
