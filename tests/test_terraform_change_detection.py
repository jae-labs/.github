"""Run Terraform's PR path detection directly against synthetic Git changes."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/reusable-ci-terraform.yml"
MODULES = ["cloudflare", "oci"]


def load_detect_script():
    ruby = (
        "require 'yaml'; "
        "wf = YAML.safe_load_file(ARGV[0]); "
        "step = wf.fetch('jobs').fetch('changes').fetch('steps').find { |s| s['id'] == 'detect' }; "
        "abort('missing detect step') unless step && step['run']; "
        "print step['run']"
    )
    return subprocess.check_output(["ruby", "-e", ruby, str(WORKFLOW)], text=True)


class TestTerraformChangeDetection(unittest.TestCase):
    SCRIPT = load_detect_script()

    def run_detect(self, directory, env, *, base, event="pull_request", modules=MODULES):
        output = directory / "output"
        output.unlink(missing_ok=True)
        subprocess.run(
            ["bash", "-c", self.SCRIPT],
            cwd=directory,
            env=env
            | {
                "ALL_MODULES": json.dumps(modules),
                "BASE_SHA": base,
                "EVENT_NAME": event,
                "GITHUB_OUTPUT": str(output),
            },
            check=True,
            timeout=10,
        )
        return dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())

    def init_repo(self, directory):
        home = directory / "home"
        home.mkdir()
        env = {"HOME": str(home), "PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1"}

        def git(*args):
            return subprocess.check_output(["git", *args], cwd=directory, env=env, text=True).strip()

        git("init", "-q")
        git("config", "user.email", "fixture@example.invalid")
        git("config", "user.name", "Fixture")
        git("config", "diff.renames", "true")
        return env, git

    def assert_rename(self, source, destination, expected_validate):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            env, git = self.init_repo(directory)
            for path in (source, destination):
                (directory / path).parent.mkdir(parents=True, exist_ok=True)
            (directory / source).write_text("# Synthetic fixture\n", encoding="utf-8")
            git("add", source)
            git("commit", "-qm", "base")
            base = git("rev-parse", "HEAD")
            git("mv", source, destination)
            git("commit", "-qm", "move")
            self.assertEqual(git("diff", "--name-status", f"{base}...HEAD"), f"R100\t{source}\t{destination}")

            values = self.run_detect(directory, env, base=base)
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

    def test_worker_routing_and_missing_root_and_invalid_inputs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            env, git = self.init_repo(directory)
            (directory / "README.md").write_text("# Infra\n", encoding="utf-8")
            git("add", "README.md")
            git("commit", "-qm", "base")
            base = git("rev-parse", "HEAD")

            (directory / "cloudflare").mkdir()
            (directory / "cloudflare/worker.js").write_text("export default {};\n", encoding="utf-8")
            git("add", "cloudflare/worker.js")
            git("commit", "-qm", "worker")
            values = self.run_detect(directory, env, base=base, modules=["cloudflare", "github"])
            self.assertEqual(values["worker"], "true")
            self.assertEqual(json.loads(values["modules"]), ["cloudflare"])

            base = git("rev-parse", "HEAD")
            (directory / "github").mkdir()
            (directory / "github/main.tf").write_text("terraform {}\n", encoding="utf-8")
            git("add", "github/main.tf")
            git("commit", "-qm", "github")
            values = self.run_detect(directory, env, base=base, modules=["cloudflare", "github"])
            self.assertEqual(values["worker"], "false")
            self.assertEqual(json.loads(values["modules"]), ["github"])

            dispatch = self.run_detect(directory, env, base="", event="workflow_dispatch", modules=["cloudflare", "github"])
            self.assertEqual(dispatch["tf"], "true")
            self.assertEqual(dispatch["worker"], "true")
            self.assertEqual(dispatch["run_validate"], "true")
            self.assertEqual(json.loads(dispatch["modules"]), ["cloudflare", "github"])

            base = git("rev-parse", "HEAD")
            (directory / "new").mkdir()
            (directory / "new/main.tf").write_text("terraform {}\n", encoding="utf-8")
            git("add", "new/main.tf")
            git("commit", "-qm", "unlisted root")
            with self.assertRaises(subprocess.CalledProcessError):
                self.run_detect(directory, env, base=base, modules=["github"])

            with self.assertRaises(subprocess.CalledProcessError):
                self.run_detect(directory, env, base=base, modules=["../root"])

            with self.assertRaises(subprocess.CalledProcessError):
                self.run_detect(directory, env, base="unknown", modules=["github"])
