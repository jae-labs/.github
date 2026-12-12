import contextlib
import importlib.util
import io
import json
import os
import pathlib
import runpy
import unittest
import urllib.error
from unittest.mock import patch

SCRIPT_PATH = pathlib.Path(__file__).resolve().parent.parent / ".github" / "scripts" / "publish-telemetry.py"
SPEC = importlib.util.spec_from_file_location("publish_telemetry", SCRIPT_PATH)
assert SPEC and SPEC.loader
telemetry = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(telemetry)


class TelemetryContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base_env = {
            "GITHUB_REPOSITORY": "jae-labs/tools",
            "SOURCE_RUN_ID": "123456789",
            "SOURCE_ATTEMPT": "1",
            "SOURCE_START": "2026-12-08T20:00:00Z",
            "SOURCE_END": "2026-12-08T20:02:30Z",
            "SOURCE_RESULT": "success",
            "SOURCE_NAME": "CI",
            "SOURCE_SHA": "a" * 40,
            "SOURCE_BRANCH": "main",
            "SOURCE_PR": "",
            "SOURCE_EVENT": "push",
        }

    def test_workflow_event_matches_slo_contract(self) -> None:
        event = telemetry.build_workflow_event(self.base_env)
        data = event["data"]
        self.assertEqual(data["ci.signal"], "workflow")
        self.assertEqual(data["ci.workflow.result"], "success")
        self.assertEqual(data["ci.workflow.elapsed_ms"], 150000)
        self.assertEqual(data["ci.workflow.name"], "CI")
        self.assertEqual(data["branch"], "refs/heads/main")
        self.assertNotIn("trace.parent_id", data)
        self.assertNotIn("ci.workflow.pr_number", data)

    def test_job_events_match_board_and_diagnostics_contract(self) -> None:
        jobs = [
            {
                "id": 9001,
                "name": "CI Gate",
                "status": "completed",
                "conclusion": "success",
                "started_at": "2026-12-08T20:02:00Z",
                "completed_at": "2026-12-08T20:02:15Z",
                "labels": ["ubuntu-24.04"],
            },
            {
                "id": 9002,
                "name": "Skipped Job",
                "status": "completed",
                "conclusion": "skipped",
                "started_at": "2026-12-08T20:02:00Z",
                "completed_at": "2026-12-08T20:02:00Z",
                "labels": ["ubuntu-24.04"],
            },
            {
                "id": 9003,
                "name": "macOS Build",
                "status": "completed",
                "conclusion": "failure",
                "created_at": "2026-12-08T20:00:30Z",
                "started_at": "2026-12-08T20:01:00Z",
                "completed_at": "2026-12-08T20:01:45Z",
                "labels": ["macos-15"],
            },
        ]
        events = telemetry.build_job_events(self.base_env, jobs)
        self.assertEqual(len(events), 2)

        first = events[0]["data"]
        self.assertEqual(first["ci.signal"], "job")
        self.assertEqual(first["job.status"], "success")
        self.assertEqual(first["duration_ms"], 15000)
        self.assertEqual(first["github.repository"], "jae-labs/tools")
        self.assertEqual(first["github.workflow"], "CI")
        self.assertEqual(first["github.job"], "CI Gate")
        self.assertEqual(first["branch"], "refs/heads/main")
        self.assertEqual(first["runner.os"], "Linux")
        self.assertNotIn("trace.parent_id", first)

        second = events[1]["data"]
        self.assertEqual(second["runner.os"], "macOS")
        self.assertEqual(second["job.status"], "failure")
        self.assertEqual(second["duration_ms"], 45000)
        self.assertEqual(second["ci.job.created_to_started_ms"], 30000)
        self.assertNotIn("ci.job.created_to_started_ms", first)

    def test_invalid_creation_time_does_not_drop_job(self) -> None:
        job = {
            "id": 1, "name": "macOS", "status": "completed", "conclusion": "success",
            "created_at": "invalid", "started_at": "2026-12-08T20:01:00Z",
            "completed_at": "2026-12-08T20:02:00Z", "labels": ["macos-15"],
        }
        for timestamp in ("invalid", 123, "2026-12-08T20:02:00Z", "", None):
            job["created_at"] = timestamp
            events = telemetry.build_job_events(self.base_env, [job])
            self.assertEqual(len(events), 1)
            self.assertNotIn("ci.job.created_to_started_ms", events[0]["data"])


    def test_pull_request_metadata_and_default_workflow_name(self) -> None:
        env = self.base_env | {
            "SOURCE_EVENT": "pull_request",
            "SOURCE_PR": "17",
            "SOURCE_SHA": "malformed",
            "SOURCE_BRANCH": "invalid branch",
            "SOURCE_NAME": "",
        }
        data = telemetry.build_workflow_event(env)["data"]
        self.assertEqual(data["name"], "CI")
        self.assertEqual(data["ci.workflow.pr_number"], 17)
        for key in ("ci.workflow.head_sha", "ci.workflow.head_branch", "ci.workflow.name", "branch"):
            self.assertNotIn(key, data)

    def test_invalid_workflow_values_are_rejected(self) -> None:
        for key, value, error in (
            ("SOURCE_RUN_ID", "x", "invalid run_id or attempt"),
            ("SOURCE_RESULT", "skipped", "unsupported workflow result"),
            ("SOURCE_EVENT", "schedule", "unsupported workflow event"),
            ("SOURCE_START", "", "empty timestamp"),
            ("SOURCE_END", "2026-12-08T19:59:59Z", "workflow end precedes start"),
        ):
            with self.subTest(key=key):
                with self.assertRaisesRegex(ValueError, error):
                    telemetry.build_workflow_event(self.base_env | {key: value})

    def test_ignores_unfinished_jobs_and_preserves_windows_metadata(self) -> None:
        stamp = "2026-12-08T20:01:00Z"
        jobs = [
            {"status": "in_progress", "conclusion": None},
            {"status": "completed", "conclusion": "cancelled", "started_at": stamp},
            {"status": "completed", "conclusion": "failure", "started_at": stamp,
             "completed_at": stamp, "labels": ["self-hosted", "Windows"]},
        ]
        [event] = telemetry.build_job_events(self.base_env | {"SOURCE_BRANCH": ""}, jobs)
        self.assertEqual(event["data"]["runner.os"], "Windows")
        self.assertEqual(event["data"]["duration_ms"], 1)
        self.assertNotIn("branch", event["data"])
        self.assertEqual(telemetry.infer_runner_os(None), "Linux")

    def test_main_does_not_dispatch_without_an_api_key(self) -> None:
        with (
            patch.dict(os.environ, self.base_env | {"HONEYCOMB_API_KEY": " "}, clear=True),
            patch.object(telemetry, "send_honeycomb_batch") as send,
            contextlib.redirect_stdout(io.StringIO()) as stdout,
        ):
            self.assertEqual(telemetry.main(), 0)
        send.assert_not_called()
        self.assertIn("skipping telemetry", stdout.getvalue())

    def test_cli_exits_successfully_when_telemetry_is_disabled(self) -> None:
        with (
            patch.dict(os.environ, {}, clear=True),
            contextlib.redirect_stdout(io.StringIO()) as stdout,
            self.assertRaises(SystemExit) as exit_status,
        ):
            runpy.run_path(str(SCRIPT_PATH), run_name="__main__")
        self.assertEqual(exit_status.exception.code, 0)
        self.assertIn("skipping telemetry", stdout.getvalue())

    def test_main_gracefully_keeps_workflow_event_when_job_fetch_fails(self) -> None:
        env = self.base_env | {"HONEYCOMB_API_KEY": "synthetic", "GH_TOKEN": "fixture"}
        failures = (
            (urllib.error.HTTPError(telemetry.GITHUB_API_BASE, 403, "denied", {}, None), "HTTP 403"),
            (urllib.error.URLError("fixture network detail"), "network error"),
        )
        for error, diagnostic in failures:
            with (
                self.subTest(diagnostic=diagnostic),
                patch.dict(os.environ, env, clear=True),
                patch.object(telemetry, "fetch_run_jobs", side_effect=error) as fetch,
                patch.object(telemetry, "send_honeycomb_batch") as send,
                contextlib.redirect_stdout(io.StringIO()) as stdout,
                contextlib.redirect_stderr(io.StringIO()) as stderr,
            ):
                self.assertEqual(telemetry.main(), 0)
                fetch.assert_called_once_with("jae-labs/tools", "123456789", "1", "fixture")
                send.assert_called_once_with("synthetic", [telemetry.build_workflow_event(env)])
                self.assertIn(diagnostic, stderr.getvalue())
                self.assertNotIn("fixture network detail", stderr.getvalue())
                self.assertIn("Published 1", stdout.getvalue())

    def test_main_keeps_valid_telemetry_when_a_job_has_invalid_timing(self) -> None:
        env = self.base_env | {"HONEYCOMB_API_KEY": "synthetic", "GH_TOKEN": "fixture"}
        job = {
            "id": 42, "name": "Valid job", "status": "completed", "conclusion": "success",
            "started_at": "2026-12-08T20:01:00Z", "completed_at": "2026-12-08T20:01:15Z",
            "created_at": "2026-12-08T20:00:30Z",
        }
        for field, invalid in (
            ("started_at", "invalid"),
            ("completed_at", 42),
            ("completed_at", "2026-12-08T20:01:15"),
            ("completed_at", "2026-12-08T20:00:59Z"),
        ):
            malformed = job | {"id": 99, "name": "Ignored job", field: invalid}
            with (
                self.subTest(field=field, invalid=invalid),
                patch.dict(os.environ, env, clear=True),
                patch.object(telemetry, "fetch_run_jobs", return_value=[malformed, job]),
                patch.object(telemetry, "send_honeycomb_batch") as send,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(telemetry.main(), 0)
                send.assert_called_once()
                key, events = send.call_args.args
                self.assertEqual(key, "synthetic")
                workflow, valid_job = [event["data"] for event in events]
                self.assertEqual(workflow["ci.signal"], "workflow")
                self.assertEqual(workflow["ci.workflow.elapsed_ms"], 150000)
                self.assertEqual(valid_job["ci.signal"], "job")
                self.assertEqual(valid_job["github.job"], "Valid job")
                self.assertEqual(valid_job["duration_ms"], 15000)
                self.assertEqual(valid_job["ci.job.created_to_started_ms"], 30000)

    def test_main_does_not_report_publishing_incompletely_acknowledged_events(self) -> None:
        env = self.base_env | {"HONEYCOMB_API_KEY": "synthetic", "GH_TOKEN": "fixture"}
        job = {
            "id": 42, "status": "completed", "conclusion": "success",
            "started_at": "2026-12-08T20:01:00Z", "completed_at": "2026-12-08T20:01:15Z",
        }
        accepted = {"status": 202}
        for response in (
            None, {"status": 202}, [], [accepted], [accepted, accepted, accepted],
            [accepted, {}], [accepted, None], [accepted, {"status": "202"}],
            [accepted, {"status": True}], [accepted, {"status": 0}],
        ):
            with (
                self.subTest(response=response),
                patch.dict(os.environ, env, clear=True),
                patch.object(telemetry, "fetch_run_jobs", return_value=[job]),
                patch.object(telemetry, "http_request_json", return_value=response) as request,
                contextlib.redirect_stdout(io.StringIO()) as stdout,
            ):
                with self.assertRaisesRegex(RuntimeError, "^Honeycomb batch acknowledgement"):
                    telemetry.main()
                request.assert_called_once()
                self.assertEqual(len(json.loads(request.call_args.kwargs["body"])), 2)
                self.assertNotIn("Published", stdout.getvalue())

    def test_main_emits_non_ci_workflow_job_events(self) -> None:
        job = {"id": 42, "status": "completed", "conclusion": "success",
               "started_at": "2026-12-08T20:00:00Z", "completed_at": "2026-12-08T20:01:00Z"}
        env = self.base_env | {"HONEYCOMB_API_KEY": "synthetic", "GH_TOKEN": "fixture",
                               "SOURCE_NAME": "Deploy"}
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(telemetry, "fetch_run_jobs", return_value=[job]),
            patch.object(telemetry, "send_honeycomb_batch") as send,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(telemetry.main(), 0)
        send.assert_called_once_with("synthetic", telemetry.build_job_events(env, [job]))


class TelemetryTransportTests(unittest.TestCase):
    def test_request_retries_transient_http_and_network_failures(self) -> None:
        url = telemetry.GITHUB_API_BASE
        transient = urllib.error.HTTPError(url, 503, "unavailable", {}, None)
        network = urllib.error.URLError("temporary network failure")
        with (
            patch.object(telemetry.urllib.request, "urlopen",
                         side_effect=[transient, network, io.BytesIO(b'{"jobs": []}')]) as send,
            patch.object(telemetry.time, "sleep") as delay,
        ):
            self.assertEqual(telemetry.http_request_json(url, headers={}), {"jobs": []})
        self.assertEqual(send.call_count, 3)
        self.assertEqual([call.args for call in delay.call_args_list], [(1,), (2,)])

    def test_request_does_not_retry_permanent_http_error(self) -> None:
        url = telemetry.GITHUB_API_BASE
        permanent = urllib.error.HTTPError(url, 403, "denied", {}, None)
        with (
            patch.object(telemetry.urllib.request, "urlopen", side_effect=permanent) as send,
            patch.object(telemetry.time, "sleep") as delay,
        ):
            with self.assertRaises(urllib.error.HTTPError) as raised:
                telemetry.http_request_json(url, headers={})
        self.assertIs(raised.exception, permanent)
        send.assert_called_once()
        delay.assert_not_called()

    def test_request_raises_network_error_when_attempts_exhausted(self) -> None:
        with patch.object(telemetry.urllib.request, "urlopen", side_effect=urllib.error.URLError("offline")):
            with self.assertRaisesRegex(urllib.error.URLError, "offline"):
                telemetry.http_request_json(telemetry.GITHUB_API_BASE, headers={}, retries=1)

    def test_zero_allowed_attempts_does_not_issue_a_request(self) -> None:
        with patch.object(telemetry.urllib.request, "urlopen") as send:
            self.assertIsNone(
                telemetry.http_request_json(telemetry.GITHUB_API_BASE, headers={}, retries=0)
            )
        send.assert_not_called()

    def test_empty_http_response_returns_no_payload(self) -> None:
        with patch.object(telemetry.urllib.request, "urlopen", return_value=io.BytesIO()):
            self.assertIsNone(telemetry.http_request_json(telemetry.GITHUB_API_BASE, headers={}))

    def test_job_listing_paginates_until_short_page(self) -> None:
        first = [{"id": job_id} for job_id in range(100)]
        last = [{"id": 100}]
        with patch.object(telemetry, "http_request_json",
                          side_effect=[{"jobs": first}, {"jobs": last}]) as request:
            self.assertEqual(telemetry.fetch_run_jobs("jae-labs/tools", "17", "2", "fixture"),
                             first + last)
        self.assertEqual(
            [call.args[0].split("/actions/")[1] for call in request.call_args_list],
            ["runs/17/attempts/2/jobs?per_page=100&page=1",
             "runs/17/attempts/2/jobs?per_page=100&page=2"],
        )

    def test_honeycomb_batch_validates_per_event_status(self) -> None:
        events = [
            {"time": "2026-12-08T20:00:00Z", "data": {"ci.signal": "workflow"}},
            {"time": "2026-12-08T20:01:00Z", "data": {"ci.signal": "job"}},
        ]
        accepted = [{"status": 202}, {"status": 202}]
        with patch.object(telemetry, "http_request_json", return_value=accepted) as request:
            telemetry.send_honeycomb_batch("fixture", [])
            request.assert_not_called()
            telemetry.send_honeycomb_batch("fixture", events)
        self.assertEqual(request.call_args.args, (telemetry.HONEYCOMB_BATCH_URL,))
        self.assertEqual(request.call_args.kwargs["method"], "POST")
        self.assertEqual(json.loads(request.call_args.kwargs["body"]), events)
        with patch.object(telemetry, "http_request_json", return_value=[{"status": 400}, {"status": 202}]):
            with self.assertRaisesRegex(RuntimeError, r"^Honeycomb batch rejected 1 event\(s\)$"):
                telemetry.send_honeycomb_batch("fixture", events)


if __name__ == "__main__":
    unittest.main()
