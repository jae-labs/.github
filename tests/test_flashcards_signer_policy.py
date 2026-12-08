import re
import sys
import textwrap
import unittest
from pathlib import Path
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


if __name__ == '__main__':
    unittest.main()
