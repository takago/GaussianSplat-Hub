# GaussianSplat-Server v0.3.0-dev4 — independent GaussianArt integration

## Scope and evidence

Development candidate on v0.2.0-preview1 plus dev1–dev3. Uses the existing
`gaussiansplat.generator.v1` protocol; no GaussianArt implementation, model
weights, LLM client, or Python runtime dependencies are added to the catalogue.
The service is optional and should have its own runtime, API key, and LLM
settings. Do not share the catalogue's data directory, signing key or admin key.

This candidate is based on the developer-supplied GaussianArt v0.1.0-dev3
contract. The upstream repository/tag and `docs/GENERATOR-API.md` were not
retrievable in the authoring environment; exact upstream CLI, Docker build,
seed constraints, phase names and live compatibility remain to be checked.
The source-level CPU tests exercise real catalogue code and the real HTTP
client using simulated HTTP responses, not a real LLM or art generator.

## 1. Start GaussianArt independently

Use the GaussianArt dev3 checkout/archive and its own service guide (`docs/SERVICE.md`
and `docs/GENERATOR-API.md`). Install its service dependencies in its own venv
and configure its OpenAI-compatible LLM endpoint/model/API key there. Set a
separate generator bearer key of 24–512 printable ASCII non-space characters.
Start the service at `http://127.0.0.1:8103` (use the service's documented launch
command; it is not guessed here). Check `/health`, then authenticated `/v1/info`.
A service without its optional SPZ dependency may advertise only the animated
model; register only capabilities actually advertised. No server restart is
required when starting or stopping the remote service.

## 2. Catalogue Web UI

Start the catalogue as usual (`make run PYTHON=python`) after installing the Web
Viewer. Open `http://127.0.0.1:8000/` and connect using its administrator key.

In **Services** register each available GaussianArt model separately (same origin
and dedicated generator key; distinct registration names):

| Name example | Model ID | Input | Output |
|---|---|---|---|
| GaussianArt Animated | gaussianart-animated | text | GLB / Object |
| GaussianArt Static | gaussianart-static | text | SPZ v4 / Object |

Use the connection test after registration. Connection succeeds only when the
expected capability is advertised. In Generate select one service, enter a
catalogue name and a natural-language prompt, select draft/standard/high/ultra,
and optionally a seed. Text controls replace image controls automatically.
`standard` is the catalogue default. When seed is blank it is not forwarded.
The prompt is stored with administrator-only job parameters until job deletion;
it is not included in the catalogue description or signed public manifest.
The generated artwork may itself reveal the prompt; do not enter secrets.

Completed results are automatically validated and signed, then appear in Objects.
Click 閲覧 to display the generated result. All dev3 edit/move/thumbnail operations
remain available. Existing name uniqueness applies at publication; duplicate
names fail instead of replacing a previous artwork. Cancelling a job prevents
local publication, even if the remote service continues until a safe stop.

## 3. Optional Docker deployment template

The compose recipe deliberately uses a separately built, reviewed GaussianArt
service image. It does not guess the unpublished project's Dockerfile, Python
entrypoint or dependency pins. Build the image from the exact reviewed upstream
commit using the GaussianArt project's Docker instructions when available, tag
it with the commit, and use an immutable image digest where possible. The image
must run the HTTP service and listen on `0.0.0.0:8103` in its container. Do not
use `latest` or build unreviewed source. Native service startup is recommended
until the upstream image and its entrypoint have been verified.

```sh
cp .env.gaussianart.example .env.gaussianart
chmod 600 .env.gaussianart
# Edit GAUSSIANART_IMAGE and GAUSSIANART_SERVICE_ENV in .env.gaussianart.
docker compose --env-file .env.gaussianart -f compose.gaussianart.yaml config --quiet
docker compose --env-file .env.gaussianart -f compose.gaussianart.yaml up -d
```

The service is published only on host loopback. This configuration is for a
native catalogue on the same host. For a containerized catalogue, use a deliberately
configured shared private network or authenticated TLS endpoint; loopback inside
the catalogue container is not the host. Do not disable TLS verification or
share the catalogue volume. The remote HTTP development opt-in is only for
isolated trusted networks. Stop the optional container with the same compose
arguments and `down`. No Docker runtime or image build has been verified.

## 4. Common protocol extension

The original built-in image reference services retain their original model
allowlist, defaults and multipart submission. The catalogue has an extended
allowlist with model-specific capability descriptors. No schema migration is
needed: the model identifier already determines input/output, and the normalized
text fields fit the existing job `params` JSON. The existing content APIs and
manifest schema are unchanged. Older software cannot interpret the new text
job IDs; do not downgrade without restoring the pre-upgrade backup.

