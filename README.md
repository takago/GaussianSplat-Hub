# GaussianSplat-Hub v0.6.0-dev1

**Development v0.6.0-dev1:** language-neutral REST API documentation and examples (curl, Python, C#, JavaScript, C++), plus an independent opt-in MCP adapter. See [REST examples](examples/README.md), [API contract](docs/API.md) and [MCP setup](docs/MCP.md). Existing REST wire format, database and four-service Compose configuration are unchanged. SDK/HTTP transport and Docker acceptance are still pending. This is not a public preview.



A CPU-only 3D Gaussian Splat content server: import, catalogue, search and distribute SPZ v4 and compatible Gaussian GLB, including animated node TRS. Optional JWS ES256 signed manifests and SHA-256 verification. Works with [GaussianSplat-DotNet](https://github.com/takago/GaussianSplat-DotNet) v0.2.2 (format baseline v0.1.9).

**Source-only preview:** v0.5.1-preview1 adds host-side maintenance tools. On michael, the operator confirmed backup, Hub-only update and rollback to the identical previous image on Docker 29.10.0 / Compose v5.8.0 using v0.5.1-dev1. The other three services retained their images and uptime; the catalogue port and API response were preserved. Generator-only updates, failure recovery and isolated volume restoration remain unverified on real Docker. Stable v0.1.0 remains available.

[日本語の導入・運用ガイド](README.ja.md)

## Docker quick start

Formerly GaussianSplat-Server. From a reviewed checkout, with Linux, Python 3.11+, Docker Engine and Compose v2:

```sh
bash setup.sh server
bash setup.sh idol --accept-idol-licenses
bash setup.sh unisharp --accept-unisharp-nc
bash setup.sh gaussianart
bash manage.sh status
```

Review each upstream license before supplying acceptance flags. Select only needed services. For a fresh single-host deployment: `bash setup.sh server gaussianart --local` installs and registers GaussianArt using a private Docker network. Add a local generator later with `bash setup.sh idol --local` (after license review); it registers automatically if the managed local Hub is running. GPU probes use the service image only, with no extra diagnostic image. For separated hosts, set `--bind <host IPv4>` on first setup, restrict access, use trusted HTTPS, and register the generator origin once in Services. Existing `.env` files and catalogue volume identities are preserved; native data migration is manual. See [deployment and maintenance guide](docs/DEPLOYMENT.md). Broader GPU compatibility, performance and recovery tests remain pending.

Use `bash setup.sh server --port 8080` for a custom published port or `--auto-port` to opt in to the next free port. New `--local` generators have no published host port. Existing containers require explicit `manage.sh port`, `manage.sh bind` or `manage.sh hide` and acknowledgement of job interruption. Use the WebUI remotely; the existing REST API remains available for application integration and future MCP. The separate content CLI has been removed. On the generator host, interactive Art setup offers LLM or offline mode. Change settings with `bash manage.sh config gaussianart`, and test the running container with `bash manage.sh test-llm gaussianart`. See [deployment](docs/DEPLOYMENT.md#gaussianart-llm-configuration).

## Maintenance (existing managed deployment)

```sh
bash manage.sh version
bash manage.sh check-update --include-preview
bash manage.sh update server --target v0.5.1-preview1  # plan only
bash manage.sh backup server --ack-stop  # quiesce all clients first
```

Review [maintenance](docs/MAINTENANCE.md) and [backup/recovery](docs/BACKUP-RESTORE.md) before applying updates. `update` and `rollback` default to plans, require an explicit apply and interruption acknowledgement, preserve existing project/volume identities, and never overwrite live data. The updater supports image-only updates of the managed local Hub/Idol/UniSHARP; unchanged Art is not rebuilt. Only Hub update and rollback have been confirmed on real Docker; see the release checklist for remaining gates.

Inspect cleanup with `bash manage.sh uninstall all --dry-run`; remove the selected managed Docker resources with `bash manage.sh uninstall all --ack-stop`. Data/model volumes are retained unless `--purge-data` is explicitly requested. [Uninstall details](docs/DEPLOYMENT.md#uninstall--アンインストール).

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

## Docker Compose (manual alternative)

```sh
bash tools/init-env.sh
docker compose up -d --build
```

CPU-only Docker includes the conversion dependency. Data and signing identity persist in the named volume; never use `down -v` unless deleting data is intended. Stop and back up the existing data directory/volume and `.env` before upgrading. Keep the existing Compose project name. Native Linux and Quest retrieval were confirmed on the earlier release; The managed Docker deployment was confirmed in dev6.

## Browser Viewer and catalogue editing

Connect to the catalogue, then select 閲覧 (View) or 編集 (Edit). Playback supports SPZ and compatible animated Gaussian GLB. Edit names, descriptions, tags, category and thumbnails; revisions are signed again without changing geometry or UUID. The GPU is on the browser client. Back up data before upgrading; downgrading requires restoring the backup. Use trusted HTTPS for remote access.

## Optional generators

| Service | Output | Deployment |
|---|---|---|
| Idol | Object / SPZ | independent GPU service |
| UniSHARP | Scene / SPZ (photo or 2:1 panorama) | independent GPU service, non-commercial |
| Mock | existing SPZ fixture | CPU test only |
| GaussianArt v0.1.5 | free art / parametric circles → SPZ or animated GLB | independent CPU service; LLM optional for circles |

Each generator is independent. Register its origin and dedicated API key **once** in Services; the Server discovers its supported models automatically. Select the service and generation method/output format in Generate. No per-model registration is required, including for GaussianArt. A refresh discovers changes in the upstream model list. The Server preserves the local catalogue ID independently of the remote job ID. Image services retain the legacy client-issued job contract. Monitor Jobs; completed results are validated, stored and signed. No remote start/stop; operators control their services. See [migration and API details](docs/V040-DEV2.md).

- [Generator setup, mock tests, native and Docker](docs/GENERATORS.md)
- [Generator API v1](docs/GENERATOR-API.md)
- [Idol](docs/IDOL.md) and [UniSHARP](docs/UNISHARP.md) dependencies, upstream pins and licenses

### GaussianArt (native or Docker)

Use the separate [GaussianArt v0.1.5](https://github.com/takago/GaussianArt/tree/v0.1.5) checkout on the generator host. Configure its private `.env` (dedicated key, optional LLM, suitable bind address). Use its own `docker compose up -d --build` or native service. On the catalogue, register its reachable origin and key once. No rebuild is necessary when Art already runs elsewhere. See [GaussianArt deployment](docs/GAUSSIANART.md), including optional local image helper, host CA trust and remote networking. Circles work without an LLM; free generation requires one. SPZ requires the official encoder. No per-job LLM overrides.

Import the seven upstream release GLBs without duplicating binaries in this repository:

```sh
python tools/import-gaussianart-samples.py --samples /absolute/path/to/GaussianArt-v015/samples
# With the catalogue running and GS_API_KEY set (or enter it at the prompt):
python tools/import-gaussianart-samples.py --samples /absolute/path/to/GaussianArt-v015/samples --apply
```

The default is a dry run. All source hashes and geometry are checked; identical names and hashes are skipped. No automatic download or overwrite. Use Contents → Objects → 閲覧 to open registered artwork.

## Operation and development

Default loopback-only and authenticated reads/writes; optional public read. Remote access requires trusted HTTPS and restricted firewall. Back up the database, assets and signing key together. One process per catalogue. See [delivery API](docs/API.md), [security](docs/SECURITY.md), [development/tests](docs/DEVELOPMENT.md), [release notes](RELEASE_NOTES.md) and [third-party notices](THIRD-PARTY-NOTICES.md).

Legacy v0.2 development Pull workers are discontinued. Stop them before upgrading; incomplete legacy jobs become failed and must be resubmitted. Broader GPU compatibility, encoder parity, remote TLS and generated-model Quest playback require further verification. The new server-issued ID contract is verified against the actual GaussianArt v0.1.4 CPU service without an LLM; the v0.1.5 service.py blob is identical. The seven v0.1.4 samples were imported and downloaded with signatures verified. Browser DOM and format tests passed; actual GPU rendering, real LLM/free generation, official static SPZ encoding, broad GPU/Quest and Docker testing remain stable-release gates. Multi-view reconstruction is deferred.
