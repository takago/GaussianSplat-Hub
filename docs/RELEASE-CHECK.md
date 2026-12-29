# v0.6.1 release verification

Regular release `v0.6.1` (release workflow and version metadata only, based on v0.6.0). Do not publish before acceptance. Base Compose files must remain unchanged for image-only updates. Use a reviewed Git checkout, not the live volume, for development tests.

## Local checks (artemis or another development host)

On a new Debian/Ubuntu/Mint development host, install the system prerequisites once:

```bash
sudo apt update
sudo apt install git python3-venv python3-dev build-essential pkg-config libcurl4-openssl-dev cmake ninja-build zlib1g-dev libzstd-dev libzstd1 curl
```

Install Node.js 22+, the .NET 10 SDK and GitHub CLI separately; ensure they are on PATH. Python 3.12/3.13 is recommended. Use `gh auth login` if needed before publishing.

```bash
bash publish.sh doctor     # reports missing prerequisites together; may fail before bootstrap
bash publish.sh bootstrap  # isolated .release-venv, all Python requirements including pinned SPZ
bash publish.sh prepare    # complete build and regression; never pushes
```

The release script automatically uses `.release-venv/bin/python` when present. To reuse an existing virtual environment, explicitly use `PYTHON=.mcp-venv/bin/python` for each command. Bootstrap never runs sudo or installs packages into system Python. The release environment and generated files are ignored by Git and Docker.

`prepare` checks prerequisites first and runs the C++/C# builds before the longer tests; failure names the stage and its `test-logs/release-*.log`. Fix the cause and rerun prepare. All checks still run, including the pinned SPZ encoder, official MCP SDK, Viewer and the REST examples with disposable mock services. No skipped tests are accepted. The CPU suite does not replace deployment acceptance. Review the exact commit and full regression results.

## Deployment acceptance (michael or isolated equivalent)

- Finish all client jobs and remote cleanup, pause writes and direct generator clients, verify backup. Confirm scope and image IDs with `manage.sh version`.
- Update the Hub only from a reviewed candidate local tag (e.g. v0.6.1-acceptance) if testing the new image before publication. Confirm WebUI `/`, Viewer `/viewer/`, `/openapi.json`, authenticated REST and embedded MCP (including auth denial). Recreate via managed commands and recheck WebUI; the temporary chmod must no longer be needed. Confirm generator containers, ports, volume and signing key unchanged.
- Verify existing SPZ/GLB delivery and actual browser rendering. With generation explicitly enabled, use MCP Tester to create a GaussianArt circle, LLM free art if configured, an Idol Object and a UniSHARP Scene; check job completion and catalogue results. Test read/off/generate mode and denial as appropriate. Check no old MCP container is running. Do not publish credentials.
- Test backup restore to an isolated volume and verify contents/signature. Review failure recovery on a disposable installation: a deliberately bad candidate should not commit; recovery must not overwrite production data. Generator-image updates require their own deployment-specific acceptance and are not needed just to upgrade the Hub. Record hardware/versions, results and any remaining limitations.

For this workflow-only release, previously recorded v0.6.0 deployment acceptance results may be referenced for unchanged functions in the same environment after reviewing the exact diff. Recheck the changed release workflow, the new version and deployment smoke tests; execute any missing acceptance checks before attesting. Do not treat previous release publication alone as acceptance. No automated tests can prove all GPU, TLS and browser environments. Do not claim untested functionality as verified. The final release script requires an explicit operator acceptance flag; it cannot perform real GPU/production tests itself.

## Publish (only after the above checks)

```bash
bash publish.sh --check-origin
bash publish.sh publish --acceptance-verified
```

This creates an ordinary GitHub release, not a prerelease. It verifies the prepared commit, original repository identity, published baseline and fast-forward history. It never force-pushes or overwrites an existing tag/release.
