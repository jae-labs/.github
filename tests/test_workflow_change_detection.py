"""Verify native git diff pathspec change detection across all reusable and repo workflows."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

WORKFLOWS_DIR = Path(__file__).resolve().parents[1] / ".github/workflows"


def load_detect_script(workflow_name: str, job_name: str = "changes", step_id: str = "detect") -> str:
    workflow_path = WORKFLOWS_DIR / workflow_name
    ruby = (
        "require 'yaml'; "
        "wf = YAML.safe_load_file(ARGV[0]); "
        "step = wf.fetch('jobs').fetch(ARGV[1]).fetch('steps').find { |s| s['id'] == ARGV[2] }; "
        "abort('missing detect step') unless step && step['run']; "
        "print step['run']"
    )
    return subprocess.check_output(["ruby", "-e", ruby, str(workflow_path), job_name, step_id], text=True)


class TestWorkflowChangeDetection(unittest.TestCase):
    SCRIPTS = {
        "baseline": load_detect_script("reusable-ci-baseline.yml", "checks"),
        "go": load_detect_script("reusable-ci-go.yml"),
        "hacs": load_detect_script("reusable-ci-hacs.yml"),
        "homebrew": load_detect_script("reusable-ci-homebrew.yml"),
        "node": load_detect_script("reusable-ci-node.yml"),
        "security": load_detect_script("reusable-ci-security.yml"),
        "jobpulse": load_detect_script("repo-jobpulse-ci.yml"),
        "advisories_go": load_detect_script("reusable-ops-advisories.yml", "go", "detect-go"),
    }

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        home = self.directory / ".test-home"
        home.mkdir()
        self.env = {"HOME": str(home), "PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1"}
        self.git("init", "-q")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "user.name", "Fixture")
        self.git("config", "diff.renames", "true")
        (self.directory / ".gitkeep").write_text("seed\n", encoding="utf-8")
        self.git("add", ".gitkeep")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.directory, env=self.env, text=True)

    def commit_file(self, rel_path: str, content: str = "fixture\n"):
        target = self.directory / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        self.git("add", rel_path)
        self.git("commit", "-qm", f"add {rel_path}")

    def detect(self, workflow_key: str, *, base=None, event="pull_request", extra_env=None):
        output = self.directory / f"output-{workflow_key}"
        output.unlink(missing_ok=True)
        env = self.env | {
            "EVENT_NAME": event,
            "BASE_SHA": self.base if base is None else base,
            "GITHUB_OUTPUT": str(output),
        }
        if extra_env:
            env.update(extra_env)
        subprocess.run(["bash", "-c", self.SCRIPTS[workflow_key]], cwd=self.directory, env=env, check=True)
        return dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())

    def test_docs_only_changes_skip_stack_and_security_while_running_jobpulse_docs(self):
        for path in (
            "AGENTS.md",
            "docs/ARCHITECTURE.md",
            "packages/ui/DESIGN.md",
            "services/scraper/README.md",
            "skills/example/SKILL.md",
        ):
            self.base = self.git("rev-parse", "HEAD").strip()
            self.commit_file(path)

            self.assertEqual(self.detect("baseline")["code"], "false", path)
            self.assertEqual(self.detect("go"), {"code": "false"}, path)
            self.assertEqual(self.detect("hacs"), {"code": "false", "integration": "false"}, path)
            self.assertEqual(self.detect("homebrew")["code"], "false", path)
            self.assertEqual(self.detect("node"), {"code": "false", "browser": "false"}, path)

            sec = self.detect("security", extra_env={"CODEQL_LANGUAGES": '["actions","javascript","python","go","ruby"]'})
            self.assertEqual(sec["workflow_audit"], "false", path)
            self.assertEqual(json.loads(sec["codeql_languages"]), [], path)
            self.assertEqual(sec["run_codeql"], "false", path)
            self.assertEqual(sec["python"], "false", path)
            self.assertEqual(sec["go"], "false", path)
            self.assertEqual(sec["dependencies"], "false", path)

            jp = self.detect("jobpulse")
            expected_docs = "false" if path == "skills/example/SKILL.md" else "true"
            self.assertEqual(jp["docs"], expected_docs, path)
            for key in ("frontend", "scraper", "tenant", "migrations", "app_browser", "dependencies"):
                self.assertEqual(jp[key], "false", (path, key))

    def test_security_languages_dependencies_and_fail_closed(self):
        all_langs = json.dumps(["actions", "javascript", "javascript-typescript", "python", "go", "ruby"])

        for dep in ("pnpm-lock.yaml", "uv.lock", "go.mod", "requirements/dev.txt", ".terraform.lock.hcl"):
            self.base = self.git("rev-parse", "HEAD").strip()
            self.commit_file(dep)
            sec = self.detect("security", extra_env={"CODEQL_LANGUAGES": all_langs})
            self.assertEqual(sec["dependencies"], "true", dep)
            self.assertEqual(sec["go"], "true" if dep == "go.mod" else "false", dep)

        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit_file(".github/actions/check/action.yml")
        sec = self.detect("security", extra_env={"CODEQL_LANGUAGES": all_langs})
        self.assertEqual(sec["workflow_audit"], "true")
        self.assertEqual(sec["dependencies"], "true")
        self.assertEqual(sec["go"], "false")
        self.assertEqual(json.loads(sec["codeql_languages"]), ["actions"])

        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit_file("src/locales/en/translation.json", "{}\n")
        sec = self.detect("security", extra_env={"CODEQL_LANGUAGES": all_langs})
        self.assertEqual(sec["dependencies"], "false")
        self.assertEqual(sec["go"], "false")

        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit_file("src/app.ts")
        self.commit_file("services/scraper/main.py")
        sec = self.detect("security", extra_env={"CODEQL_LANGUAGES": '["actions","javascript","python","swift"]'})
        self.assertEqual(json.loads(sec["codeql_languages"]), ["javascript", "python", "swift"])
        self.assertEqual(sec["run_codeql"], "true")
        self.assertEqual(sec["python"], "true")
        self.assertEqual(sec["go"], "false")

        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit_file("scripts/smoke_release.py")
        sec = self.detect("security", extra_env={"CODEQL_LANGUAGES": all_langs})
        self.assertEqual(sec["python"], "true")
        self.assertEqual(sec["go"], "false")

        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit_file("cmd/app/main.go")
        sec = self.detect("security", extra_env={"CODEQL_LANGUAGES": all_langs})
        self.assertEqual(sec["go"], "true")
        self.assertEqual(sec["python"], "false")

        with self.assertRaises(subprocess.CalledProcessError):
            self.detect("security", extra_env={"CODEQL_LANGUAGES": '["../bad"]'})

    def test_node_hacs_and_go_routing(self):
        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit_file("src/content/post.md")
        self.assertEqual(self.detect("node"), {"code": "true", "browser": "true"})

        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit_file("tests/unit/site.test.ts")
        self.assertEqual(self.detect("node"), {"code": "true", "browser": "false"})

        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit_file("src/app.test.ts")
        self.assertEqual(self.detect("node"), {"code": "true", "browser": "false"})

        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit_file("tests/browser/test.spec.mjs")
        self.assertEqual(self.detect("node"), {"code": "true", "browser": "true"})

        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit_file("tests/test_config.py")
        self.assertEqual(self.detect("hacs"), {"code": "true", "integration": "false"})

        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit_file("custom_components/device/manifest.json")
        self.assertEqual(self.detect("hacs"), {"code": "true", "integration": "true"})

        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit_file("scripts/smoke_release.py")
        self.assertEqual(self.detect("go"), {"code": "true"})

        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit_file("cmd/app/main.go")
        self.assertEqual(self.detect("go"), {"code": "true"})

    def test_advisories_detect_go_modules(self):
        runner_temp = self.directory / ".runner-temp"
        runner_temp.mkdir()
        summary = self.directory / ".step-summary.md"

        no_go = self.detect(
            "advisories_go",
            extra_env={
                "GO_VERSION_FILE": "",
                "RUNNER_TEMP": str(runner_temp),
                "GITHUB_STEP_SUMMARY": str(summary),
            },
        )
        self.assertEqual(no_go, {"has_go": "false"})
        self.assertIn("No tracked Go modules found", summary.read_text(encoding="utf-8"))

        self.commit_file("sub/go.mod", "module example.invalid/sub\n\ngo 1.24\n")
        nested_go = self.detect(
            "advisories_go",
            extra_env={
                "GO_VERSION_FILE": "",
                "RUNNER_TEMP": str(runner_temp),
                "GITHUB_STEP_SUMMARY": str(summary),
            },
        )
        self.assertEqual(nested_go, {"has_go": "true", "go_mod": "sub/go.mod"})

        self.commit_file("go.mod", "module example.invalid/root\n\ngo 1.24\n")
        root_go = self.detect(
            "advisories_go",
            extra_env={
                "GO_VERSION_FILE": "",
                "RUNNER_TEMP": str(runner_temp),
                "GITHUB_STEP_SUMMARY": str(summary),
            },
        )
        self.assertEqual(root_go, {"has_go": "true", "go_mod": "go.mod"})

        with self.assertRaises(subprocess.CalledProcessError):
            self.detect(
                "advisories_go",
                extra_env={
                    "GO_VERSION_FILE": "missing/go.mod",
                    "RUNNER_TEMP": str(runner_temp),
                    "GITHUB_STEP_SUMMARY": str(summary),
                },
            )

    def test_jobpulse_purpose_directories_and_fail_closed(self):
        cases = [
            ("supabase/migrations/20261215_next.sql", {"migrations": "true", "tenant": "true", "frontend": "false", "app_browser": "false"}),
            ("supabase/tests/migration-upgrade/seed.sql", {"migrations": "true", "tenant": "false", "frontend": "false", "app_browser": "false"}),
            ("scripts/migrations/test-migration-upgrade.mjs", {"migrations": "true", "tenant": "false", "frontend": "false", "app_browser": "false"}),
            ("supabase/tests/tenant_rows.sql", {"migrations": "false", "tenant": "true", "frontend": "false"}),
            ("scripts/tenant/check-tenant-boundaries.mjs", {"migrations": "false", "tenant": "true", "frontend": "true", "app_browser": "false"}),
            ("scripts/ui/check-bundle-budget.mjs", {"migrations": "false", "tenant": "false", "frontend": "true", "app_browser": "true", "scraper": "false"}),
            ("src/index.css", {"frontend": "true", "app_browser": "true", "tenant": "false"}),
            ("src/lib/jobs.ts", {"frontend": "true", "app_browser": "true", "tenant": "true"}),
            ("tests/browser/opportunity-inspector.pw.ts", {"app_browser": "true", "frontend": "false", "tenant": "false"}),
            ("services/scraper/app.py", {"scraper": "true", "tenant": "true", "frontend": "false"}),
            ("scripts/ops/run-scraper.mjs", {"scraper": "true", "frontend": "true", "tenant": "false"}),
            ("scripts/repo/check-doc-links.mjs", {"docs": "true", "frontend": "true", "tenant": "false", "scraper": "false"}),
            ("pnpm-lock.yaml", {"dependencies": "true", "frontend": "true", "tenant": "true", "app_browser": "true"}),
            ("unknown-build-input", {"frontend": "true", "scraper": "true", "tenant": "true", "app_browser": "true"}),
        ]
        for path, expected in cases:
            self.base = self.git("rev-parse", "HEAD").strip()
            self.commit_file(path)
            jp = self.detect("jobpulse")
            for key, value in expected.items():
                self.assertEqual(jp[key], value, (path, key, jp))

    def test_renames_deletions_empty_diff_ci_yml_dispatch_and_invalid_base(self):
        # Newline filename rename into docs still triggers code checks
        self.commit_file("src/old\nname.ts")
        self.base = self.git("rev-parse", "HEAD").strip()
        (self.directory / "docs").mkdir(parents=True, exist_ok=True)
        self.git("mv", "src/old\nname.ts", "docs/moved.md")
        self.git("commit", "-qm", "rename")
        self.assertEqual(self.detect("node"), {"code": "true", "browser": "true"})

        # Deletion triggers checks
        self.commit_file("flashcards.rb")
        self.base = self.git("rev-parse", "HEAD").strip()
        self.git("rm", "flashcards.rb")
        self.git("commit", "-qm", "delete")
        self.assertEqual(self.detect("homebrew")["code"], "true")

        # Empty diff -> full=true
        self.base = self.git("rev-parse", "HEAD").strip()
        self.assertEqual(self.detect("baseline")["code"], "true")
        jp_empty = self.detect("jobpulse")
        self.assertTrue(all(v == "true" for v in jp_empty.values()))

        # Editing .github/workflows/ci.yml -> full=true
        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit_file(".github/workflows/ci.yml")
        jp_ci = self.detect("jobpulse")
        self.assertTrue(all(v == "true" for v in jp_ci.values()))
        sec_ci = self.detect("security", extra_env={"CODEQL_LANGUAGES": '["actions"]'})
        self.assertEqual(sec_ci["workflow_audit"], "true")
        self.assertEqual(sec_ci["dependencies"], "true")
        self.assertEqual(sec_ci["go"], "true")
        self.assertEqual(sec_ci["run_codeql"], "true")

        # workflow_dispatch -> full=true even with docs-only recent change
        self.base = self.git("rev-parse", "HEAD").strip()
        self.commit_file("README.md")
        jp_manual = self.detect("jobpulse", base="", event="workflow_dispatch")
        self.assertTrue(all(v == "true" for v in jp_manual.values()))

        # Invalid BASE_SHA on pull_request fails closed
        for key, extra in (
            ("baseline", None),
            ("go", None),
            ("hacs", None),
            ("homebrew", None),
            ("node", None),
            ("security", {"CODEQL_LANGUAGES": "[]"}),
            ("jobpulse", None),
        ):
            with self.assertRaises(subprocess.CalledProcessError, msg=key):
                self.detect(key, base="not-a-sha", extra_env=extra)
