# GaussianSplat-Server v0.2.0-preview1

Source-only **pre-release** of the CPU content server and optional independent generation services. v0.1.0 remains the stable release. No Viewer update required by the delivery API (GaussianSplat-DotNet v0.2.1; format baseline v0.1.9).

## Changes since v0.1.0

- Optional independent Generator API v1: register trusted local or remote services via the Web **Services** tab; select a service in Generate, monitor and cancel jobs, validate returned SPZ, and automatically register/sign completed results. No inbound Pull workers, remote process control or Docker socket. The core works without any generator, GPU or ML dependencies.
- Idol Object generation and UniSHARP Scene generation (ordinary photo or 2:1 ERP, up to 1280×640) adapters and separate Docker/Compose recipes. Both experimental; UniSHARP/UniK3D non-commercial licensing applies. Explicit CPU mock services return fixtures only. No bundled model code or weights.
- Preserve SPZ/GLB management, PLY/SPLAT conversion, authentication, immutable SHA-256/ES256 manifests, catalogue and signing identity. Keep existing data and `.env`; old unfinished Pull jobs are marked failed. Back up before upgrading.
- Release preparation consolidates version metadata, fresh job schema and migration, active deployment docs, source allowlist and non-force publisher for the existing repository. See [README](README.md), [日本語](README.ja.md), [Generator API v1](docs/GENERATOR-API.md), [deployment](docs/GENERATORS.md) and [release checklist](docs/RELEASE-CHECK.md).

## Verification and limitations

CPU tests and loopback HTTP mock integration cover catalogue publication/signing, Object/Scene paths, auth, cancellation and recovery. Four tests require the pinned official SPZ encoder and may be deferred only for this preview when unavailable. Actual GPU inference, official encoder parity in the authoring environment, Docker build/run, browser interaction regression, remote HTTPS and Quest playback of generated models remain unverified. The developer confirmed the preceding dev4 native Web startup; earlier v0.1.0 Linux and Quest retrieval were confirmed. No generation quality, GPU timing or VRAM results claimed.

One content process, one inference thread per generator; no scoped reader credentials, total quota, inter-service GPU scheduling or encryption of generator secrets at rest. Restricted filesystem access and verified TLS are required for remote deployment; use trusted upstream code and weights. This is not a production-ready generation release. GaussianArt and multi-view generation remain future work.
