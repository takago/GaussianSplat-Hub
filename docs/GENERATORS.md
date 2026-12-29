# Optional generator services (GaussianSplat-Hub v0.5.1-preview1)

For the new local operator CLI see [DEPLOYMENT.md](DEPLOYMENT.md). The manual recipes below remain supported.

## Architecture and migration

`GaussianSplat-Hub` (formerly GaussianSplat-Server) is the CPU-only catalogue, signing and delivery server. It can run by itself. The independent Generator API servers process requests; do not mount content-server data, signing keys or administrator credentials on them. No Pull workers, inbound worker endpoints, worker manager, automatic process startup or Docker socket integration. Same API for local and remote origins. See [API v1](GENERATOR-API.md).

Stop previous dev2/dev3 pull workers and the CPU server before upgrading to preview1. Back up the data directory (database, assets and signing key) and `.env` together. Old incomplete jobs become `failed` with `legacy_pull_job`; completed catalogue entries and signatures are unchanged. The old `GS_WORKER_TOKEN`, `GS_WORKER_URL`, `GS_ENABLE_UNISHARP` and `.env.worker` are no longer used. Register new services instead. Existing `.env` and data directory remain valid. Do not run older server code against the migrated data without restoring its backup.

## CPU server only

Use the same virtual environment, install the updated requirements (`httpx` is now a runtime dependency), then run normally. No GPU or generator configuration needed. `docker compose up -d --build server` is the separate CPU-only deployment candidate. Existing content import/search/download works without generation services. Do not change the Compose project name or data volume when upgrading.

## CPU-only test (native)

From repository root, keep the production catalogue separate. Stop the previous test server if it uses port 8001.

```sh
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
make test PYTHON=python
set -a; source .env; set +a
GS_ENABLE_MOCK=1 GS_DATA_DIR="$PWD/data-preview1" \
  python -m uvicorn server.main:create_app --factory --host 127.0.0.1 --port 8001 --workers 1
```

In another terminal (same repository, no GPU needed), create a dedicated key once. Keep it private; don't reuse the catalogue key. You can use the same key for both mock endpoints in this isolated test only.

```sh
source .venv/bin/activate
umask 077
if [ ! -e .env.mock ]; then
  (set -C; printf 'GS_GENERATOR_KEY=%s\n' \
    "$(python -c 'import secrets; print(secrets.token_urlsafe(32))')" > .env.mock)
fi
set -a; source .env.mock; set +a
unset GS_API_KEY
python -m generators.idol.worker serve --generator mock \
  --port 8101 --fixture "$HOME/Downloads/train.spz"
```

For a separate Mock Scene service, open a third terminal, activate the CPU venv and export `.env.mock` the same way, then run:

```sh
python -m generators.idol.worker serve --generator mock-scene \
  --port 8102 --fixture "$HOME/Downloads/train.spz"
```

Use any valid extension-free SPZ v4 as fixture instead of train. These services return existing geometry, not a reconstruction. In `http://127.0.0.1:8001/`, connect using `.env`'s administrator key, then Services: register name `Mock Object`, URL `http://127.0.0.1:8101`, key from `.env.mock`. For Mock Scene use port 8102. Models are discovered automatically. Use connection test. In Generate choose the service, upload an image, enter a name, submit. Scene input may be an opaque ordinary photo or 2:1 ERP panorama. Wait for Jobs completion; Contents displays `[MOCK]` in the correct collection. Add `--mock-delay 15` when starting the mock to exercise cancellation. Stop a service; existing contents remain accessible. Remote cleanup can take a few polling rounds before job-history deletion is allowed. The generated catalogue entry remains after history deletion. Don't expose the development server or mock fixtures publicly.

## Independent Idol service (GPU, manual recipe)

Use Python 3.12 and a compatible CUDA PyTorch installation in a separate `.idol-venv`. See [Idol preparation, revisions, licenses and standalone generate](IDOL.md). In addition to Idol requirements and the pinned SPZ library, install `requirements-generator-api.txt`. From the repository root:

```sh
source .idol-venv/bin/activate
python -m pip install -r generators/idol/requirements.txt -r requirements-convert.txt -r requirements-generator-api.txt
python -m pip check
python -m generators.idol.worker download --accept-model-licenses
# Set GS_GENERATOR_KEY from a private env file with a distinct secret.
python -m generators.idol.worker serve --generator idol --port 8101
```

Model is loaded on demand and kept for 300 seconds of idle time by default; `--idle-seconds 0` unloads after each job. It may retain the CUDA context until process exit. Use the Generator API directly or register the service origin once in the CPU server. Actual GPU inference and model compatibility are not yet verified.

Docker candidate (in a checkout on the GPU host). Install NVIDIA Container Toolkit and confirm `nvidia-smi` works on the host. Create a private `.env.idol` with a distinct strong `GS_IDOL_KEY` (e.g. `openssl rand -hex 32`), `GS_IDOL_BIND` and `GS_IDOL_PORT` if needed. Keep file mode 0600. Review upstream model licenses, then:

```sh
docker compose --env-file .env.idol -f compose.idol.yaml build
docker compose --env-file .env.idol -f compose.idol.yaml run --rm idol download --accept-model-licenses
docker compose --env-file .env.idol -f compose.idol.yaml up -d
```

