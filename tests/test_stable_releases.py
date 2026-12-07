import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / ".github/actions/stable-releases/check.py"
spec = importlib.util.spec_from_file_location("stable_releases", SCRIPT)
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


class ParsersTest(unittest.TestCase):
    def test_explicit_npm_versions_and_aliases(self):
        manifest = {
            "dependencies": {
                "regular": "1.2.3+canary",
                "alias": "npm:@example/real@^1.0.0-rc.2",
                "range": ">=1.0.0-beta.3 <2.0.0",
                "url": "https://example.com/1.2.3-dev.tgz",
            },
            "peerDependencies": {"peer": "^3.0.0 || ^4.0.0-canary.2"},
        }
        self.assertEqual(list(policy.npm_manifest(json.dumps(manifest))), [
            ("@example/real", "1.0.0-rc.2"),
            ("range", "1.0.0-beta.3"),
            ("peer", "4.0.0-canary.2"),
        ])

    def test_npm_nested_versions_and_workspaces(self):
        data = {"lockfileVersion": 3, "packages": {
            "": {"version": "1.0.0-alpha"},
            "packages/example": {"version": "1.0.0-alpha"},
            "node_modules/example": {"link": True},
            "node_modules/a": {"version": "4.0.0"},
            "node_modules/a/node_modules/@scope/b": {"version": "2.0.0-dev.202"},
        }}
        self.assertEqual(list(policy.npm_lock(json.dumps(data))), [("@scope/b", "2.0.0-dev.202")])

    def test_pnpm_snapshots_are_not_double_counted(self):
        content = """
lockfileVersion: '9.0'
packages:
  '@scope/pkg@2.0.0-rc.1': {}
  'package@1.2.3': {}
snapshots:
  '@scope/pkg@2.0.0-rc.1(package@1.2.3)': {}
"""
        self.assertEqual(list(policy.pnpm_lock(content)), [("@scope/pkg", "2.0.0-rc.1")])

    def test_pnpm_rejects_malformed_and_unsupported_inputs(self):
        for content in ("lockfileVersion: [", "lockfileVersion: '6.0'"):
            with self.subTest(content=content), self.assertRaises(ValueError):
                list(policy.pnpm_lock(content))

    def test_uv_pep440(self):
        content = """
version = 1
[[package]]
name = "Package_Name"
version = "1!1.2.3RC2.post1"
[[package]]
name = "maintenance"
version = "2.0.post1"
[[package]]
name = "development"
version = "2.0.post1.dev2"
"""
        self.assertEqual(list(policy.uv_lock(content)), [
            ("package-name", "1!1.2.3RC2.post1"),
            ("development", "2.0.post1.dev2"),
        ])

    def test_go_requires_replacements_and_pseudo_versions(self):
        content = """
go 1.24.0
toolchain go1.25rc2
require (
    example.org/dependency v1.2.3-rc.1 // indirect
    example.org/pseudo v0.0.0-20260102112233-a012b345c678
    example.org/pseudo2 v1.2.3-0.20260102112233-a012b345c678
    example.org/pseudo3 v1.2.3-rc.1.0.20260102112233-a012b345c678
)
replace (
    example.org/dependency => example.org/fork v1.2.3-beta.1
    example.org/local => ./path
)
"""
        self.assertEqual(list(policy.go_mod(content)), [
            ("Go", "1.25rc2"),
            ("example.org/dependency", "v1.2.3-rc.1"),
            ("example.org/fork", "v1.2.3-beta.1"),
        ])


class ComparisonTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.git("init", "-q")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "Test")
        self.write("package.json", json.dumps({"dependencies": {"old": "1.0.0-beta.1"}}))
        self.base = self.commit()

    def git(self, *args):
        return subprocess.check_output(["git", "-C", self.repo, *args], text=True).strip()

    def write(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "test fixture")
        return self.git("rev-parse", "HEAD")

    def check(self, candidate):
        return subprocess.run(
            [sys.executable, SCRIPT, "--repo", self.repo,
             "--base", self.base, "--candidate", candidate],
            text=True, capture_output=True,
        )

    def test_stable_and_unchanged_are_allowed(self):
        self.write("package.json", json.dumps({
            "dependencies": {"old": "1.0.0-beta.1", "safe": "2.0.0"}
        }))
        result = self.check(self.commit())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("New prereleases: 0; unchanged: 1", result.stdout)

    def test_changed_prerelease_blocks(self):
        self.write("package.json", json.dumps({"dependencies": {"old": "1.0.0-beta.2"}}))
        result = self.check(self.commit())
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("1.0.0-beta.2", result.stdout)
        self.assertNotIn("beta.1", result.stdout)

    def test_tool_prerelease_and_invalid_lock_fail(self):
        self.write(".terraform-version", "1.2.3-rc1\n")
        self.assertEqual(self.check(self.commit()).returncode, 1)
        self.write("package-lock.json", "{")
        result = self.check(self.commit())
        self.assertEqual(result.returncode, 2)
        self.assertIn("invalid or unsupported dependency input", result.stderr)

    def test_symlink_input_fails_without_reading_target(self):
        (self.repo / "uv.lock").symlink_to("/not/a/fixture")
        result = self.check(self.commit())
        self.assertEqual(result.returncode, 2)
        self.assertIn("not a regular file", result.stderr)


if __name__ == "__main__":
    unittest.main()
