# Observed CI telemetry

The separate, trusted workflow-run notification calls
`observed-ci-telemetry.yml` after a CI attempt completes. It does not check out
or execute PR code. It uses the established Buildevents integration and
`gha-builds`, not another collector or dataset. The required CI Gate is
unchanged; telemetry failure cannot change the source attempt's result.

One observation represents a completed success, failure or timeout attempt
from a pull request or main push. Cancelled, skipped and manual runs are
excluded. A CI that never starts is outside the population. Duration is
the source run's reported start-to-completion update interval, not the
telemetry job duration or PR age. Rerunning the telemetry workflow itself
does not publish another event.

The explicit `ci.signal=workflow` discriminator separates this event from
job diagnostics. The source run ID and attempt identify observations.
Verify real counts and field types before activating objectives.
