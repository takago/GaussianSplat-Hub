# GaussianSplat-Hub v0.6.0-dev1 (development, not a release)

Based on published v0.5.1-preview1 (`9188384ca1722e9dfe6a45488df1149aae67c068`).

- Stable OpenAPI operation IDs, response schemas, error documentation and auth descriptions. No existing REST route, response, DB schema, signing or generation algorithm changed.
- REST examples for curl, Python, C#, JavaScript and C++; no dedicated SDK. C++ focuses on JSON operations; other examples include hash/size checked downloads (JWS trust is separate).
- Optional independent `hub_mcp` adapter: official pinned MCP SDK, stdio / private Streamable HTTP, separate keys, generation disabled by default, bounded inputs/outputs, no arbitrary paths/URLs or administrator deletion tools. MCP returns content references, not large binary data.
- MCP has a separate Compose project and does not alter existing four-service management. No new runtime dependency in Hub or GPU images.
- Development checks: 314 Python tests passed, four known SPZ-dependent skips; 27 JavaScript tests passed; live loopback smoke passed for Python, curl, Node, C++ and the MCP REST adapter using a mock image generator. This is not actual GPU inference or an MCP protocol handshake.
- SDK handshake, Docker/real GPU acceptance, .NET compilation and isolated backup restore remain pending. Do not publish a dev tag; see docs/MCP.md and docs/RELEASE-CHECK.md.

---

# GaussianSplat-Hub v0.5.1-preview1

Source-only preview based on v0.5.0-preview1 (`1b78bb0a86582ac170a1ffc5e805c55d34b7eac6`). Host-side maintenance refactoring; no delivery/Generator API, database schema, SPZ/GLB validation or inference algorithm changes.

- Split release discovery, private state/lock, backup verification, image update/rollback, GaussianArt configuration, and uninstall into focused modules while keeping the setup/manage CLI entry points.
- Add `version`, `check-update`, plan-first single-service `update`/`rollback`, verified `backup`, and `verify-backup`. Retain old image IDs/tags, compare Compose ownership and resource topology, preserve operator config and never automatically overwrite catalogue data.
- Add failure-path regression tests; preserve upstream dependency pins. Art configuration attempts to recover its old settings if recreation/readiness fails.
- Document operator quiescence, per-user locking, isolated recovery, and image-only update constraints. Changed Compose definitions, changed independent GaussianArt upstream pins, remote-only generator deployment, and data-mutating rollback require manual review.

## Validation and limitations

On 2026-12-29 the operator tested v0.5.1-dev1 on michael (Docker Engine 29.10.0, Compose v5.8.0): version/status, plan-only update, verified backup and restart, Hub-only update, and rollback to the exact previous v0.5.0-preview1 image ID. Port 27750 and authenticated API readiness were preserved; all three generator image IDs and reported uptimes were unchanged. The operator subsequently reported the system looked good. Individual generator updates, real failure/interruption recovery, isolated volume restoration, cryptographic signature checks after upgrade, and comprehensive GPU/Quest/TLS acceptance were not demonstrated by the supplied logs. The development baseline passed 280 Python tests with four known encoder skips and 27 JavaScript tests. Release preparation must rerun the suite and locked Viewer build on the exact release commit.

This is a preview, not a production certification. Retain existing `.env*`, `.hub`, project names and volumes. Stop client writes and finish jobs before updating; see the documented recovery limitations. See [maintenance](docs/MAINTENANCE.md) and [backup](docs/BACKUP-RESTORE.md).

---

# GaussianSplat-Hub v0.5.0-preview1

Formerly GaussianSplat-Server. Source-only preview based on v0.4.0-preview1 and the operator-tested v0.5.0-dev6. Branding, version and publication metadata only; no runtime refactoring or new generator features. Historical tags and stable v0.1.0 are preserved.

## Highlights

