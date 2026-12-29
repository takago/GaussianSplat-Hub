# GaussianSplat-Hub v0.6.1

Regular maintenance release based on v0.6.0. Simplifies release preparation without changing Hub functionality.

## Changes

- `publish.sh doctor`: reports missing host tools, development libraries, Python dependencies and the pinned SPZ revision together, including a real libcurl compile/link probe.
- `publish.sh bootstrap`: creates or reuses an isolated release virtual environment and installs development, MCP and pinned SPZ conversion requirements. No sudo or system Python package installation.
- `publish.sh prepare`: automatically selects `.release-venv` when available, checks prerequisites early, and records named stage logs for easier troubleshooting.
- Updated release instructions, prerequisite installation guidance and regression tests. Publication still requires full tests, explicit acceptance, repository identity and fast-forward checks. No automatic push during preparation, no skipped tests or tag overwrites.

## Compatibility and verification

Only release tooling, documentation, tests, ignore rules and version metadata changed from v0.6.0. REST API, MCP behavior, WebUI functionality, data/schema, model formats, signing and base Compose definitions are unchanged. Existing deployments do not need an urgent image update for these developer-facing changes. See `docs/RELEASE-CHECK.md` for exact acceptance requirements; no GPU or recovery results are inferred from the release tooling tests. The existing private MCP and generator/license limitations still apply.
