# Observed CI telemetry

The separate, trusted `workflow_run` notification calls `reusable-ops-telemetry.yml` after a CI attempt completes. It does not check out or execute PR code. It publishes directly to the Honeycomb `gha-builds` dataset via the Honeycomb Batch Events API. The required CI Gate is unchanged; telemetry failure cannot change the source attempt's result.

One workflow event (`ci.signal=workflow`) represents a completed `success`, `failure`, or `timed_out` attempt from a pull request or `main` push, powering the `CI Success (observed)` and `CI Speed (observed)` SLOs and the `CI Reliability` board. Cancelled attempts are emitted for diagnostics but remain outside both SLOs.

In the same run, `publish-telemetry.py` queries the GitHub Actions Jobs API (`actions: read`) for the completed attempt and emits one root job event (`ci.signal=job`, no `trace.parent_id`) per completed non-skipped job with exact `started_at`, `duration_ms`, `job.status`, `github.repository`, `github.workflow`, `github.job`, `branch`, and `runner.os`, powering the `GHA Buildevents` and `CI job diagnostics` boards without any inline Buildevents boilerplate in CI workflows.
