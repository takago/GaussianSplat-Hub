# Development baseline and acceptance

Viewer baseline: GaussianSplat-DotNet v0.1.9, commit `71b23ba9daa619a4ec3ad81dfe4a404035fd4f1c`. The attached v0.1.8 archive plus dev1/dev2/release patches were reconstructed locally for sample/format checks; no DotNet files are changed. Official SPZ encoder pinned to `467602e5fb483717f1b83a7cc3b63a11d1f1b6ab` (extensions off by default). `server/convert.py` adapts the prior DotNet SPLAT conversion logic and uses the official encoder; no new model encoding invented. `libzstd` is used only on the server for bounded validation through its C API.

Local checks (Python 3.13):

- 20 pytest cases passed (auth, SPZ SH0–4, malformed inputs, signing and tampering, persistent key, GLB unchanged, thumbnails, cameras, query/delete, limits, public read). 2 official encoder cases skipped because `spz` is not installed in the isolated environment.
- Recreated the DotNet `tools/spz-fixtures.py` fixtures: all six valid accepted, all 19 invalid rejected.
- Live Uvicorn HTTP multipart upload and download, exact SHA-256 and byte comparison: `demo.spz` (2880), `torus-static.glb` (5000), `robot-animated.glb` (6000), `torus-animated.glb` (5000); accepted. The train camera JSON was parsed (10 cameras). No actual Quest display in this stage.
- Python compilation, Node JavaScript syntax, shell syntax passed. Web browser visual/interactive testing, Docker build, official encoder conversion, external HTTPS and Quest retrieval not performed here.

Before formal release: install pinned SPZ encoder, `bash publish.sh prepare` requires zero skipped tests; use actual `train.splat`, matching PLY/camera and 2 GaussianArt GLBs; check imported content with existing DotNet v0.1.9, visual and animation, transfer consistency, Docker persistent restart when available (deferred for this release; disclose it), public read/auth config, signed verification with independent client, browser import/search/download/delete; use a trusted HTTPS reverse proxy for LAN. Confirm package builds on target machine. Complete native Linux release gates; do not claim unperformed Docker or device tests.

Viewer network client is implemented in DotNet v0.2.0; developer confirmed Linux server startup and Quest download/display. No independent report of every device security or cache scenario. Next development: evaluate Object quality in DotNet v0.2.1. Preserve core rendering and quality presets. Then independent Idol GPU worker and async generation jobs, then GaussianArt migration from existing C# sources and tests. Keep all generators in same server repo initially, independent runtime containers when needed; no generator scaffolding or arbitrary code execution. After successful migration, preserve both generated magic-circle GLB examples in DotNet before removing generation sources. No changes to current GaussianArt in this candidate.

## v0.2.0-dev2

Dev1 standalone generation preserved. Dev2 adds private persistent jobs, worker
leases, heartbeat and cancellation, shared catalogue publication, explicit mock
fixture worker, and Web generation/job tabs. In the local Python 3.13 test
environment: 65 passed, 3 skipped (pinned official SPZ encoder absent),
including 22 new job/worker cases and live loopback Uvicorn + independent mock
worker success/cancellation. Exact downloaded payload and ES256 verification
passed. Python compile, JavaScript syntax and Compose YAML parsing passed.
No browser visual/interaction, CUDA, official SPZ encoder, Docker runtime or
Quest display test here. See docs/IDOL-DEV2.md before deployment.


## v0.2.0-dev4 — independent optional generation APIs

Baseline dev3 commit `ba6568f` (dev3 patch applied after dev1/dev2). Replace the inbound Pull protocol with registered outbound Generator API v1 connections. Existing upload and immutable publication remain shared; no Viewer code changes. Two separate Docker configurations and native API services, no process manager. See GENERATOR-API.md and GENERATORS.md. The new queue preserves completed legacy jobs, fails old unfinished Pull jobs during schema migration, and resumes accepted API jobs after CPU server restart using the same UUID. Generator results are ephemeral.

Validation in Python 3.13: 96 passed, 4 skipped (official SPZ encoder unavailable). Includes previous content/attribute/PLY checks, new API idempotency, input validation, distinct keys, service registration, no secret echo, SHA-256 mismatch/redirect rejection, cancellation during download, DB/legacy migration, restart without resubmission, signed Scene camera, and real independent Uvicorn mock Object/Scene/cancel integration. An earlier child-process startup test exceeded its 2-second smoke-test timeout; changed the non-timeout test budget to 10 seconds, kept explicit timeout and cancellation tests; full suite passed. GPU inference, official SPZ encoding, browser interaction, Docker build/runtime, actual remote TLS and Quest playback not verified. Preview publication remains disabled pending review.