- Automated Docker setup of Hub, Idol, UniSHARP and GaussianArt; independent services, private Docker network and local automatic registration.
- Custom ports/bind addresses, GPU probes using service images, scoped uninstall with dry-run and explicit data purge, and catalogue backup.
- GaussianArt LLM configuration and on-host response test; WebUI and REST API remain. MCP and simplified C# API are deferred.
- Pinned SPZ shared-zstd build fix; existing protocols, signatures, data paths, project and volume names preserved.
- MIT-licensed Hub source and citation metadata; upstream models/libraries have their own terms, including UniSHARP non-commercial conditions.

## Validation and remaining work

The operator reported working Hub Docker deployment and GaussianArt, Idol (a tempura rice bowl photo) and UniSHARP generation in dev6. These are smoke-test reports, not independently reproduced GPU benchmarks. Detailed quality, timing/VRAM, encoder numerical parity, backup restoration, real LLM free generation, production TLS and new Quest playback remain to be validated. See the release checklist for local regression and Viewer build checks.

## Upgrade

Rename the existing GitHub repository, not a new repository. Retain existing Compose project and volume names and the working checkout's `.env`/`.hub`. Finish jobs and back up data and keys before recreating a container. The release does not require rebuilding the tested dev6 deployment immediately. See [deployment](docs/DEPLOYMENT.md) and [release checklist](docs/RELEASE-CHECK.md).


---

# GaussianSplat-Server v0.4.0-preview1

Source-only pre-release based on v0.3.0-preview1 and the developer-tested v0.4.0-dev2. The CPU catalogue remains independent of any generator. Stable v0.1.0 remains available.

## Highlights

- GaussianArt v0.1.5 integration: four allowlisted free/circle SPZ/GLB modes, validated capability discovery, inscriptions, optional LLM themes and model-specific inputs.
- Register each service origin and key once. Discover allowed models automatically and select service/model independently. Preserve legacy image adapters and migrate idle per-model registrations without changing local job/content UUIDs.
- Support both legacy client-issued and new server-issued remote job IDs. Store remote IDs independently; use bounded Idempotency-Key retries, correct remote cancellation and cleanup, and never silently resubmit a known accepted lost job.
- Independent GaussianArt Docker deployment with upstream host CA trust; explicit verified sample import of seven upstream animated GLBs. No embedded generator code, LLM credentials, or sample binaries.
- Preserve catalogue API, signing and model formats, Three.js Viewer and existing GaussianSplat-DotNet compatibility. Release preparation checks source inventory, versions, and regression tests.

## Upgrade

Stop the old catalogue, finish/cancel generator jobs and allow cleanup, and back up `.env` and the entire data directory including signing key. Retain the existing data path and keys. Install dependencies and rebuild the Viewer. Register a generator once (or consolidate idle legacy registrations with identical credentials/HTTP policy). Restore the complete backup before downgrading. See [README](README.md), [Japanese README](README.ja.md), [Generator API](docs/GENERATOR-API.md), [GaussianArt](docs/GAUSSIANART.md) and [deployment](docs/GENERATORS.md).

## Verification and limitations

The developer confirmed actual GaussianArt Docker service startup and invocation from dev2 on separate hosts. Earlier development tests exercised the real native GaussianArt v0.1.4 API (identical service source in v0.1.5), offline circle GLB generation, signed publication/cleanup, seven v0.1.4 samples and browser form behaviour. Release-candidate regression: 184 Python tests passed, four known official-encoder-dependent tests skipped; all 27 JavaScript tests passed. The locked Viewer dependency download/build must be rechecked in local release preparation (network DNS unavailable in the authoring environment). Actual Idol/UniSHARP GPU inference, their Docker builds, full catalogue Docker execution, real LLM/free generation, official SPZ encoding, actual browser GPU drawing, generated-model Quest playback and production remote TLS require additional acceptance testing. This release is a preview, not a claim of complete production validation. UniSHARP non-commercial conditions apply. See [release checklist](docs/RELEASE-CHECK.md).
