# Development and verification

- CPU catalogue: one Python process, SQLite, same-volume immutable asset publication, JWS ES256. The original v0.1.0 catalogue schema and delivery API remain compatible. Model-format baseline: GaussianSplat-DotNet v0.1.9 (`71b23ba9daa619a4ec3ad81dfe4a404035fd4f1c`); Viewer target v0.2.1. No Viewer changes in this release.
- Official SPZ encoder pin: `467602e5fb483717f1b83a7cc3b63a11d1f1b6ab`. Bounded validation via system libzstd. Compatible SPZ/GLB stored byte-for-byte; PLY/SPLAT conversions are quantized and not lossless.
- Optional generators: separate dependency environments, [Generator API v1](GENERATOR-API.md) over HTTP(S), durable local dispatch queue with stable UUIDs, temporary remote results, validated signed publication. Prior Pull protocol removed; legacy DB migration only. [Idol](IDOL.md) and [UniSHARP](UNISHARP.md) hold technical details and pinned upstream sources. Historical dev1–dev4 details remain in Git history.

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

Tests include signed model roundtrips, malformed models/images, distinct keys and no secret echo, service registration, remote hash/length checks and redirect rejection, cancellation and restart, legacy schema migration, numeric attribute/PLY adapter checks, real loopback HTTP mock Object and Scene. Mock service returns a known fixture, not a neural inference. `make idol-test` and `make unisharp-test` select the relevant CPU/optional SPZ tests; neither is an actual GPU benchmark. See [release checklist](RELEASE-CHECK.md) for publication and deferred verification.

## Roadmap

Validate real GPU inference, dependency builds, geometry, remote HTTPS and Quest display before a non-preview release. Keep generator implementations replaceable; no remote process management or GPU scheduling in the catalogue. GaussianArt v0.1.0 integration is included; further UI refinement and multi-view reconstruction remain future work.

## Browser Viewer

Run `npm ci --ignore-scripts --no-audit --no-fund` and `npm test` in web-viewer; then `python web-viewer/install.py` from the root. Generated static assets and node_modules are not tracked.
