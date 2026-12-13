"""Contract tests for the comparator embedded in the reusable workflow."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/reusable-ops-security-delta.yml"
SCRIPT_INDENT = " " * 10


def trivy(**fields):
    return {"SchemaVersion": 2, "Results": [{"Target": "lockfile", **fields}]}


def vuln(id="CVE-2099-0000", severity="HIGH", pkg="sample"):
    return {"VulnerabilityID": id, "Severity": severity, "PkgName": pkg}


def secret(value="synthetic fixture", severity="HIGH"):
    return {"RuleID": "fixture-rule", "Severity": severity, "Match": value}


def config(severity="CRITICAL", status="FAIL"):
    return {"ID": "TEST-001", "Severity": severity, "Status": status,
            "CauseMetadata": {"Resource": "fixture.example"}}


class TestSecurityDelta(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        workflow = WORKFLOW.read_text(encoding="utf-8")
        source = workflow.split("<<'PYTHON'\n", 1)[1].split("\n" + SCRIPT_INDENT + "PYTHON", 1)[0]
        self.script = self.directory / "compare.py"
        self.script.write_text(
            "\n".join(line.removeprefix(SCRIPT_INDENT) for line in source.splitlines()),
            encoding="utf-8",
        )
        spec = importlib.util.spec_from_file_location("security_delta", self.script)
        self.policy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.policy)

    def cli(self, base, candidate, catalog=None):
        inputs = {"base": base, "candidate": candidate, "kev": catalog if catalog is not None
                  else {"count": 1, "vulnerabilities": [{"cveID": "CVE-2099-0002"}]}}
        for name, value in inputs.items():
            (self.directory / f"{name}.json").write_text(json.dumps(value))
        summary = self.directory / "summary.md"
        summary.unlink(missing_ok=True)
        run = subprocess.run(
            [sys.executable, "-I", str(self.script), str(self.directory), str(summary), "false"],
            capture_output=True, text=True, check=False,
        )
        return run.returncode, run.stdout, summary.read_text() if summary.exists() else ""

    def test_existing_high_does_not_block(self):
        report = trivy(Vulnerabilities=[vuln()])
        self.assertEqual(self.cli(report, report)[0], 0)

    def test_clean_or_remediation_passes(self):
        self.assertEqual(self.cli(trivy(Vulnerabilities=[vuln()]), trivy())[0], 0)

    def test_new_high_dependency_blocks(self):
        status, _, summary = self.cli(trivy(), trivy(Vulnerabilities=[vuln()]))
        self.assertEqual(status, 1)
        self.assertIn("Dependencies: **1**", summary)

    def test_new_critical_misconfiguration_blocks(self):
        self.assertEqual(self.cli(trivy(), trivy(Misconfigurations=[config()]))[0], 1)
        self.assertEqual(self.cli(trivy(), trivy(Misconfigurations=[config(status="PASS")]))[0], 0)

    def test_new_kev_blocks_even_if_medium(self):
        self.assertEqual(self.cli(trivy(), trivy(Vulnerabilities=[vuln("CVE-2099-0002", "MEDIUM")]))[0], 1)
        self.assertEqual(self.cli(trivy(), trivy(Vulnerabilities=[vuln(severity="MEDIUM")]))[0], 0)

    def test_new_secret_never_prints_payload(self):
        status, output, summary = self.cli(trivy(), trivy(Secrets=[secret()]))
        self.assertEqual(status, 1)
        self.assertIn("Credentials: **1**", summary)
        self.assertNotIn("synthetic fixture", output + summary)

    def test_additional_occurrence_blocks(self):
        s = secret()
        self.assertEqual(self.cli(trivy(Secrets=[s]), trivy(Secrets=[s, s]))[0], 1)

    def test_new_secret_replacing_existing_secret_blocks(self):
        self.assertEqual(self.cli(trivy(Secrets=[secret()]), trivy(Secrets=[secret("other fixture")]))[0], 1)

    def test_invalid_reports_are_not_green(self):
        for bad in ({"SchemaVersion": 1}, {"SchemaVersion": 2, "Results": "invalid"}):
            self.assertEqual(self.cli(bad, trivy())[0], 2)
        self.assertEqual(self.cli(trivy(), trivy(), {"count": 0, "vulnerabilities": []})[0], 2)

    def test_bandit_line_shifts_are_not_new(self):
        def scan(side, line):
            return self.policy.bandit({"errors": [], "results": [{
                "issue_severity": "HIGH", "test_id": "B000",
                "filename": f"{side}/custom_components/sample.py",
                "line_number": line, "code": f"{line} fixture_code",
            }]}, side)
        self.assertFalse(scan("candidate", 10) - scan("base", 2))

    def test_bandit_errors_are_not_green(self):
        with self.assertRaises(ValueError):
            self.policy.bandit({"errors": [{"reason": "parse error"}], "results": []}, "base")


if __name__ == "__main__":
    unittest.main()
