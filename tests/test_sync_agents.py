"""Offline unit and contract tests for .github/scripts/sync_agents.py."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / ".github/scripts/sync_agents.py"
SPEC = importlib.util.spec_from_file_location("sync_agents", SCRIPT)
sync_agents = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules["sync_agents"] = sync_agents
SPEC.loader.exec_module(sync_agents)

BEGIN = sync_agents.BEGIN_MARKER
END = sync_agents.END_MARKER


class TestExtractManagedBlock(unittest.TestCase):
    def test_extracts_inclusive_block(self):
        master = f"# AGENTS.md\n\n{BEGIN}\n## Org Standards\n\n- Rule\n{END}\n\n## Maintaining\n"
        self.assertEqual(
            sync_agents.extract_managed_block(master),
            f"{BEGIN}\n## Org Standards\n\n- Rule\n{END}",
        )

    def test_rejects_missing_or_malformed_markers(self):
        cases = [
            "# AGENTS.md\nNo markers\n",
            f"{BEGIN}\n## Org Standards\n",
            f"{END}\n{BEGIN}\n",
            f"{BEGIN}\n{BEGIN}\n{END}\n",
            f"{BEGIN}\n   \n{END}\n",
        ]
        for text in cases:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    sync_agents.extract_managed_block(text)


class TestSyncConsumerContent(unittest.TestCase):
    def setUp(self):
        self.managed = f"{BEGIN}\n## Org Standards\n\n- New rule\n{END}"

    def test_replaces_block_and_preserves_local_sections_verbatim(self):
        consumer = (
            "# AGENTS.md\n\n"
            f"{BEGIN}\n## Org Standards\n\n- Old rule\n{END}\n\n"
            "---\n\n"
            "## Overview\n\nLocal repo notes.\n"
        )
        expected = (
            "# AGENTS.md\n\n"
            f"{self.managed}\n\n"
            "---\n\n"
            "## Overview\n\nLocal repo notes.\n"
        )
        updated = sync_agents.sync_consumer_content(consumer, self.managed)
        self.assertEqual(updated, expected)
        self.assertEqual(sync_agents.sync_consumer_content(updated, self.managed), updated)

    def test_rejects_missing_partial_or_duplicate_markers(self):
        cases = [
            "# AGENTS.md\n\n## Overview\n",
            f"# AGENTS.md\n\n{BEGIN}\n## Overview\n",
            f"# AGENTS.md\n\n{END}\n",
            f"# AGENTS.md\n\n{BEGIN}\n{END}\n{END}\n",
        ]
        for text in cases:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    sync_agents.sync_consumer_content(text, self.managed)


class TestSyncFile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "master.md"
        self.source.write_text(
            f"# AGENTS.md\n\n{BEGIN}\n## Org Standards\n\n- Fresh\n{END}\n",
            encoding="utf-8",
        )
        self.target = self.root / "consumer.md"
        self.target.write_text(
            f"# AGENTS.md\n\n{BEGIN}\n## Org Standards\n\n- Stale\n{END}\n\n## Local\n",
            encoding="utf-8",
        )

    def test_check_mode_reports_drift_without_writing(self):
        before = self.target.read_text(encoding="utf-8")
        self.assertTrue(sync_agents.sync_file(self.source, self.target, check=True))
        self.assertEqual(self.target.read_text(encoding="utf-8"), before)
        self.assertEqual(
            sync_agents.main(["sync-file", "--source", str(self.source), "--target", str(self.target), "--check"]),
            1,
        )

    def test_writes_and_becomes_idempotent(self):
        self.assertTrue(sync_agents.sync_file(self.source, self.target))
        self.assertIn("- Fresh\n", self.target.read_text(encoding="utf-8"))
        self.assertIn("## Local\n", self.target.read_text(encoding="utf-8"))
        self.assertFalse(sync_agents.sync_file(self.source, self.target, check=True))
        self.assertEqual(
            sync_agents.main(["sync-file", "--source", str(self.source), "--target", str(self.target), "--check"]),
            0,
        )


class TestMasterAgentsContract(unittest.TestCase):
    def test_master_agents_md_markers_and_boundaries(self):
        master_text = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        managed = sync_agents.extract_managed_block(master_text)

        self.assertIn("\n## Org Standards\n", managed)
        self.assertNotIn("\n# ", managed)
        self.assertNotIn("## Maintaining", managed)
        self.assertNotIn(".github/actions/", managed)
        self.assertIn("## Maintaining `jae-labs/.github`", master_text.split(END, 1)[1])


class TestSyncOrgOrchestration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "AGENTS.md"
        self.source.write_text(
            f"# AGENTS.md\n\n{BEGIN}\n## Org Standards\n\n- New\n{END}\n",
            encoding="utf-8",
        )

    def test_filter_target_repos_rejects_unknown_repo(self):
        repos = [{"name": "alpha", "default_branch": "main"}]
        with self.assertRaises(ValueError):
            sync_agents.filter_target_repos(repos, "alpha,missing")

    def test_sync_org_skips_archived_creates_pr_with_automerge_and_skips_unchanged_pr(self):
        org_repos = [
            {"name": ".github", "archived": False, "default_branch": "main"},
            {"name": "archived-repo", "archived": True, "default_branch": "main"},
            {"name": "alpha", "archived": False, "default_branch": "main"},
            {"name": "beta", "archived": False, "default_branch": "main"},
            {"name": "broken", "archived": False, "default_branch": "main"},
        ]
        summary_file = self.root / "summary.md"
        calls: list[list[str]] = []

        def fake_run(cmd, *, cwd=None, check=True):
            calls.append(cmd)
            if cmd[:3] == ["gh", "api", "--paginate"]:
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps([org_repos]), stderr="")
            if cmd[:2] == ["git", "clone"]:
                dest = Path(cmd[-1])
                dest.mkdir(parents=True, exist_ok=True)
                repo_name = dest.name
                if repo_name == "alpha":
                    (dest / "AGENTS.md").write_text(
                        f"# AGENTS.md\n\n{BEGIN}\nold\n{END}\n\n## Local\n",
                        encoding="utf-8",
                    )
                elif repo_name == "beta":
                    (dest / "AGENTS.md").write_text(
                        f"# AGENTS.md\n\n{BEGIN}\nold\n{END}\n",
                        encoding="utf-8",
                    )
                elif repo_name == "broken":
                    (dest / "AGENTS.md").write_text("# AGENTS.md\n\nNo markers\n", encoding="utf-8")
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            if cmd[:3] == ["git", "ls-remote", "--heads"]:
                if cwd and cwd.name == "beta":
                    return subprocess.CompletedProcess(cmd, 0, stdout="abc123\trefs/heads/automation/sync-agents-md\n", stderr="")
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            if cmd[:3] == ["gh", "pr", "list"]:
                repo_slug = cmd[cmd.index("--repo") + 1]
                if repo_slug == "jae-labs/beta":
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout=json.dumps([{"number": 7, "url": "https://github.com/jae-labs/beta/pull/7"}]),
                        stderr="",
                    )
                return subprocess.CompletedProcess(cmd, 0, stdout="[]", stderr="")
            if cmd[:3] == ["git", "show", "FETCH_HEAD:AGENTS.md"]:
                expected = f"# AGENTS.md\n\n{BEGIN}\n## Org Standards\n\n- New\n{END}\n"
                return subprocess.CompletedProcess(cmd, 0, stdout=expected, stderr="")
            if cmd[:2] == ["git", "rev-parse"]:
                return subprocess.CompletedProcess(cmd, 0, stdout="deadbeef1234\n", stderr="")
            if cmd[:3] == ["gh", "pr", "create"]:
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout="https://github.com/jae-labs/alpha/pull/11\n",
                    stderr="",
                )
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with patch.object(sync_agents, "_run", side_effect=fake_run), patch.dict(
            os.environ,
            {"GITHUB_STEP_SUMMARY": str(summary_file)},
            clear=False,
        ):
            rc = sync_agents.sync_org(
                source=self.source,
                org="jae-labs",
                source_repo=".github",
                repos_csv="",
                branch=sync_agents.DEFAULT_BRANCH_NAME,
                dry_run=False,
                auto_merge=True,
                source_sha="abcdef1234567890",
            )

        self.assertEqual(rc, 1)
        summary = summary_file.read_text(encoding="utf-8")
        self.assertNotIn("archived-repo", summary)
        self.assertNotIn("`.github`", summary)
        self.assertIn("| `alpha` | `pr-created` | https://github.com/jae-labs/alpha/pull/11 |", summary)
        self.assertIn("| `beta` | `pr-unchanged` | https://github.com/jae-labs/beta/pull/7 |", summary)
        self.assertIn("| `broken` | `failed` |", summary)
        self.assertIn(
            [
                "gh",
                "pr",
                "merge",
                "11",
                "--repo",
                "jae-labs/alpha",
                "--auto",
                "--squash",
                "--match-head-commit",
                "deadbeef1234",
            ],
            calls,
        )
        self.assertFalse(any(cmd[:2] == ["git", "push"] and "beta" in str(cmd) for cmd in calls))


if __name__ == "__main__":
    unittest.main()
