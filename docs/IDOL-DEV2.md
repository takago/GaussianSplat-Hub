# v0.2.0-dev2 — asynchronous Idol / mock generation

> Historical development notes. dev4 replaces Pull deployment with the independent Generator API. Use [GENERATORS.md](GENERATORS.md) for current setup/commands; numeric, dependency and license notes below remain relevant.

Baseline: v0.1.0 (`29a2818c6fb92649c95de808f5f2b54fb61ac06c`) plus the dev1 patch.
The standalone dev1 `download` and `generate` commands remain. CPU-only server
has no PyTorch, Diffusers, CUDA, or rembg dependency. The new `serve` subcommand
polls the server with a separate worker credential. The existing manifest v1,
ES256 signing, download and ordinary upload APIs remain compatible with Viewer
v0.2.1; the server now reports `0.2.0-dev2` in `/health` and `/v1/info`.

## Native Linux test without a GPU (recommended first)

Use a separate test catalogue, not your live data or signing key. The test
server listens on port 8001 so your existing server can keep running.
Apply the dev2 patch on top of dev1 (or apply the cumulative mailbox on v0.1.0).

```sh
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
make test PYTHON=python
# Generate a separate secret without touching existing .env or overwriting it.
umask 077
if [ ! -e .env.worker ]; then
  (set -C; printf 'GS_WORKER_TOKEN=%s\n' "$(python -c 'import secrets; print(secrets.token_urlsafe(32))')" > .env.worker)
fi
set -a; source .env; source .env.worker; set +a
GS_ENABLE_MOCK=1 GS_DATA_DIR="$PWD/data-dev2" \
  python -m uvicorn server.main:create_app --factory \
  --host 127.0.0.1 --port 8001 --workers 1
```

The server requires an existing `GS_API_KEY` from `.env` (if missing, run
`bash tools/init-env.sh` first). `.env.worker` is private and gitignored.
In a second terminal, use the same CPU venv. Point `--fixture` at an existing
valid extension-free SPZ v4 that you can display in the Viewer. No official
encoder or GPU is needed for this mock route; only the normal CPU server
requirements and httpx (in requirements-dev.txt) are needed.

```sh
source .venv/bin/activate
set -a; source .env.worker; set +a
unset GS_API_KEY
python -m generators.idol.worker serve \
  --server http://127.0.0.1:8001 \
  --generator mock --fixture "$HOME/Downloads/train.spz"
```

Open `http://127.0.0.1:8001/`, enter the admin API key and connect. Choose
**Generate**, select **Mock (TEST ONLY)**, choose a PNG/JPEG/WebP image, enter an
Object name and submit. **Jobs** shows phase, status and actual registered
Gaussian count. The completed object appears in **Contents → Objects** with
`[MOCK]` prefix and `mock,test-only` tags. The file is the supplied fixture,
not a reconstruction of the image. The mock ignores the requested Gaussian
count and background-removal setting. The thumbnail is the input image.
Download the result and verify SHA-256/signature with `tools/verify-download.py`
or the existing Viewer. To test cancellation, restart the mock with
`--mock-delay 15`, submit another job and cancel while it is generating.
Cancellation revokes the lease, so no subsequent result can be registered.

For Quest testing on a trusted private LAN, use a trusted HTTPS endpoint if
possible. The new `data-dev2` has its own signing identity: provision its public
key through the existing trusted-key setup procedure; do not overwrite the
production profile. In an explicitly isolated development network you can
bind the server to the LAN interface and set `GS_PUBLIC_READ=1` for downloads
without exposing the admin key over plaintext HTTP. Do not expose the test
server to the internet. GPU worker uses a separate key, never the admin key.

## Actual Idol worker (GPU test deferred)

Follow `docs/IDOL-DEV1.md` to prepare `.idol-venv`, pinned snapshots and official
SPZ encoder. Use the GPU venv, not the CPU venv. The worker loads only after a
job is claimed, reuses the pipeline for subsequent jobs, and unloads after
300 seconds idle by default (`--idle-seconds 0` unloads after every job).
The CUDA context may retain some device memory until process exit. Runtime
metrics (load, inference, transfer, encoding and CUDA allocation) are logged.

```sh
source .idol-venv/bin/activate
set -a; source .env.worker; set +a
unset GS_API_KEY
python -m generators.idol.worker serve --server http://127.0.0.1:8001
```

Choose Idol in the UI. Mock and Idol queues are distinct. Do not enable mock
on a production catalogue. For a remote GPU host, set `GS_WORKER_TOKEN`
securely on the worker, point `--server` at an HTTPS origin, and use a trusted
certificate. `--allow-insecure-http` is a deliberate private-development-only
escape hatch (used for the isolated Compose network); no TLS bypass is supplied.
The server does not accept image URLs or user-supplied model repositories.

## Docker (configuration only, not validated in this environment)

