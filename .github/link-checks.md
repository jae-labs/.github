# Documentation links

The [link workflow](workflows/link-checks.yml) compares changed Markdown with
the pull request base. Lychee runs offline and reports newly broken file
links, not pre-existing failures. The standard repository check is unchanged.

A weekly advisory checks allowlisted public HTTPS links on the default branch.
It does not authenticate, follow redirects, or send notifications. Results
stay in the workflow run summary and do not block merges.
