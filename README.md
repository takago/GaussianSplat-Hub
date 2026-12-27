# GaussianSplat-Server v0.2.0-dev4

CPU-only content server for GaussianSplat-DotNet v0.2.1 (model-format baseline v0.1.9). Import compatible static SPZ v4 and self-contained Gaussian GLB, convert RDF binary 3DGS PLY / 32-byte SPLAT with the pinned official SPZ encoder, catalogue, search and serve immutable assets. Optional JWS ES256 manifests; no custom model format. Animated GLB bytes are preserved.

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

The content server needs no GPU, PyTorch, Diffusers or generation services. One process backed by SQLite and a local data volume. Existing SPZ/GLB delivery and ES256 manifests are unchanged.

## Optional generation (experimental)

Idol (Object) and UniSHARP (Scene, non-commercial) run as **independent Generator API v1 services**, either locally or on remote GPU hosts. Each has its own Dockerfile, Compose configuration and API key. Start only the services you need; then register their HTTP(S) origins, model IDs and dedicated keys in the content server's **Services** tab. Generate selects a registered service; completed SPZ models are validated, signed and registered automatically. The server has no remote process-control API and does not need any generators for normal upload/download.

- [Generator API v1 specification](docs/GENERATOR-API.md)
- [Optional services: setup, migration, GPU-free mock test, native and Docker](docs/GENERATORS.md)
- [Idol standalone inference, pins and conversion](docs/IDOL-DEV1.md)
- [UniSHARP provenance and coordinate/export notes](docs/UNISHARP-DEV3.md) (historical deployment commands superseded)

The legacy dev2/dev3 Pull protocol is removed; stop old workers before upgrading. Existing content, database and signing key are retained. In-flight legacy generation jobs are marked failed; submit them again to a registered service. Real Idol/UniSHARP inference, actual SPZ encoder parity and Docker deployment remain unverified. Mock results are explicitly labeled, never real reconstruction. Keep GaussianArt sources intact until a future migration. This is a development build, not a production-ready release.