Catalogue submission: `POST /v1/jobs` with Bearer catalogue admin key, `name`,
`service_id` and either `image` (legacy multipart) or `prompt` (new text),
`quality` (default standard) and optional `seed`. Text and image are mutually
exclusive. Text limits in this candidate are 8192 UTF-8 bytes, nonblank, no NUL;
seed is a nonnegative signed 64-bit integer if supplied. The exact upstream seed
range is not verified. Remote submission uses URL-encoded form with `job_id`,
`model`, `prompt`, `quality`, and `seed` only if provided; legacy submission is
unchanged. Local retry uses the original UUID and persisted parameters.

Model capabilities:

```json
{"id":"gaussianart-static","kind":"object","input":"text","format":"spz","spz_version":4,"mock":false,"noncommercial":false}
{"id":"gaussianart-animated","kind":"object","input":"text","format":"glb","mock":false,"noncommercial":false}
```

No `spz_version` for GLB. The catalogue uses only fixed remote endpoints and
checks type, length, SHA-256, format, count and resource limits independently.
GaussianArt content is bounded at 16 MiB for this candidate. SPZ must be v4 and
SH0; GLB must satisfy the existing self-contained Gaussian GLB subset and contain
TRS animation. Object outputs cannot contain camera sidecars. Existing optional
thumbnail handling is retained; no thumbnail is required. Manifest content
filenames remain `model.spz` and `model.glb`. The remote service never signs the
catalogue manifest. Jobs report the output format derived from model capability;
current catalogue kind follows dev3 category edits. Existing cleanup and TTL
handling are unchanged.

## 5. Tests and remaining release gates

```sh
python -m pytest -q tests/test_gaussianart.py
make test PYTHON=python
(cd web-viewer && npm test)
```

The new tests include successful signed SPZ and animated GLB publication, form
encoding and optional seed, text validation, all four legacy image models,
remote error/hash/count/format/kind/camera/size mismatches, unsupported capabilities,
static GLB rejection, cancellation and restart. Run all tests on the actual
checkout; the authoring container could not clone GitHub and uses reconstructed
relevant source. Real GaussianArt, Web UI interaction, GPU rendering, Docker,
remote TLS, optional official encoder parity and Quest playback are still
release gates. Do not run the old v0.2.0-preview1 publisher; release preparation
will update version-specific checks and notices separately.

## Released upstream (v0.3.0-preview1 update)

This historical dev4 document predates the GaussianArt publication. The supported upstream is now [GaussianArt v0.1.0](https://github.com/takago/GaussianArt/releases/tag/v0.1.0), commit `f45f72f56c57bab29b93083f8fb93d377213bb11`. Its [API](https://github.com/takago/GaussianArt/blob/v0.1.0/docs/GENERATOR-API.md) and [service instructions](https://github.com/takago/GaussianArt/blob/v0.1.0/docs/SERVICE.md) confirm the text models, 8192-byte prompt limit, quality options, optional seed 0..2^63-1, 16 MiB result cap, port 8103 and no required camera/thumbnail. The developer reported the dev4-fix1 integration working; actual Docker and static SPZ acceptance remain separate checks. The quality names are sent to GaussianArt; its own quality-specific count caps are not additionally enforced by this catalogue.

Native upstream: install `.[service]` in the GaussianArt venv, configure its own `.env` including `GS_GENERATOR_KEY` and LLM settings, export it and run `gaussianart-serve --host 127.0.0.1 --port 8103`. Static capability requires the optional official encoder. Never reuse catalogue credentials.

To build the independent image (recipe, not verified here):

```sh
git clone --branch v0.1.0 https://github.com/takago/GaussianArt.git GaussianArt-v010
cd GaussianArt-v010
test "$(git rev-parse HEAD)" = f45f72f56c57bab29b93083f8fb93d377213bb11 && docker build -t gaussianart:f45f72f56c57 .
```

In the catalogue's `.env.gaussianart` set `GAUSSIANART_IMAGE=gaussianart:f45f72f56c57` and the path to the independent service `.env`, then use the existing optional Compose recipe. This loopback recipe is for a native catalogue on the same host. A containerized catalogue needs a reachable private network/TLS origin. The LLM URL must also be reachable from inside the GaussianArt container. No catalogue data, private signing key or admin key is mounted.
