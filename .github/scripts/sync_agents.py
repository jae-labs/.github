#!/usr/bin/env python3
"""Synchronize the managed org standards block from jae-labs/.github/AGENTS.md."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

BEGIN_MARKER = "<!-- jae-labs:org-standards:begin -->"
END_MARKER = "<!-- jae-labs:org-standards:end -->"
DEFAULT_ORG = "jae-labs"
DEFAULT_SOURCE_REPO = ".github"
DEFAULT_BRANCH_NAME = "automation/sync-agents-md"
COMMIT_MESSAGE = "chore: sync org AGENTS.md standards"
PR_TITLE = "chore: sync org AGENTS.md standards"
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "github-actions[bot]@users.noreply.github.com"
COMMAND_TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class RepoResult:
    """Outcome of syncing AGENTS.md in one repository."""

    repo: str
    status: str
    details: str = ""


def _find_marker_indices(text: str, label: str) -> tuple[list[str], int, int]:
    """Return normalized lines and exact line indices for begin and end markers."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    begin_indices = [i for i, line in enumerate(lines) if line.strip() == BEGIN_MARKER]
    end_indices = [i for i, line in enumerate(lines) if line.strip() == END_MARKER]

    if len(begin_indices) != 1:
        raise ValueError(f"{label}: expected exactly 1 {BEGIN_MARKER} marker, found {len(begin_indices)}")
    if len(end_indices) != 1:
        raise ValueError(f"{label}: expected exactly 1 {END_MARKER} marker, found {len(end_indices)}")

    begin_idx = begin_indices[0]
    end_idx = end_indices[0]
    if begin_idx >= end_idx:
        raise ValueError(f"{label}: {BEGIN_MARKER} must appear before {END_MARKER}")

    return lines, begin_idx, end_idx


def extract_managed_block(master_text: str) -> str:
    """Extract the inclusive managed standards block from the master AGENTS.md."""
    lines, begin_idx, end_idx = _find_marker_indices(master_text, "master AGENTS.md")
    inner = "\n".join(lines[begin_idx + 1 : end_idx]).strip()
    if not inner:
        raise ValueError("master AGENTS.md: managed standards block is empty")
    return "\n".join(lines[begin_idx : end_idx + 1])


def sync_consumer_content(consumer_text: str, managed_block: str) -> str:
    """Replace the managed standards block in a consumer AGENTS.md while preserving local text."""
    had_trailing_newline = consumer_text.endswith("\n")
    lines, begin_idx, end_idx = _find_marker_indices(consumer_text, "consumer AGENTS.md")
    if had_trailing_newline and lines and lines[-1] == "":
        lines = lines[:-1]

    managed_lines = managed_block.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    updated_lines = lines[:begin_idx] + managed_lines + lines[end_idx + 1 :]
    result = "\n".join(updated_lines)
    if had_trailing_newline or not result.endswith("\n"):
        result += "\n"
    return result


def sync_file(source: Path, target: Path, *, check: bool = False) -> bool:
    """Sync managed standards from source into target; return True if target differed."""
    managed_block = extract_managed_block(source.read_text(encoding="utf-8"))
    if target.is_symlink() or not target.is_file():
        raise ValueError(f"{target}: target must be an existing regular file")

    current_text = target.read_text(encoding="utf-8")
    updated_text = sync_consumer_content(current_text, managed_block)
    if updated_text == current_text:
        return False

    if not check:
        target.write_text(updated_text, encoding="utf-8")
    return True


