# GaussianSplat-Server v0.1.0

CPU-only content server for GaussianSplat-DotNet v0.2.0 (model-format baseline v0.1.9). Import compatible static SPZ v4 and self-contained Gaussian GLB, convert RDF binary 3DGS PLY / 32-byte SPLAT with the pinned official SPZ encoder, catalogue, search and serve immutable assets. Optional JWS ES256 manifests; no custom model format. Animated GLB bytes are preserved.

[日本語の導入・運用ガイド](README.ja.md)

## Native Linux (verified deployment path)

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt -r requirements-convert.txt
bash tools/init-env.sh
set -a; source .env; set +a
make run
```

## Docker Compose (verification deferred)

```sh
bash tools/init-env.sh
docker compose up -d --build
```

Open `http://localhost:8000/`, enter the private API key in `.env`, and upload a model. OpenAPI docs at `/docs`. Localhost-only and authenticated reads/writes by default. Set `GS_PUBLIC_READ=1` only if intended. Deploy a trusted HTTPS reverse proxy for remote access. Native Linux startup and Quest remote download/display were confirmed by the developer. Docker build and the official encoder tests remain to be verified on the target system; see [release checklist](docs/RELEASE-CHECK.md).

For a native Linux development environment: Python 3.12–3.13, system libzstd, `pip install -r requirements-dev.txt`, optional `pip install -r requirements-convert.txt`, `make test`, generate `.env`, export its settings (`set -a; source .env; set +a`), `make run`. See Japanese guide for dependencies and limits.

- [API contract](docs/API.md)
- [Security and signing](docs/SECURITY.md)
- [Development plan and verification](docs/DEVELOPMENT.md)

No GPU, generation workers, or arbitrary code execution in this version. Viewer networking is in the companion DotNet v0.2.0. Keep DotNet's GaussianArt sources intact until migration is validated. One process/worker only, backed by SQLite and a local data volume.

## v0.2.0-dev1: standalone Idol generation

An optional independent GPU CLI prepares a single image, uses pinned Idol snapshots with Diffusers 0.43.0, and exports validated SPZ v4 without intermediate PLY. Optional PLY parity and timing reports are included. Import generated output through the existing Object upload page. CPU API, database, signature and dependencies are unchanged; no job API or automatic registration yet. GPU inference and Docker remain unverified. See [Idol dev1](docs/IDOL-DEV1.md).

## v0.2.0-dev2 (development)

Adds asynchronous Idol jobs, an isolated pull worker, signed automatic Object registration, and Web generation/job management. A test-only mock worker returns an existing SPZ and exercises the same protocol without CUDA. See [dev2 setup and testing](docs/IDOL-DEV2.md). Actual GPU inference and Docker validation remain pending.

## Experimental v0.2.0-dev3 Scene generation

Optional non-commercial UniSHARP (perspective and 360-degree ERP input) and CPU-only Mock Scene share the job queue. See [UNISHARP-DEV3.md](docs/UNISHARP-DEV3.md) for license, separate worker setup, mock testing and GPU/Docker release gates. Real model inference and conversion remain unverified.
