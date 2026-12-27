# GaussianSplat-Server v0.3.0-preview1

Source-only pre-release. Adds an integrated browser Viewer and catalogue editing, and connects to independent GaussianArt v0.1.0 text generators. Server CPU-only; browser rendering uses the client GPU. No generated assets or model weights bundled. v0.1.0 remains the stable release.

## Changes since v0.2.0-preview1

- Local Three.js r188 Viewer: SPZ v4 and supported Gaussian GLB, animation playback, scene/object controls, camera selection, fullscreen, PNG capture. WebGPU or WebGL2; no runtime CDN. Build locally using Node and the committed lockfile; Node not required at runtime.
- Edit metadata, move Scene/Object without changing model bytes or UUID, detect duplicate names within a collection, edit/capture thumbnails, increment manifest revision and re-sign. Preserve scene camera privately when moved to Object; restore on moving back. Back up data before upgrading; restore that backup before downgrading.
- Optional GaussianArt v0.1.0 integration: text-to-static SPZ and animated GLB; separate service, keys, LLM configuration and Docker image. Validates downloaded result length, SHA-256, format and count before publication. Existing image/SPZ services and Generator API v1 remain supported. No GaussianArt implementation in the Server.
- Updated native installation, pinned viewer dependency, source allowlist, release tests, and optional Docker recipes.

## Verification and limitations

The developer reported the dev4-fix1 integration running locally, after native Viewer and catalogue-edit checks. This preview is not a claim of exhaustive browser/GPU, static SPZ generation, real Idol/UniSHARP inference, encoder parity, Docker runtime, remote TLS or Quest interoperability testing. Release preparation runs the full Python test suite and JavaScript tests and builds the Viewer locally. Optional pinned encoder tests may be deferred only with the explicit preview flag. UI refinement and broader performance/compatibility testing remain future work. See [release checklist](docs/RELEASE-CHECK.md), [GaussianArt integration](docs/GAUSSIANART-DEV4.md) and [security](docs/SECURITY.md).
