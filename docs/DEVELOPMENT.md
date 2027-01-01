# Development and verification

- CPU catalogue: one Python process, SQLite, same-volume immutable asset publication, SHA-256 asset descriptors. v0.7.9-dev2 removes content signing and changes the delivery envelope. Model-format baseline: GaussianSplat-DotNet v0.1.9 (`71b23ba9daa619a4ec3ad81dfe4a404035fd4f1c`); Viewer target v0.2.2. DotNet client changes are required before production deployment.
- Official SPZ encoder pin: `467602e5fb483717f1b83a7cc3b63a11d1f1b6ab`. Bounded validation via system libzstd. Compatible SPZ/GLB stored byte-for-byte; PLY/SPLAT conversions are quantized and not lossless.
- Optional generators: separate dependency environments, [Generator API v1](GENERATOR-API.md) over HTTP(S), durable local dispatch queue with stable UUIDs, temporary remote results, validated publication. Prior Pull protocol removed; legacy DB migration only. [Idol](IDOL.md) and [UniSHARP](UNISHARP.md) hold technical details and pinned upstream sources. Historical dev1–dev4 details remain in Git history.

## CPU tests

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
make test PYTHON=python
# Optional conversion dependency (required for full encoder coverage):
python -m pip install -r requirements-convert.txt
make test PYTHON=python
```

Tests include model roundtrips, malformed models/images, distinct keys and no secret echo, service registration, remote hash/length checks and redirect rejection, cancellation and restart, legacy schema migration, numeric attribute/PLY adapter checks, real loopback HTTP mock Object and Scene. Mock service returns a known fixture, not a neural inference. `make idol-test` and `make unisharp-test` select the relevant CPU/optional SPZ tests; neither is an actual GPU benchmark. See [release checklist](RELEASE-CHECK.md) for publication and deferred verification.

## Roadmap

Validate real GPU inference, dependency builds, geometry, remote HTTPS and Quest display on the intended deployment; record actual coverage and limitations. Keep generator implementations replaceable; no remote process management or GPU scheduling in the catalogue. GaussianArt v0.1.6 free/circle integration, capability-driven UI and explicit release sample import are included; see [v0.4.0-dev2](V040-DEV2.md). Multi-view reconstruction remains future work.

## Browser Viewer

Run `npm ci --ignore-scripts --no-audit --no-fund` and `npm test` in web-viewer; then `python web-viewer/install.py` from the root. Generated static assets and node_modules are not tracked.

## Maintenance module boundaries

`tools/deploy.py` retains the CLI and existing Docker/setup operations. `deploy_state.py` handles private atomic writes, per-user locking and image pins; `deploy_release.py` handles version/tag discovery; `deploy_backup.py` handles snapshot verification; `deploy_update.py` handles the scoped image transaction; `deploy_art.py` and `deploy_uninstall.py` handle independent Art configuration and label-scoped removal. The existing facade keeps legacy command entry points and test stubs stable.

Run `python -m pytest -q tests/test_deploy.py tests/test_maintenance.py tests/test_art_llm.py` for the focused maintenance suite. Its Docker orchestration tests use mocks; the actual SQLite/archive integrity tests use local fixtures. Do not confuse these with Docker/GPU acceptance.

The existing REST/Generator API wire contract and persistent format are unchanged; embedded MCP, WebUI status and operational readiness are separate layers. Broad refactoring of job dispatch, Viewer and model dependencies is intentionally deferred to avoid coupling it with deployment/recovery changes. Historical design documents remain for reproducibility.

## REST examples and optional MCP

See [examples](../examples/README.md) and [MCP](MCP.md). `server/api_docs.py` documents the existing wire contract without response filtering; `hub_mcp` uses only REST; `server/mcp_integration.py` embeds it via ASGI when explicitly enabled. Run `python -m pytest -q tests/test_api_docs.py tests/test_mcp_adapter.py tests/test_embedded_mcp.py`; actual SDK tests are separate in `tools/test-mcp-sdk.py`.

## Native Hub (no Docker)

Use Python 3.12 or 3.13 and Node.js 22+ for building the Viewer. Install system `libzstd1`, `python3-venv`, and for SPZ conversion, Git/CMake/C++/zlib and zstd development packages. On Debian/Ubuntu-based Linux:

```bash
sudo apt install python3-venv libzstd1 git build-essential cmake zlib1g-dev libzstd-dev
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
# Optional: enable MCP by installing requirements-mcp.txt and setting private variables from MCP.md.
# For conversion/full encoder tests (requires pinned upstream source):
# CMAKE_ARGS="-Dzstd_DIR=$(pwd)/tools/cmake/zstd -DSPZ_BUILD_TOOLS=OFF" python -m pip install -r requirements-convert.txt
(cd web-viewer && npm ci --ignore-scripts --no-audit --no-fund)
python web-viewer/install.py
bash tools/init-env.sh
set -a; source .env; set +a
make run PYTHON=python
```

Open http://127.0.0.1:8000/ and use the private Hub key. The native catalogue uses `data/` unless `GS_DATA_DIR` is set. The managed Docker update commands do not manage native processes. Do not copy or migrate data while the server is writing.

## Release environment

For release preparation, use `bash publish.sh doctor`, `bash publish.sh bootstrap`, then `bash publish.sh prepare`. See [release checklist](RELEASE-CHECK.md) for system dependencies and real deployment acceptance. The bootstrap installs the pinned SPZ encoder with the shared-zstd adapter, plus development and MCP requirements, in `.release-venv`. It is separate from production and GPU environments. Reuse it for subsequent releases in the same checkout; rerun bootstrap when requirements change. No test skips or automatic publishing are introduced.