Set a strong distinct `GS_WORKER_TOKEN` in the Compose environment (or export
from `.env.worker`). The original CPU image is unchanged in its dependencies.
The GPU image uses the dev1 CUDA-compatible PyTorch base installation and
requires NVIDIA Container Toolkit, an appropriate driver and enough RAM/VRAM.

```sh
set -a; source .env.worker; set +a
docker compose -f compose.yaml -f compose.idol.yaml run --rm idol-worker download --accept-model-licenses
docker compose -f compose.yaml -f compose.idol.yaml --profile idol up -d --build
```

The `idol-worker` profile is opt-in. Explicitly use `run --rm ... generate`
for the standalone dev1 route. The persistent model cache is separate; no
catalogue data volume or signing key is mounted in the GPU worker. The worker
has no published port. `.env` is not passed wholesale to the worker container.

## Public admin API (all require the admin Bearer key)

- `GET /v1/generators`: enabled flag and available generators/last poll online status.
- `POST /v1/jobs`: multipart `image`, `name`, `generator` (`idol` default or opt-in `mock`),
  `gaussians` (32768..1048576 in multiples of 32), `seed` (0..2^63-1),
  `background` (`auto/remove/keep`), `margin` (0..0.40). Returns HTTP 202 and a job.
- `GET /v1/jobs` (limit/offset), `GET /v1/jobs/{id}`: status and phase; result
  id equals job UUID. `created_at`/`updated_at` are Unix timestamps in seconds.
- `POST /v1/jobs/{id}/cancel` (empty JSON body `{}` is supported): immediately
  revokes lease for queued or running jobs; completed/failed returns 409.
- `DELETE /v1/jobs/{id}`: terminal jobs only; deletes job/input, **not** registered Object.
- All job endpoints are private even with `GS_PUBLIC_READ=1`.

Existing `GET /v1/objects/{id}` returns the usual signed envelope. The fixture
name/tag/description explicitly distinguish mock results. No manifest schema
changes or client-side rendering changes. The generated result is validated as
SPZ v4; actual Idol jobs additionally require SH0 and exact requested count.

## Internal protocol and failure behavior

Worker-only token (`GS_WORKER_TOKEN`, at least 24 chars, distinct from admin).
`POST /internal/worker/claim` with `{"generator":"idol"}` or `mock` returns a job
and a random lease token, or `{"job":null}`. Worker sends `X-GS-Lease` on the
job's `GET .../input`, `POST .../heartbeat` (JSON phase), `POST .../result`
(multipart model + optional thumbnail), `POST .../fail` (JSON code). Paths are
`/internal/worker/{id}/...`. Claim and heartbeat are independent of inference;
a background heartbeat renews the 90-second lease every <=5 seconds. Absolute
job deadline is 1800 seconds, not extended by heartbeats. Lease is never shown
to admin list API; credentials and tracebacks are not returned to users.

Job phases: preparing, loading, generating, encoding, registering. Status:
queued, running, completed, failed, cancelled. A worker may not claim a second
active job of the same generator. SQLite serializes claims. A job can be
cancelled while inference runs; the worker cannot interrupt every CUDA kernel,
but checkpoints and server-side lease checks prevent late publication. A
cancelled/stuck worker may still be occupying its GPU; do not assume immediate
physical GPU release. Timeouts are enforced on subsequent API/worker activity;
there is no separate sweeper. Running jobs are failed on server restart (queued
jobs persist). No automatic retry of GPU failures; submit a new job explicitly.
The worker retries only explicit import-busy 503 responses up to 10 times.

Catalogue publication and job completion use one SQLite transaction, with
same-volume atomic rename of validated staged assets. A stale/duplicate result
cannot insert another object. A hard crash between filesystem rename and DB
commit can still leave an orphan directory, as in v0.1.0. Do not delete files
by guessing; back up and inspect catalog.sqlite3 before manual cleanup. Keep
single server process; multiple independent servers on one data root are
unsupported. Job delete does not remove the object; object deletion does not
rewrite historic job status.

Bounds: 32 MiB input, 32 million pixels, single frame; 16 queued/running jobs
and 100 total job rows. Original input retained privately until terminal job
deletion. Existing body/format limits apply to output. Total filesystem quota,
automatic retention and per-user tenancy remain out of scope. Worker token is
trusted for generation result uploads only, not general catalogue operations;
any holder can claim enabled generator jobs, so distribute only to trusted
workers. No remote code from user-selected repos; dev1 fixed revisions remain.

## Verification and next step

CPU regression suite covers old catalogue/manifest behavior, worker/admin token
separation, invalid images/parameters, count/SH constraints, queue bounds,
lease expiry/restart, concurrent claims, cancellation/result race, duplicate
submission of results, signatures, actual HTTP worker upload and exact payload
download. The live mock test uses a synthetic valid SPZ test fixture (not an
Idol inference). Browser rendering/interaction, actual GPU inference, actual
SPZ encoder parity, Docker build/run, Quest display of this dev2 result still
require target-environment verification. Do not publish as a final release yet.