def _run(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run a bounded subprocess without shell interpolation."""
    return subprocess.run(
        cmd,
        cwd=cwd,
        text=True,
        capture_output=True,
        timeout=COMMAND_TIMEOUT_SECONDS,
        check=check,
    )


def list_org_repos(org: str, *, source_repo: str = DEFAULT_SOURCE_REPO) -> list[dict[str, str]]:
    """List non-archived repositories in an organization, excluding the source repo."""
    proc = _run(["gh", "api", "--paginate", "--slurp", f"/orgs/{org}/repos?type=all&per_page=100"])
    raw = json.loads(proc.stdout)
    items: list[dict] = []
    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, list):
                items.extend(entry)
            elif isinstance(entry, dict):
                items.append(entry)

    repos = [
        {
            "name": str(item["name"]),
            "default_branch": str(item.get("default_branch") or "main"),
        }
        for item in items
        if not item.get("archived", False) and item.get("name") != source_repo
    ]
    return sorted(repos, key=lambda item: item["name"])


def filter_target_repos(
    repos: list[dict[str, str]],
    requested_csv: str,
) -> list[dict[str, str]]:
    """Filter discovered org repos against an optional comma-separated allowlist."""
    requested = [part.strip() for part in requested_csv.split(",") if part.strip()]
    if not requested:
        return repos

    by_name = {repo["name"]: repo for repo in repos}
    missing = [name for name in requested if name not in by_name]
    if missing:
        raise ValueError(f"Requested repositories unavailable or archived: {', '.join(missing)}")

    return [by_name[name] for name in dict.fromkeys(requested)]


def _open_pr_for_branch(
    org: str,
    repo: str,
    branch: str,
    base_branch: str,
) -> dict[str, str] | None:
    """Return the first open PR matching head branch and base branch, if any."""
    proc = _run(
        [
            "gh",
            "pr",
            "list",
            "--repo",
            f"{org}/{repo}",
            "--head",
            branch,
            "--base",
            base_branch,
            "--state",
            "open",
            "--json",
            "number,url",
        ]
    )
    prs = json.loads(proc.stdout)
    if not prs:
        return None
    return {"number": str(prs[0]["number"]), "url": str(prs[0]["url"])}


def _enable_auto_merge(org: str, repo: str, pr_number: str, head_sha: str) -> None:
    """Enable squash auto-merge matched to head_sha on an open pull request."""
    proc = _run(
        [
            "gh",
            "pr",
            "merge",
            pr_number,
            "--repo",
            f"{org}/{repo}",
            "--auto",
            "--squash",
            "--match-head-commit",
            head_sha,
        ],
        check=False,
    )
    if proc.returncode == 0:
        return

    combined = f"{proc.stdout}\n{proc.stderr}".lower()
    if "already enabled" in combined or "already merged" in combined:
        return

    raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or "gh pr merge --auto failed")


def _pr_body(org: str, source_repo: str, source_sha: str) -> str:
    """Build a concise pull request description referencing the canonical source."""
    source_ref = f"`{org}/{source_repo}`"
    if source_sha:
        source_ref = f"`{org}/{source_repo}@{source_sha[:12]}`"
    return (
        f"Synchronizes the managed `## Org Standards` section in `AGENTS.md` from {source_ref}.\n\n"
        "Repository-specific sections outside the managed markers are preserved untouched."
    )


def sync_single_repo(
    *,
    org: str,
    repo: str,
    default_branch: str,
    managed_block: str,
    source_repo: str,
    source_sha: str,
    branch: str,
    dry_run: bool,
    auto_merge: bool,
) -> RepoResult:
    """Clone one target repo, sync its AGENTS.md managed block, and open or update a PR."""
    repo_url = f"https://github.com/{org}/{repo}.git"
    with tempfile.TemporaryDirectory() as tmp_dir:
        workdir = Path(tmp_dir) / repo
        _run(["git", "clone", "--depth", "1", "--branch", default_branch, repo_url, str(workdir)])

        agents_path = workdir / "AGENTS.md"
        if not agents_path.exists():
            return RepoResult(repo=repo, status="skipped", details="no AGENTS.md")
        if agents_path.is_symlink() or not agents_path.is_file():
            return RepoResult(repo=repo, status="failed", details="AGENTS.md is not a regular file")

        current_text = agents_path.read_text(encoding="utf-8")
        try:
            updated_text = sync_consumer_content(current_text, managed_block)
        except ValueError as exc:
            return RepoResult(repo=repo, status="failed", details=str(exc))

        if updated_text == current_text:
            return RepoResult(repo=repo, status="up-to-date")

        if dry_run:
            return RepoResult(repo=repo, status="would-update")

        remote_branch = _run(
            ["git", "ls-remote", "--heads", "origin", branch],
            cwd=workdir,
        ).stdout.strip()
        existing_pr = _open_pr_for_branch(org, repo, branch, default_branch)

        if remote_branch and existing_pr:
            _run(["git", "fetch", "--depth", "1", "origin", f"refs/heads/{branch}"], cwd=workdir)
            show_proc = _run(["git", "show", "FETCH_HEAD:AGENTS.md"], cwd=workdir, check=False)
            if show_proc.returncode == 0 and show_proc.stdout == updated_text:
                if auto_merge:
                    head_sha = _run(["git", "rev-parse", "FETCH_HEAD"], cwd=workdir).stdout.strip()
                    _enable_auto_merge(org, repo, existing_pr["number"], head_sha)
                return RepoResult(repo=repo, status="pr-unchanged", details=existing_pr["url"])

        _run(["git", "switch", "-C", branch], cwd=workdir)
        agents_path.write_text(updated_text, encoding="utf-8")
        _run(["git", "add", "AGENTS.md"], cwd=workdir)
        _run(["git", "config", "user.name", BOT_NAME], cwd=workdir)
        _run(["git", "config", "user.email", BOT_EMAIL], cwd=workdir)
        _run(["git", "commit", "-m", COMMIT_MESSAGE], cwd=workdir)
        _run(["git", "push", "--force", "origin", f"HEAD:refs/heads/{branch}"], cwd=workdir)

        head_sha = _run(["git", "rev-parse", "HEAD"], cwd=workdir).stdout.strip()
        if existing_pr:
            pr_number = existing_pr["number"]
            pr_url = existing_pr["url"]
            status = "pr-updated"
        else:
            pr_proc = _run(
                [
                    "gh",
                    "pr",
                    "create",
                    "--repo",
                    f"{org}/{repo}",
                    "--base",
                    default_branch,
                    "--head",
                    branch,
                    "--title",
                    PR_TITLE,
                    "--body",
                    _pr_body(org, source_repo, source_sha),
                ]
            )
            pr_url = pr_proc.stdout.strip().splitlines()[-1]
            created_pr = _open_pr_for_branch(org, repo, branch, default_branch)
            pr_number = created_pr["number"] if created_pr else pr_url.rstrip("/").rsplit("/", 1)[-1]
            status = "pr-created"

        if auto_merge:
            _enable_auto_merge(org, repo, pr_number, head_sha)

        return RepoResult(repo=repo, status=status, details=pr_url)


def write_step_summary(results: list[RepoResult], summary_path: str | None) -> None:
    """Append a Markdown summary table to GITHUB_STEP_SUMMARY when configured."""
    if not summary_path:
        return
    lines = [
        "## Org `AGENTS.md` Sync",
        "",
        "| Repository | Status | Details |",
        "| :--- | :--- | :--- |",
    ]
    for item in results:
        safe_details = item.details.replace("|", "\\|").replace("\n", " ")
        lines.append(f"| `{item.repo}` | `{item.status}` | {safe_details} |")
    lines.append("")
    with Path(summary_path).open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines))


def sync_org(
    *,
    source: Path,
    org: str,
    source_repo: str,
    repos_csv: str,
    branch: str,
    dry_run: bool,
    auto_merge: bool,
    source_sha: str,
) -> int:
    """Synchronize AGENTS.md across target organization repositories."""
    managed_block = extract_managed_block(source.read_text(encoding="utf-8"))
    discovered = list_org_repos(org, source_repo=source_repo)
    targets = filter_target_repos(discovered, repos_csv)

    results: list[RepoResult] = []
    for target in targets:
        repo_name = target["name"]
        try:
            result = sync_single_repo(
                org=org,
                repo=repo_name,
                default_branch=target["default_branch"],
                managed_block=managed_block,
                source_repo=source_repo,
                source_sha=source_sha,
                branch=branch,
                dry_run=dry_run,
                auto_merge=auto_merge,
            )
        except Exception as exc:
            result = RepoResult(repo=repo_name, status="failed", details=str(exc))

        results.append(result)
        suffix = f" ({result.details})" if result.details else ""
        print(f"{result.repo}: {result.status}{suffix}")

    write_step_summary(results, os.environ.get("GITHUB_STEP_SUMMARY"))
    return 1 if any(item.status == "failed" for item in results) else 0


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    file_parser = subparsers.add_parser("sync-file", help="Sync one local consumer AGENTS.md file")
    file_parser.add_argument("--source", type=Path, required=True, help="Master AGENTS.md path")
    file_parser.add_argument("--target", type=Path, required=True, help="Consumer AGENTS.md path")
    file_parser.add_argument(
        "--check",
        action="store_true",
        help="Exit non-zero if target differs without modifying it",
    )

    org_parser = subparsers.add_parser("sync-org", help="Sync all non-archived org repositories via PRs")
    org_parser.add_argument("--source", type=Path, required=True, help="Master AGENTS.md path")
    org_parser.add_argument("--org", default=DEFAULT_ORG, help="GitHub organization name")
    org_parser.add_argument("--source-repo", default=DEFAULT_SOURCE_REPO, help="Canonical source repo name")
    org_parser.add_argument("--repos", default="", help="Optional comma-separated repo allowlist")
    org_parser.add_argument("--branch", default=DEFAULT_BRANCH_NAME, help="PR head branch name")
    org_parser.add_argument("--source-sha", default="", help="Source commit SHA for PR description")
    org_parser.add_argument("--dry-run", action="store_true", help="Report changes without pushing or opening PRs")
    org_parser.add_argument(
        "--auto-merge",
        action="store_true",
        help="Enable squash auto-merge after opening or updating each PR",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    args = build_parser().parse_args(argv)
    if args.command == "sync-file":
        try:
            changed = sync_file(args.source, args.target, check=args.check)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        if args.check and changed:
            print(f"{args.target}: out of sync with {args.source}", file=sys.stderr)
            return 1
        status = "updated" if changed else "up-to-date"
        print(f"{args.target}: {status}")
        return 0

    try:
        return sync_org(
            source=args.source,
            org=args.org,
            source_repo=args.source_repo,
            repos_csv=args.repos,
            branch=args.branch,
            dry_run=args.dry_run,
            auto_merge=args.auto_merge,
            source_sha=args.source_sha,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
