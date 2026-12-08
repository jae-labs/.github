# Observed CI telemetry

The separate, trusted workflow-run notification calls
`observed-ci-telemetry.yml` after a CI attempt completes. It does not check out
or execute PR code. It uses the established Buildevents integration and
`gha-builds`, not another collector or dataset. The required CI Gate is
unchanged; telemetry failure cannot change the source attempt's result.

One observation represents a completed success, failure or timeout attempt
from a pull request or main push. Cancelled attempts are emitted for diagnostics but remain outside both SLOs.
Skipped and manual runs are excluded. A CI that never starts is outside the population. Duration is
the source run's reported start-to-completion update interval, not the
telemetry job duration or PR age. Rerunning the telemetry workflow itself
does not publish another event.

The explicit `ci.signal=workflow` discriminator separates this event from
job diagnostics. The source run ID and attempt identify observations.
Verify real counts and field types before activating objectives.

Source metadata uses `ci.workflow.name`, `ci.workflow.head_sha`,
`ci.workflow.head_branch`, and `ci.workflow.pr_number` when available and
validated. The PR number is omitted when GitHub supplies no association.
`github.*` identifies the publisher, not the observed CI. Use
`ci.workflow.elapsed_ms` rather than Buildevents root duration for CI latency.

Job diagnostics use the same Buildevents root format (`ci.signal=job`).
Security and dependency review workflows receive the optional Honeycomb key
explicitly from their trusted CI caller. Telemetry must not change the job
result; fork and Dependabot runs remain excluded from direct secret-backed
job instrumentation.

Auxiliary jobs (scans, audit, link checks and Terraform diagnostic workflows)
use the job root contract too. The telemetry publisher itself is excluded
from job diagnostics. Jobs without a permitted telemetry secret, and jobs
cancelled before publishing, cannot emit direct job roots.
