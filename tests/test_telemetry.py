import importlib.util
import pathlib
import unittest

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
        for timestamp in ("invalid", "2026-12-08T20:02:00Z", "", None):
            job["created_at"] = timestamp
            events = telemetry.build_job_events(self.base_env, [job])
            self.assertEqual(len(events), 1)
            self.assertNotIn("ci.job.created_to_started_ms", events[0]["data"])


if __name__ == "__main__":
    unittest.main()
