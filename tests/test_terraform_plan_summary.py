"""Contract tests for the Terraform plan summarizer embedded in repo-terraform-plan.yml."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/repo-terraform-plan.yml"
SCRIPT_INDENT = " " * 10


def make_plan(resource_changes=None, resource_drift=None, complete=True, errored=False, format_version="1.2"):
    return {
        "format_version": format_version,
        "complete": complete,
        "errored": errored,
        "resource_changes": resource_changes or [],
        "resource_drift": resource_drift or [],
    }


def managed(address, actions, before=None, after=None):
    return {
        "address": address,
        "mode": "managed",
        "change": {
            "actions": actions,
            "before": before,
            "after": after,
        },
    }


class TerraformPlanSummaryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        workflow = WORKFLOW.read_text(encoding="utf-8")
        source = workflow.split("<<'PYTHON' > \"$scratch/summarize.py\"\n", 1)[1].split(
            "\n" + SCRIPT_INDENT + "PYTHON", 1
        )[0]
        self.script = self.directory / "summarize.py"
        self.script.write_text(
            "\n".join(line.removeprefix(SCRIPT_INDENT) for line in source.splitlines()),
            encoding="utf-8",
        )
        spec = importlib.util.spec_from_file_location("summarize_plan", self.script)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)

    def test_noop_plan(self):
        plan = make_plan(resource_changes=[managed("github_repository.repos[\"terraform\"]", ["no-op"])])
        md, counts = self.mod.summarize_plan("github", plan)
        self.assertEqual(counts["create"], 0)
        self.assertEqual(counts["update"], 0)
        self.assertEqual(counts["delete"], 0)
        self.assertEqual(counts["replace"], 0)
        self.assertEqual(counts["imported"], 0)
        self.assertIn("No infrastructure changes planned.", md)
        self.assertNotIn("State imports planned:", md)
        self.assertNotIn("[!WARNING]", md)

    def test_mixed_changes_and_no_secret_leakage(self):
        secret_val = "super-secret-token-value-12345"
        plan = make_plan(
            resource_changes=[
                managed("github_repository_environment.envs[\"terraform:production\"]", ["delete"], before={"token": secret_val}),
                managed("github_actions_organization_permissions.org", ["create"], after={"secret": secret_val}),
                managed("github_repository.repos[\"terraform\"]", ["update"], before={"x": "a"}, after={"x": secret_val}),
                managed("cloudflare_dns_record.www", ["delete", "create"], before={"ip": "192.0.2.21"}, after={"ip": "192.0.2.22"}),
            ],
            resource_drift=[
                managed("honeycombio_dataset.ci", ["update"], before={"ts": "1"}, after={"ts": "2"}),
            ],
        )
        md, counts = self.mod.summarize_plan("github", plan)
        self.assertEqual(counts["create"], 1)
        self.assertEqual(counts["update"], 1)
        self.assertEqual(counts["delete"], 1)
        self.assertEqual(counts["replace"], 1)
        self.assertEqual(counts["drift"], 1)
        self.assertIn("[!WARNING]", md)
        self.assertIn("github_repository_environment.envs[\"terraform:production\"]", md)
        self.assertIn("- destroy", md)
        self.assertIn("-/+ replace", md)
        self.assertNotIn(secret_val, md)
        self.assertNotIn("192.0.2.21", md)
        self.assertNotIn("192.0.2.22", md)

    def test_move_with_update_reports_both_without_marking_it_destructive(self):
        plan = make_plan(resource_changes=[
            managed("terraform_data.new_name", ["update"]) | {
                "previous_address": "terraform_data.old_name",
            },
        ])
        md, counts = self.mod.summarize_plan("github", plan)
        self.assertEqual(counts["move"], 1)
        self.assertEqual(counts["update"], 1)
        self.assertEqual(counts["delete"], 0)
        self.assertEqual(counts["replace"], 0)
        self.assertIn("| `move state` | `terraform_data.old_name → terraform_data.new_name` |", md)
        self.assertIn("| `~ update` | `terraform_data.new_name` |", md)
        self.assertNotIn("[!WARNING]", md)

    def test_cli_reports_a_state_only_move_instead_of_no_changes(self):
        plan_path = self.directory / "plan.json"
        summary_path = self.directory / "summary.md"
        plan_path.write_text(json.dumps(make_plan(resource_changes=[
            managed("terraform_data.new_name", ["no-op"]) | {
                "previous_address": "terraform_data.old_name",
            },
        ])), encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-I", str(self.script), "github", str(plan_path), str(summary_path)],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("Terraform state moves (github): 1", proc.stdout)
        markdown = summary_path.read_text(encoding="utf-8")
        self.assertIn("State moves planned: **1**.", markdown)
        self.assertIn("| `move state` | `terraform_data.old_name → terraform_data.new_name` |", markdown)
        self.assertNotIn("No infrastructure changes planned.", markdown)
        self.assertNotIn("[!WARNING]", markdown)

    def test_import_with_update_reports_both_without_printing_identity(self):
        identity = "fixture-import-identity"
        before, after = "fixture-before-value", "fixture-after-value"
        entry = managed("terraform_data.existing", ["update"], before={"name": before}, after={"name": after})
        entry["change"]["importing"] = {"identity": {"name": identity}}

        md, counts = self.mod.summarize_plan("github", make_plan(resource_changes=[entry]))

        self.assertEqual(counts["imported"], 1)
        self.assertEqual(counts["update"], 1)
        self.assertEqual(counts["delete"], 0)
        self.assertEqual(counts["replace"], 0)
        self.assertIn("| `import state` | `terraform_data.existing` |", md)
        self.assertIn("| `~ update` | `terraform_data.existing` |", md)
        self.assertNotIn("[!WARNING]", md)
        for value in (identity, before, after):
            self.assertNotIn(value, md)

    def test_cli_reports_a_state_only_import_without_printing_source_values(self):
        plan_path = self.directory / "plan.json"
        summary_path = self.directory / "summary.md"
        source_id = "fixture-import-source-id"
        before, after = "fixture-before-value", "fixture-after-value"
        entry = managed("terraform_data.existing", ["no-op"], before={"name": before}, after={"name": after})
        entry["change"]["importing"] = {"id": source_id}
        plan_path.write_text(json.dumps(make_plan(resource_changes=[entry])), encoding="utf-8")

        proc = subprocess.run(
            [sys.executable, "-I", str(self.script), "github", str(plan_path), str(summary_path)],
            capture_output=True, text=True, check=True,
        )

        self.assertIn("Terraform state imports (github): 1", proc.stdout)
        markdown = summary_path.read_text(encoding="utf-8")
        self.assertIn("State imports planned: **1**.", markdown)
        self.assertIn("| `import state` | `terraform_data.existing` |", markdown)
        self.assertNotIn("No infrastructure changes planned.", markdown)
        self.assertNotIn("[!WARNING]", markdown)
        for value in (source_id, before, after):
            self.assertNotIn(value, markdown)
            self.assertNotIn(value, proc.stdout)

    def test_incomplete_or_errored_plan_raises(self):
        with self.assertRaises(ValueError):
            self.mod.summarize_plan("github", make_plan(complete=False))
        with self.assertRaises(ValueError):
            self.mod.summarize_plan("github", make_plan(errored=True))
        with self.assertRaises(ValueError):
            self.mod.summarize_plan("github", make_plan(format_version="2.0"))

    def test_cli_writes_summary_file(self):
        plan_path = self.directory / "plan.json"
        summary_path = self.directory / "summary.md"
        plan_path.write_text(json.dumps(make_plan(resource_changes=[
            managed("github_actions_organization_permissions.org", ["create"]),
        ])), encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-I", str(self.script), "github", str(plan_path), str(summary_path)],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("Terraform Plan (github): 1 to add, 0 to change, 0 to replace, 0 to destroy", proc.stdout)
        self.assertIn("github_actions_organization_permissions.org", summary_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
