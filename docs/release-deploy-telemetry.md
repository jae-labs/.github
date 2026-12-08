# Release and deploy telemetry

Release, deployment and Terraform apply jobs use the same Buildevents job
root contract as CI: `ci.signal=job`, `job.status`, and a trace identity
including the matrix key where applicable. These events are diagnostics,
not CI workflow SLO observations. Telemetry is optional and non-blocking.
