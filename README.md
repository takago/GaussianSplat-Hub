# GaussianSplat-Server v0.3.0-preview1

A CPU-only 3D Gaussian Splat content server: import, catalogue, search and distribute SPZ v4 and compatible Gaussian GLB, including animated node TRS. Optional JWS ES256 signed manifests and SHA-256 verification. Works with [GaussianSplat-DotNet](https://github.com/takago/GaussianSplat-DotNet) v0.2.2 (format baseline v0.1.9).

**Source preview:** core catalogue requires no GPU or generation service. Optional Idol / UniSHARP inference and Docker recipes are experimental and not yet GPU/runtime-verified. v0.1.0 remains the stable release.

[日本語の導入・運用ガイド](README.ja.md)

## Quick start (Linux)

Python 3.12–3.13, system libzstd, Git, Node.js 22+ and npm (Viewer build only). From the repository root:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
(cd web-viewer && npm ci --ignore-scripts --no-audit --no-fund)
python web-viewer/install.py
bash tools/init-env.sh
set -a; source .env; set +a
make run PYTHON=python
```

Open `http://127.0.0.1:8000/` and enter the private `GS_API_KEY` in `.env`. Upload a SPZ/GLB into Scene or Object. Optional PLY/SPLAT conversion (RDF source coordinates) requires the pinned official encoder: `python -m pip install -r requirements-convert.txt` and restart. Building it requires compiler, CMake and development libraries (see Japanese guide). Native default data directory is `data/`; `GS_DATA_DIR` overrides it. `/docs` exposes OpenAPI.

## Docker Compose (unverified recipe)

```sh
bash tools/init-env.sh
docker compose up -d --build
```

CPU-only Docker includes the conversion dependency. Data and signing identity persist in the named volume; never use `down -v` unless deleting data is intended. Stop and back up the existing data directory/volume and `.env` before upgrading. Keep the existing Compose project name. Native Linux and Quest retrieval were confirmed on the earlier release; Docker build/run is deferred.

## Browser Viewer and catalogue editing

Connect to the catalogue, then select 閲覧 (View) or 編集 (Edit). Playback supports SPZ and compatible animated Gaussian GLB. Edit names, descriptions, tags, category and thumbnails; revisions are signed again without changing geometry or UUID. The GPU is on the browser client. Back up data before upgrading; downgrading requires restoring the backup. Use trusted HTTPS for remote access.

## Optional generators

| Service | Output | Deployment |
|---|---|---|
| Idol | Object / SPZ | independent GPU service |
| UniSHARP | Scene / SPZ (photo or 2:1 panorama) | independent GPU service, non-commercial |
| Mock | existing SPZ fixture | CPU test only |
| GaussianArt v0.1.0 | text → static SPZ / animated GLB | independent CPU service + external LLM |

Each GPU service has its own Dockerfile, Compose configuration, runtime environment and key. Start only the desired service, locally or remotely. Register its origin, model ID and dedicated API key in **Services**, select it in Generate, and monitor Jobs. Completed results are validated, stored and signed by the catalogue. No Worker Manager or remote start/stop; service operators control their own processes. With no services registered, normal catalogue use is unaffected.

- [Generator setup, mock tests, native and Docker](docs/GENERATORS.md)
- [Generator API v1](docs/GENERATOR-API.md)
- [Idol](docs/IDOL.md) and [UniSHARP](docs/UNISHARP.md) dependencies, upstream pins and licenses

See [GaussianArt integration](docs/GAUSSIANART-DEV4.md) for the released upstream and setup.

## Operation and development

Default loopback-only and authenticated reads/writes; optional public read. Remote access requires trusted HTTPS and restricted firewall. Back up the database, assets and signing key together. One process per catalogue. See [delivery API](docs/API.md), [security](docs/SECURITY.md), [development/tests](docs/DEVELOPMENT.md), [release notes](RELEASE_NOTES.md) and [third-party notices](THIRD-PARTY-NOTICES.md).

Legacy dev2/dev3 Pull workers are discontinued. Stop them before upgrading; incomplete legacy jobs become failed and must be resubmitted. Real GPU inference, encoder parity, Docker execution, browser regression, remote TLS and generated-model Quest playback require further verification. GaussianArt v0.1.0 is supported as an optional independent text generator; multi-view reconstruction is deferred. UI refinement, static SPZ generation, broad GPU/Quest and Docker testing remain pending.
