import importlib.util
import unittest
from pathlib import Path

ACTION = Path(__file__).resolve().parents[1] / ".github/actions/ci-scope"
SPEC = importlib.util.spec_from_file_location("scope", ACTION / "scope.py")
scope = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scope)


def plan(*paths):
    return scope.classify(paths, [], ["actions", "javascript", "go", "python"])


class TestScope(unittest.TestCase):
    def test_docs(self):
        for path in ["AGENTS.md", "packages/ui/DESIGN.md", "services/scraper/README.md"]:
            result = plan(path)
            self.assertTrue(result["docs"])
            for job in ("frontend", "tenant", "browser", "app_browser", "migrations", "worker",
                        "scraper", "code", "run_codeql", "dependencies", "workflow_audit"):
                self.assertFalse(result[job], (path, job))

    def test_migrations(self):
        for path in ["supabase/tests/migration-upgrade/assert.sql", "supabase/tests/migration-upgrade/seed.sql",
                     "scripts/test-migration-upgrade.mjs", "supabase/migrations/next.sql"]:
            result = plan(path)
            self.assertTrue(result["migrations"])
            self.assertFalse(result["frontend"] or result["app_browser"])
        self.assertFalse(plan("supabase/tests/other.sql")["migrations"])

    def test_mixed_and_literal_paths(self):
        result = plan("README.md", "src/é\nexample.ts", "services/scraper/main.py")
        for key in ("docs", "frontend", "app_browser", "scraper", "tenant", "python"):
            self.assertTrue(result[key])
        self.assertEqual(result["codeql_languages"], ["javascript", "python"])
        self.assertFalse(result["migrations"])

    def test_inputs(self):
        for name in ("pnpm-lock.yaml", "uv.lock", "go.mod", "requirements/dev.txt", ".terraform.lock.hcl"):
            self.assertTrue(plan(name)["dependencies"], name)
        self.assertTrue(plan(".github/actions/check/action.yml")["workflow_audit"])
        self.assertTrue(plan("src/content/post.md")["code"])
        self.assertTrue(plan("tests/browser/test.pw.ts")["app_browser"])
        self.assertFalse(plan("tests/unit/site.test.ts")["browser"])
        self.assertFalse(plan("tests/test_config.py")["integration"])
        self.assertTrue(plan("custom_components/device/manifest.json")["integration"])
        self.assertTrue(plan("unknown-build-input")["frontend"])

    def test_terraform(self):
        result = scope.classify(["cloudflare/worker.js"], ["cloudflare", "github"], [])
        self.assertTrue(result["worker"])
        self.assertEqual(result["modules"], ["cloudflare"])
        self.assertFalse(plan("github/main.tf")["worker"])
        with self.assertRaises(ValueError):
            scope.classify(["new/main.tf"], ["github"], [])

    def test_fail_safe(self):
        for paths in ([], [".github/workflows/ci.yml"]):
            result = scope.classify(paths, ["github"], ["actions"])
            self.assertTrue(all(v for v in result.values() if isinstance(v, bool)))
        with self.assertRaises(ValueError):
            scope.changed_files("pull_request", "unknown")
        with self.assertRaises(ValueError):
            scope.classify([], ["../root"], [])
        declared = (ACTION / "action.yml").read_text()
        for key in plan():
            self.assertIn("steps.plan.outputs." + key + " }}", declared)
