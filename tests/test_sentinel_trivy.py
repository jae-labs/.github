"""Test the source scan's file selection without downloading scanners or databases."""

import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/repo-sentinel-scan.yml'
FIXTURES = [f'target/tests/fixtures/apps/local/{name}/Dockerfile.aarch64' for name in ('example', 'example_image', 'ssh')]
NANO = 'target/ssh/rootfs/usr/share/nano/Dockerfile.nanorc'


class TrivySelectionTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for path in [*FIXTURES, NANO]:
            file = self.root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()

    def selection(self, repo):
        block = WORKFLOW.read_text().split('- name: Scan dependencies and configuration', 1)[1]
        script = textwrap.dedent(block.split('run: |', 1)[1].split('      - name:', 1)[0])
        capture = (
            "trivy() { printf '%s\\n' \"$@\" > arguments; }\n"
            "sha256sum() {\n"
            "  if [[ \"$*\" == *\"--check\"* ]]; then\n"
            "    python3 -c 'import hashlib, sys; "
            "rows = [l.rstrip(\"\\n\").split(\"  \", 1) for l in sys.stdin]; "
            "sys.exit(0 if all(hashlib.sha256(open(p, \"rb\").read()).hexdigest() == d for d, p in rows) else 1)'\n"
            "  else\n"
            "    command sha256sum \"$@\"\n"
            "  fi\n"
            "}"
        )
        subprocess.run(
            ['bash', '-c', capture + '\n' + script],
            cwd=self.root, env=dict(os.environ, TARGET_REPO=repo, SKIP_DIRS='[]'), check=True, capture_output=True,
        )
        args = (self.root / 'arguments').read_text().splitlines()
        self.assertEqual(args[0], 'fs')
        self.assertEqual(args[-1], 'target')
        self.assertIn('vuln,misconfig', args)
        self.assertNotIn('--skip-dirs', args)
        return [args[i + 1] for i, arg in enumerate(args) if arg == '--skip-files']

    def test_only_empty_supervisor_fixtures_are_skipped(self):
        baseline = ['**/*.dockerignore']
        self.assertEqual(self.selection('home-assistant/supervisor'), baseline + FIXTURES)
        self.assertEqual(self.selection('other/supervisor'), baseline)
        self.assertEqual(self.selection('hassio-addons/app-ssh'), baseline)
        (self.root / FIXTURES[0]).write_text('FROM example:latest')
        link = self.root / FIXTURES[1]
        link.unlink()
        link.symlink_to(self.root / FIXTURES[2])
        self.assertEqual(self.selection('home-assistant/supervisor'), baseline + FIXTURES[2:])