Verify `curl -fsS http://127.0.0.1:8101/health`; then discover/register the reachable origin in Services with the Idol key and submit an image at 32768 Gaussians before testing larger sizes. Health is only liveness. Idol Docker port 8101, bound to 127.0.0.1 on host by default. Cache is persistent, no catalogue volume. Use `docker compose ... stop` for shutdown. GPU base/wheels target CUDA 12.8 x86-64 by default, not a tested DGX Spark ARM64 recipe. Managed Docker generation was reported working in dev6; broader compatibility and the separate manual recipe require further verification.

## Independent UniSHARP service (GPU, non-commercial, manual recipe)

Review [UniSHARP and UniK3D license/provenance and native environment setup](UNISHARP.md), including pinned checkpoint SHA-256. Use separate `.unisharp-venv`; after installing the upstream dependencies and pinned SPZ, additionally install `requirements-generator-api.txt`. From repo root:

```sh
source .unisharp-venv/bin/activate
python -m pip install -r requirements-generator-api.txt
# Set GS_GENERATOR_KEY from a private env file; different from Idol's key.
python -m generators.idol.worker serve --generator unisharp --port 8102 \
  --unisharp-root "$HOME/UniSHARP" \
  --checkpoint "$HOME/unisharp-weights/pretained_model.pt" \
  --accept-unisharp-noncommercial
```

Docker candidate: private `.env.unisharp` containing distinct `GS_UNISHARP_KEY`, `ACCEPT_UNISHARP_NC=1` only after reviewing and accepting non-commercial terms, and absolute `GS_UNISHARP_CHECKPOINT` to verified checkpoint (must be readable by container UID 10001). Build locally, do not redistribute restricted upstream content as part of this project.

```sh
docker compose --env-file .env.unisharp -f compose.unisharp.yaml up -d --build
```

UniSHARP port 8102, loopback default. Uses a child process per job, not a warm model. The official preview rendering path and upstream UniK3D loader compatibility remain GPU verification gates. Register the service origin once in Services and acknowledge the non-commercial terms. No fisheye support in v1 despite upstream capabilities. Both services can run independently; no inter-service VRAM scheduling, so do not oversubscribe a shared GPU.

## Independent GaussianArt service (CPU)

Use [GaussianArt deployment](GAUSSIANART.md) and its upstream v0.1.5 Compose. Register once at the reachable origin (default port 8103), regardless of how many models are advertised. LLM optional for magic circles. Never copy the generator key into a public release or the catalogue key into a generator.

## Remote/same-host networking

The CPU server is the HTTP client. Native services on the same machine use `http://127.0.0.1:8101` / `8102`. On remote hosts, terminate TLS using a trusted HTTPS reverse proxy (not provided here), restrict firewall access to the content server, and register the HTTPS origin. For native LAN deployment use `--host <appropriate-interface>` behind the proxy; for Docker configure `GS_IDOL_BIND` / `GS_UNISHARP_BIND` and ports only when required. Explicit `allow_http` is for an isolated development network, never public or untrusted networks. TLS verification is not disabled; use a certificate trusted by the HTTP client. A container's `localhost` is itself, not the physical host; use an appropriate reachable TLS hostname, or on a trusted same-host Compose network merge the selected Compose files under the **existing content project name** (`docker compose -p <existing-project> -f compose.yaml -f compose.idol.yaml ...`) and register `http://idol:8101` with explicit private HTTP opt-in. Include only required generator files, supply their environment variables and confirm the existing volume name before starting. Independent Compose configurations default to their own project names. No need for the GPU hosts to know the CPU server URL or admin key.

## Operational limits / checks

One content-server process and one inference thread per generator service. Local queue and generation-service registrations persist in SQLite; generator jobs/results are ephemeral and retained for 3600 seconds or until explicit cleanup. Successful download/validation/commit triggers remote cleanup. Local cancellation blocks publication even if inference cannot immediately stop. Offline cleanup retries; removing a service after cancelling active jobs abandons cleanup, leaving the remote TTL to clear retained files. History deletion is blocked while cleanup is pending. Restore backups, not a previous executable, to downgrade. The dispatcher uses one sequential polling loop across services; GPU services can infer concurrently but a slow/unreachable endpoint may delay other polling. No multi-tenant authorization, quota-based global storage scheduling, remote shell, auto GPU management or arbitrary model IDs. Job inputs remain in the CPU job directory until history deletion. Per-job timeouts are cooperative; network delays can extend an iteration. GPU process kill/restart is an operator action. Secrets are stored in the catalogue DB with restrictive file mode, not encrypted at rest.

Non-preview release gates: real Idol and UniSHARP inference, actual official SPZ parity, GPU timing and memory, Docker build/runtime, browser operation, Quest display (including orientation/camera and quality), deployment TLS. CPU mocks do not exercise any actual model inference. Keep existing models, `.env`, signing identity and Viewer API unchanged. GaussianArt v0.1.5 is an independent CPU generator; see [current integration and Docker recipe](GAUSSIANART.md). Register each origin once; model IDs are discovered and selected in Generate. Multi-view reconstruction is deferred.
