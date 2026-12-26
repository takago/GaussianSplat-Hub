# GaussianSplat-Server v0.1.0

Initial CPU-only content server for GaussianSplat-DotNet v0.2.0. Static SPZ v4 (extension-free) and compatible self-contained Gaussian GLB, including node TRS animation. Import RDF PLY/SPLAT via the pinned official SPZ encoder. SQLite catalogue, filesystem storage, optional camera sidecar/thumbnail, search, download/delete, Web management and REST API v1. Optional ES256 signed immutable manifests and SHA-256 checks; Bearer authentication, optional public reads. No GPU or generation workers yet.

Developer confirmed Linux direct startup and Quest remote download/display. Development environment: 20 API tests passed, 2 official encoder tests skipped (requires pinned library); full native conversion tests are release gates. Docker Compose is included but its build/start/persistence have not been verified; native Linux is the validated deployment path. No new quantitative device performance or full browser regression is claimed. See [release checklist](docs/RELEASE-CHECK.md).

Keep existing `.env`, data, catalogue and signing key during upgrade. Do not expose plaintext HTTP with credentials. One process only, no scoped reader token, key rotation, quota or automatic garbage collection. Use validated HTTPS for production. The DotNet renderer's sparse appearance of dense Fixed Objects is a separate known limitation. Idol and GaussianArt remain deferred.
