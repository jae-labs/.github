"""Run the native Homebrew smoke step against local, synthetic commands."""

import os
import shutil
import subprocess
import textwrap
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/reusable-ci-homebrew.yml'
FORMULA = 'ci/verified-smoke/flashcards-verified-smoke'
TAG = 'v1.2.3'
ARM_DIGEST = 'a' * 64
INTEL_DIGEST = 'b' * 64


class HomebrewSmokeTests(unittest.TestCase):
    def run_smoke(self, uname, version_output='flashcards version fixture-version', version_status=0):
        source = WORKFLOW.read_text(encoding='utf-8')
        smoke_step = source.split('      - name: Smoke-test the verified Flashcards package\n', 1)[1]
        script = textwrap.dedent(smoke_step.split('        run: |\n', 1)[1].split('\n      - ', 1)[0])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / 'bin'
            formula_dir = root / 'tap/Formula'
            install_bin = root / 'prefix/bin'
            for directory in (bin_dir, formula_dir, install_bin):
                directory.mkdir(parents=True)
            for name in ('cat', 'mktemp'):
                executable = shutil.which(name, path=os.defpath)
                self.assertIsNotNone(executable, name)
                (bin_dir / name).symlink_to(executable)

            stubs = {
                bin_dir / 'uname': '#!/bin/sh\n[ "$*" = "-m" ] || exit 99\nprintf "%s\\n" "$FIXTURE_ARCH"\n',
                bin_dir / 'brew': """#!/bin/sh
set -eu
printf 'brew %s\\n' "$*" >> "$FIXTURE_ROOT/calls"
case "$*" in
  'tap-new ci/verified-smoke --no-git') ;;
  'trust --formula ci/verified-smoke/flashcards-verified-smoke') ;;
  'install --formula ci/verified-smoke/flashcards-verified-smoke') ;;
  '--repository ci/verified-smoke') printf '%s\\n' "$FIXTURE_ROOT/tap" ;;
  '--prefix ci/verified-smoke/flashcards-verified-smoke') printf '%s\\n' "$FIXTURE_ROOT/prefix" ;;
  *) exit 99 ;;
esac
""",
                install_bin / 'flashcards': """#!/bin/sh
set -eu
printf 'flashcards %s\\n' "$*" >> "$FIXTURE_ROOT/calls"
[ "$#" -eq 1 ] && [ "$1" = "--version" ] || exit 99
printf '%s\\n' "$FIXTURE_VERSION_OUTPUT"
exit "$FIXTURE_VERSION_STATUS"
""",
            }
            for path, content in stubs.items():
                path.write_text(content, encoding='utf-8')
                path.chmod(0o755)
            bash = shutil.which('bash', path=os.defpath)
            self.assertIsNotNone(bash)
            result = subprocess.run(
                [bash, '-c', script],
                cwd=root,
                env={
                    'PATH': str(bin_dir),
                    'HOME': str(root),
                    'RUNNER_TEMP': str(root),
                    'VERIFIED_RELEASE': f'{TAG}:{ARM_DIGEST}:{INTEL_DIGEST}',
                    'FIXTURE_ROOT': str(root),
                    'FIXTURE_ARCH': uname,
                    'FIXTURE_VERSION_OUTPUT': version_output,
                    'FIXTURE_VERSION_STATUS': str(version_status),
                },
                text=True,
                capture_output=True,
                timeout=10,
            )
            formula = (formula_dir / 'flashcards-verified-smoke.rb').read_text(encoding='utf-8')
            calls = (root / 'calls').read_text(encoding='utf-8').splitlines()
            return result, formula, calls

    def test_installs_generated_formula_for_each_architecture_and_runs_installed_binary(self):
        for uname, arch, digest in (('arm64', 'arm64', ARM_DIGEST), ('x86_64', 'amd64', INTEL_DIGEST)):
            with self.subTest(uname=uname):
                result, formula, calls = self.run_smoke(uname)
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                artifact = f'flashcards-darwin-{arch}'
                expected_url = f'https://github.com/jae-labs/flashcards/releases/download/{TAG}/{artifact}'
                self.assertIn(f'url "{expected_url}"', formula)
                self.assertIn(f'sha256 "{digest}"', formula)
                self.assertIn(f'bin.install "{artifact}" => "flashcards"', formula)
                self.assertEqual(calls, [
                    'brew tap-new ci/verified-smoke --no-git',
                    'brew --repository ci/verified-smoke',
                    f'brew trust --formula {FORMULA}',
                    f'brew install --formula {FORMULA}',
                    f'brew --prefix {FORMULA}',
                    'flashcards --version',
                ])
                self.assertEqual(result.stdout.strip(), 'flashcards version fixture-version')

    def test_successful_binary_with_malformed_version_output_fails_smoke(self):
        result, _, calls = self.run_smoke('arm64', version_output='flashcards ready')
        self.assertEqual(calls[-1], 'flashcards --version')
        self.assertEqual(result.returncode, 1)
        self.assertIn('Installed Flashcards did not report a version', result.stdout)

    def test_failed_binary_with_valid_version_output_fails_smoke(self):
        result, _, calls = self.run_smoke('arm64', version_status=23)
        self.assertEqual(calls[-1], 'flashcards --version')
        self.assertEqual(result.returncode, 23)
        self.assertNotIn('flashcards version fixture-version', result.stdout)
