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
