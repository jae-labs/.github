#!/usr/bin/env python3
"""Publish observed CI workflow and job telemetry to Honeycomb (gha-builds).

Emits:
  1. One workflow root event (ci.signal="workflow") for the 2 observed CI SLOs
     (CI Success, CI Speed) and the CI Reliability board.
  2. One job root event per completed job in the run attempt (ci.signal="job")
     for the CI job diagnostics board.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from typing import Any

HONEYCOMB_DATASET = "gha-builds"
HONEYCOMB_BATCH_URL = f"https://api.honeycomb.io/1/batch/{HONEYCOMB_DATASET}"
GITHUB_API_BASE = "https://api.github.com"

VALID_WORKFLOW_RESULTS = {"success", "failure", "timed_out", "cancelled"}
VALID_WORKFLOW_EVENTS = {"pull_request", "push"}
WORKFLOW_SLO_NAMES = {"CI"}
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
BRANCH_RE = re.compile(r"^[a-zA-Z0-9._/-]+$")
POS_INT_RE = re.compile(r"^[1-9][0-9]*$")


def parse_iso8601(ts: str) -> dt.datetime:
    if not ts:
        raise ValueError("empty timestamp")
    if not isinstance(ts, str):
        raise ValueError("timestamp must be a string")
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))


def deterministic_hex(parts: list[str], length: int) -> str:
    payload = "\n".join(parts).encode("utf-8") + b"\n"
    return hashlib.sha256(payload).hexdigest()[:length]


def infer_runner_os(labels: list[str] | None) -> str:
    for label in labels or []:
        lower = str(label).lower()
        if "macos" in lower or "osx" in lower:
            return "macOS"
        if "windows" in lower:
            return "Windows"
        if "ubuntu" in lower or "linux" in lower:
            return "Linux"
    return "Linux"


def build_workflow_event(env: dict[str, str]) -> dict[str, Any]:
    repo = env["GITHUB_REPOSITORY"]
    run_id = env["SOURCE_RUN_ID"]
    attempt = env["SOURCE_ATTEMPT"]
    result = env["SOURCE_RESULT"]
    event = env["SOURCE_EVENT"]
    name = env.get("SOURCE_NAME", "")
    sha = env.get("SOURCE_SHA", "")
    branch = env.get("SOURCE_BRANCH", "")
    pr_number = env.get("SOURCE_PR", "")

    if not (run_id.isdigit() and attempt.isdigit()):
        raise ValueError("invalid run_id or attempt")
    if result not in VALID_WORKFLOW_RESULTS:
        raise ValueError(f"unsupported workflow result: {result!r}")
    if event not in VALID_WORKFLOW_EVENTS:
        raise ValueError(f"unsupported workflow event: {event!r}")

    start = parse_iso8601(env["SOURCE_START"])
    end = parse_iso8601(env["SOURCE_END"])
    elapsed_ms = int((end - start).total_seconds() * 1000)
    if elapsed_ms < 0:
        raise ValueError("workflow end precedes start")

    trace_id = deterministic_hex([repo, run_id, attempt, "workflow"], 32)
    span_id = deterministic_hex([repo, run_id, attempt, "workflow", "root"], 16)

    data: dict[str, Any] = {
        "name": name or "CI",
        "service.name": "github-actions",
        "trace.trace_id": trace_id,
        "trace.span_id": span_id,
        "duration_ms": elapsed_ms,
        "github.repository": repo,
        "ci.signal": "workflow",
        "ci.workflow.result": result,
        "ci.workflow.elapsed_ms": elapsed_ms,
        "ci.workflow.run_id": int(run_id),
        "ci.workflow.attempt": int(attempt),
        "ci.workflow.event": event,
    }
    if name in WORKFLOW_SLO_NAMES:
        data["ci.workflow.name"] = name
    if SHA_RE.match(sha):
        data["ci.workflow.head_sha"] = sha
    if BRANCH_RE.match(branch):
        data["ci.workflow.head_branch"] = branch
        data["branch"] = f"refs/heads/{branch}"
    if event == "pull_request" and POS_INT_RE.match(pr_number):
        data["ci.workflow.pr_number"] = int(pr_number)

    return {"time": start.isoformat().replace("+00:00", "Z"), "data": data}


def build_job_events(
    env: dict[str, str], jobs: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    repo = env["GITHUB_REPOSITORY"]
    run_id = env["SOURCE_RUN_ID"]
    attempt = env["SOURCE_ATTEMPT"]
    workflow_name = env.get("SOURCE_NAME", "CI")
    branch = env.get("SOURCE_BRANCH", "")
    branch_ref = f"refs/heads/{branch}" if BRANCH_RE.match(branch) else ""

    events: list[dict[str, Any]] = []
    for job in jobs:
        if job.get("status") != "completed":
            continue
        conclusion = job.get("conclusion")
        if not conclusion or conclusion == "skipped":
            continue
        started_raw = job.get("started_at")
        completed_raw = job.get("completed_at")
        if not started_raw or not completed_raw:
            continue
        try:
            start = parse_iso8601(started_raw)
            end = parse_iso8601(completed_raw)
        except ValueError:
            continue
        if start.tzinfo is None or end.tzinfo is None or end < start:
            continue
        duration_ms = max(1, int((end - start).total_seconds() * 1000))

        job_id = str(job.get("id", ""))
        job_name = str(job.get("name", "unknown"))
        trace_id = deterministic_hex([repo, run_id, attempt, job_id, job_name], 32)
        span_id = deterministic_hex(
            [repo, run_id, attempt, job_id, job_name, "root"], 16
        )

        data: dict[str, Any] = {
            "name": job_name,
            "service.name": "github-actions",
            "trace.trace_id": trace_id,
            "trace.span_id": span_id,
            "duration_ms": duration_ms,
            "ci.signal": "job",
            "job.status": conclusion,
            "github.repository": repo,
            "github.workflow": workflow_name,
            "github.job": job_name,
            "github.run_id": int(run_id),
            "github.run_attempt": int(attempt),
            "runner.os": infer_runner_os(job.get("labels")),
        }
        if branch_ref:
            data["branch"] = branch_ref

        # GitHub's creation-to-start interval is a waiting-time proxy, not a
        # confirmed runner queue duration. Omit invalid or missing timestamps.
        created_raw = job.get("created_at")
        if created_raw:
            try:
                created = parse_iso8601(created_raw)
                wait_ms = int((start - created).total_seconds() * 1000)
                if wait_ms >= 0:
                    data["ci.job.created_to_started_ms"] = wait_ms
            except (TypeError, ValueError):
                pass

        events.append(
            {"time": start.isoformat().replace("+00:00", "Z"), "data": data}
        )
    return events


def http_request_json(
    url: str,
    *,
    headers: dict[str, str],
    method: str = "GET",
    body: bytes | None = None,
    retries: int = 3,
) -> Any:
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read()
                return json.loads(raw.decode("utf-8")) if raw else None
        except urllib.error.HTTPError as err:
            last_err = err
            if err.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(attempt)
                continue
            raise
        except urllib.error.URLError as err:
            last_err = err
            if attempt < retries:
                time.sleep(attempt)
                continue
            raise
    if last_err is not None:
        raise last_err
    return None


def fetch_run_jobs(repo: str, run_id: str, attempt: str, token: str) -> list[dict[str, Any]]:
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "jae-labs-ci-telemetry",
    }
    all_jobs: list[dict[str, Any]] = []
    page = 1
    while page <= 10:
        url = (
            f"{GITHUB_API_BASE}/repos/{repo}/actions/runs/{run_id}"
            f"/attempts/{attempt}/jobs?per_page=100&page={page}"
        )
        payload = http_request_json(url, headers=headers)
        batch = payload.get("jobs", []) if isinstance(payload, dict) else []
        all_jobs.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return all_jobs


def send_honeycomb_batch(api_key: str, events: list[dict[str, Any]]) -> None:
    if not events:
        return
    headers = {
        "Content-Type": "application/json",
        "X-Honeycomb-Team": api_key,
        "User-Agent": "jae-labs-ci-telemetry",
    }
    body = json.dumps(events).encode("utf-8")
    result = http_request_json(
        HONEYCOMB_BATCH_URL, headers=headers, method="POST", body=body
    )
    if not isinstance(result, list) or len(result) != len(events):
        raise RuntimeError("Honeycomb batch acknowledgement count does not match sent events")
    failed = 0
    for item in result:
        status = item.get("status") if isinstance(item, dict) else None
        if type(status) is not int or not 100 <= status < 600:
            raise RuntimeError("Honeycomb batch acknowledgement contains an invalid status")
        if not 200 <= status < 300:
            failed += 1
    if failed:
        raise RuntimeError(f"Honeycomb batch rejected {failed} event(s)")


def main() -> int:
    env = dict(os.environ)
    api_key = env.get("HONEYCOMB_API_KEY", "").strip()
    if not api_key:
        print("HONEYCOMB_API_KEY is not set; skipping telemetry.")
        return 0

    events: list[dict[str, Any]] = []
    if env.get("SOURCE_NAME", "") in WORKFLOW_SLO_NAMES:
        events.append(build_workflow_event(env))

    gh_token = env.get("GH_TOKEN", "").strip()
    if gh_token:
        try:
            jobs = fetch_run_jobs(
                env["GITHUB_REPOSITORY"],
                env["SOURCE_RUN_ID"],
                env["SOURCE_ATTEMPT"],
                gh_token,
            )
            events.extend(build_job_events(env, jobs))
        except urllib.error.URLError as err:
            # Preserve the workflow SLO event when job diagnostics are unavailable.
            reason = (
                f"HTTP {err.code}"
                if isinstance(err, urllib.error.HTTPError)
                else "network error"
            )
            print(
                f"Warning: could not fetch jobs from GitHub API ({reason}); "
                "continuing without job events.",
                file=sys.stderr,
            )

    send_honeycomb_batch(api_key, events)
    print(f"Published {len(events)} telemetry event(s) to Honeycomb ({HONEYCOMB_DATASET}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
