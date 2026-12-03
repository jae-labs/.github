# Dependency license reports

The [License Report](../.github/workflows/license-report.yml) workflow publishes a
job summary and the `license-report` artifact for pull requests and the default
branch. Run it manually from Actions when needed. Download `licenses.json` for
the package names, versions, ecosystems and license labels Syft identified.
An empty license array means usable license metadata was not recognized.

The scan catalogs a Git source archive. It does not install dependencies, run
project code, scan built bundles, or establish which dependencies are shipped.
Git archive exclusions and scanner ecosystem support limit coverage. A root
license-notice indicator only checks for a tracked pathname; it does not
validate the contents. A zero-package scan is not evidence that no dependencies
exist. Findings are advisory and do not determine license compliance.

Call the reusable workflow without inputs or inherited secrets. Use the
reviewed, full commit SHA from this repository and grant only `contents: read`.
Keep it separate from required merge checks.
