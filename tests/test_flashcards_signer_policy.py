import os
import re
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


WORKFLOWS = Path(__file__).resolve().parents[1] / '.github' / 'workflows'
OLD_SIGNER = 'jae-labs/flashcards/.github/workflows/release.yml'
MID_SIGNER = 'jae-labs/.github/.github/workflows/flashcards-release-attest.yml'
NEW_SIGNER = 'jae-labs/.github/.github/workflows/repo-flashcards-release-attest.yml'


def local_section(source, start, end):
    return textwrap.dedent(start + source.split(start, 1)[1].split(end, 1)[0])


class FlashcardsSignerPolicyTests(unittest.TestCase):
    def setUp(self):
        verify = (WORKFLOWS / 'reusable-ci-homebrew.yml').read_text(encoding='utf-8')
        release = (WORKFLOWS / 'repo-flashcards-release-attest.yml').read_text(encoding='utf-8')
        self.verifier = local_section(verify, '          release = re.fullmatch(', '          release_url = ')
        self.producer = local_section(release, '          import re\n', '          PY\n')
        self.verify_workflow = verify
        self.smoke = local_section(verify, '          smoke = ', '          PY\n')

    def signer(self, tag):
        namespace = {'re': re, 'tag': tag}
        exec(self.verifier, namespace)
        return namespace['signer']

    def central_version_allowed(self, tag):
        with patch.object(sys, 'argv', ['version-check', tag]):
            try:
                exec(self.producer, {})
            except SystemExit:
                return False
        return True

    def test_exact_signer_matches_the_producer_cutover(self):
        for tag, expected in {
            'v0.0.11': OLD_SIGNER,
            'v0.0.28': OLD_SIGNER,
            'v0.0.29': MID_SIGNER,
            'v0.0.37': MID_SIGNER,
            'v0.0.38': NEW_SIGNER,
            'v0.1.0': NEW_SIGNER,
        }.items():
            with self.subTest(tag=tag):
                self.assertEqual(self.signer(tag), expected)
                self.assertEqual(self.central_version_allowed(tag), expected in (MID_SIGNER, NEW_SIGNER))

    def test_malformed_tag_is_rejected(self):
        for tag in ('v0.0', 'latest', 'v0.0.29 ref'):
            with self.subTest(tag=tag):
                with self.assertRaises(SystemExit):
                    self.signer(tag)
                self.assertFalse(self.central_version_allowed(tag))

    def test_verifier_keeps_exact_release_and_runner_constraints(self):
        self.assertIn('if tag not in legacy_tags:', self.verify_workflow)
        self.assertIn('range(1, 11)', self.verify_workflow)
        self.assertIn('"--signer-workflow", signer,', self.verify_workflow)
        self.assertIn('"--source-ref", "refs/heads/main",', self.verify_workflow)
        self.assertIn('"--deny-self-hosted-runners",', self.verify_workflow)


    def verified_smoke(self, tag, base_tag, *, event="pull_request", base_sha="a" * 40):
        assets = [
            (f"https://github.com/jae-labs/flashcards/releases/download/{tag}/flashcards-darwin-{arch}", '"', char * 64)
            for arch, char in (("arm64", "b"), ("amd64", "c"))
        ]
        base_formula = "".join(
            f'      url "{url.replace(f"/{tag}/", f"/{base_tag}/")}"\n      sha256 "{digest}"\n'
            for url, _, digest in reversed(assets)
        )
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "outputs"
            with (
                patch.dict(os.environ, {"EVENT_NAME": event, "BASE_SHA": base_sha, "GITHUB_OUTPUT": str(output)}),
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout=base_formula)) as read_base,
            ):
                exec(self.smoke, {
                    "os": os,
                    "re": re,
                    "subprocess": subprocess,
                    "Path": Path,
                    "tag": tag,
                    "legacy_tags": {f"v0.0.{patch}" for patch in range(1, 11)},
                    "release_url": assets[0][0].rsplit("/", 1)[0],
                    "assets": assets,
                    "asset_lines": re.compile(r''' +url "([^"]+)"\n +sha256 (['"])([0-9a-f]{64})\2$''', re.M),
                })
            return output.read_text(), read_base.call_count

    def test_smoke_metadata_identifies_verified_stable_assets_by_architecture(self):
        output, reads = self.verified_smoke("v0.0.58", "v0.0.57")
        self.assertEqual(output, f"verified-smoke=v0.0.58:{'b' * 64}:{'c' * 64}\n")
        self.assertEqual(reads, 1)

    def test_smoke_does_not_run_on_unchanged_legacy_or_prerelease_assets(self):
        for tag, base_tag, event, expected_reads in (
            ("v0.0.58", "v0.0.58", "pull_request", 1),
            ("v0.0.10", "v0.0.9", "pull_request", 0),
            ("v0.0.58-rc1", "v0.0.57", "pull_request", 0),
            ("v0.0.58", "v0.0.57", "workflow_dispatch", 0),
        ):
            with self.subTest(tag=tag, event=event):
                output, reads = self.verified_smoke(tag, base_tag, event=event)
                self.assertEqual(output, "verified-smoke=not-applicable\n")
                self.assertEqual(reads, expected_reads)

    def test_native_selection_rejects_bad_metadata_and_matches_architecture(self):
        selector = local_section(
            self.verify_workflow,
            '          if [[ "$VERIFIED_RELEASE" == not-applicable ]]',
            '          cd "$(mktemp',
        )
        expected_lines = [
            'if [[ "$VERIFIED_RELEASE" == not-applicable ]]; then',
            '  echo "No changed, attested stable Flashcards asset to install."',
            '  exit 0',
            'fi',
            r'if [[ ! "$VERIFIED_RELEASE" =~ ^v[0-9]+\.[0-9]+\.[0-9]+:[0-9a-f]{64}:[0-9a-f]{64}$ ]]; then',
            '  echo "::error::Missing or invalid verified Flashcards metadata"',
            '  exit 1',
            'fi',
            'IFS=: read -r tag arm64 amd64 <<< "$VERIFIED_RELEASE"',
            'case "$(uname -m)" in',
            '  arm64) arch=arm64; digest=$arm64 ;;',
            '  x86_64) arch=amd64; digest=$amd64 ;;',
            '  *) echo "::error::Unsupported macOS runner architecture"; exit 1 ;;',
            'esac',
        ]
        # Only run the allowlisted validation/selection prefix: no brew or network steps.
        self.assertEqual(selector.strip().splitlines(), expected_lines)
        script = 'uname() { printf "%s\\n" "$QA_ARCH"; }\n' + selector
        script += '\nprintf "%s\\n" "$tag" "$arch" "$digest"\n'
        release = f"v0.0.58:{'b' * 64}:{'c' * 64}"

        for metadata, architecture, status, expected in (
            ("not-applicable", "arm64", 0, "No changed, attested stable Flashcards asset to install.\n"),
            ("", "x86_64", 1, "::error::Missing or invalid verified Flashcards metadata\n"),
            ("invalid", "x86_64", 1, "::error::Missing or invalid verified Flashcards metadata\n"),
            (release, "arm64", 0, f"v0.0.58\narm64\n{'b' * 64}\n"),
            (release, "x86_64", 0, f"v0.0.58\namd64\n{'c' * 64}\n"),
            (release, "unsupported", 1, "::error::Unsupported macOS runner architecture\n"),
        ):
            with self.subTest(metadata=metadata, architecture=architecture):
                result = subprocess.run(
                    ["bash", "--noprofile", "--norc", "-euo", "pipefail", "-c", script],
                    env={"PATH": os.defpath, "VERIFIED_RELEASE": metadata, "QA_ARCH": architecture},
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertEqual(result.stdout, expected)

    def test_smoke_cannot_ignore_an_invalid_pull_request_base(self):
        with self.assertRaisesRegex(SystemExit, "Missing pull request base"):
            self.verified_smoke("v0.0.58", "v0.0.57", base_sha="")


if __name__ == '__main__':
    unittest.main()
