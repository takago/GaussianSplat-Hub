# v0.6.0 release verification

Regular release `v0.6.0` (promotion of the reviewed dev3). Do not publish before acceptance. Base Compose files must remain unchanged for image-only updates. Use a reviewed Git checkout, not the live volume, for development tests.

## Local checks (artemis or another development host)

```bash
python3 -m venv .mcp-venv
.mcp-venv/bin/python -m pip install -r requirements-dev.txt -r requirements-mcp.txt
.mcp-venv/bin/python tools/test-mcp-sdk.py
.mcp-venv/bin/python tools/test-mcp-sdk.py --embedded
make examples-check PYTHON=.mcp-venv/bin/python
# C# requires .NET 10 SDK.
dotnet build examples/csharp
PYTHON=.mcp-venv/bin/python bash publish.sh prepare
```

Install the pinned encoder (`requirements-convert.txt`, see DEVELOPMENT.md) before `prepare`; no skip exception is allowed. Review the exact commit and full regression results. The CPU suite tests substitute SDK dispatch as well; it does not replace the official SDK test. Run `python tools/test-rest-examples.py --csharp` after building examples, with disposable mock services.

## Deployment acceptance (michael or isolated equivalent)

- Finish all client jobs and remote cleanup, pause writes and direct generator clients, verify backup. Confirm scope and image IDs with `manage.sh version`.
- Update the Hub only from the reviewed dev3 local tag. Confirm WebUI `/`, Viewer `/viewer/`, `/openapi.json`, authenticated REST and embedded MCP (including auth denial). Recreate via managed commands and recheck WebUI; the temporary chmod must no longer be needed. Confirm generator containers, ports, volume and signing key unchanged.
- Verify existing SPZ/GLB delivery and actual browser rendering. With generation explicitly enabled, use MCP Tester to create a GaussianArt circle, LLM free art if configured, an Idol Object and a UniSHARP Scene; check job completion and catalogue results. Test read/off/generate mode and denial as appropriate. Check no old MCP container is running. Do not publish credentials.
- Test backup restore to an isolated volume and verify contents/signature. Review failure recovery on a disposable installation: a deliberately bad candidate should not commit; recovery must not overwrite production data. Generator-image updates require their own deployment-specific acceptance and are not needed just to upgrade the Hub. Record hardware/versions, results and any remaining limitations.

No automated tests can prove all GPU, TLS and browser environments. Do not claim untested functionality as verified. The final release script requires an explicit operator acceptance flag; it cannot perform real GPU/production tests itself.

## Publish (only after the above checks)

```bash
PYTHON=.mcp-venv/bin/python bash publish.sh --check-origin
PYTHON=.mcp-venv/bin/python bash publish.sh publish --acceptance-verified
```

This creates an ordinary GitHub release, not a prerelease. It verifies the prepared commit, original repository identity, published baseline and fast-forward history. It never force-pushes or overwrites an existing tag/release.
