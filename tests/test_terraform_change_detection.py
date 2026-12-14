"""Run Terraform's PR path classifier against synthetic Git renames."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/reusable-ci-terraform.yml"
MODULES = ["cloudflare", "oci"]


class TestTerraformChangeDetection(unittest.TestCase):
    def assert_rename(self, source, destination, expected_validate):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            home = directory / "home"
            home.mkdir()
            env = {"HOME": str(home), "PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1"}

            def git(*args):
                return subprocess.check_output(["git", *args], cwd=directory, env=env, text=True).strip()

            git("init", "-q")
            git("config", "user.email", "fixture@example.invalid")
            git("config", "user.name", "Fixture")
            git("config", "diff.renames", "true")
            for path in (source, destination):
                (directory / path).parent.mkdir(parents=True, exist_ok=True)
            (directory / source).write_text("# Synthetic fixture\n", encoding="utf-8")
            git("add", source)
            git("commit", "-qm", "base")
            base = git("rev-parse", "HEAD")
            git("mv", source, destination)
            git("commit", "-qm", "move")
            self.assertEqual(git("diff", "--name-status", f"{base}...HEAD"), f"R100\t{source}\t{destination}")

            content = WORKFLOW.read_text(encoding="utf-8")
            step = content.split("        id: detect\n", 1)[1]
            run_block = step.split("run: |\n", 1)[1].split("\n          PY", 1)[0] + "\n          PY\n"
            output = directory / "output"
            subprocess.run(
                ["bash", "-c", textwrap.dedent(run_block)],
                cwd=directory,
                env=env | {
                    "ALL_MODULES": json.dumps(MODULES),
                    "BASE_SHA": base,
                    "EVENT_NAME": "pull_request",
                    "GITHUB_OUTPUT": str(output),
                },
                check=True,
                timeout=10,
            )
            values = dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())
            self.assertEqual(json.loads(values["modules"]), expected_validate)
            self.assertEqual(values["run_validate"], str(bool(expected_validate)).lower())
            self.assertEqual(values["tf"], str(bool(expected_validate)).lower())

    def test_move_between_roots_checks_both(self):
        self.assert_rename("cloudflare/demo.tf", "oci/demo.tf", MODULES)

    def test_move_into_root_checks_destination(self):
        self.assert_rename("notes/demo.txt", "oci/demo.tf", ["oci"])

    def test_move_out_of_root_checks_source(self):
        self.assert_rename("oci/demo.tf", "notes/demo.txt", ["oci"])

    def test_non_terraform_move_stays_skipped(self):
        self.assert_rename("notes/before.md", "notes/after.md", [])

    def test_renamed_shared_config_still_validates_all_roots(self):
        self.assert_rename(".terraform-version", "notes/version.txt", MODULES)
