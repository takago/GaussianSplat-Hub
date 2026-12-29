# GaussianArt integration (v0.4.0-preview1)

GaussianArt is an independent CPU generator, at the same layer as Idol and UniSHARP. The catalogue does not contain GaussianArt's implementation. Since v0.7.0 it can manage a shared external LLM connection and optionally refine image prompts; the Art planner remains independent. See [AI service assignment and sync](AI-SERVICES.md). Recommended upstream: [GaussianArt v0.1.6](https://github.com/takago/GaussianArt/tree/v0.1.6) (`b0d91ca58b5120e75c8ea35470c805f89df498bb`). The Generation API is unchanged; v0.1.6 adds explicit TLS opt-out while retaining host CA trust.

## Deploy on the generator host

For Hub-managed Docker installation and LLM testing see [deployment and LLM configuration](DEPLOYMENT.md#gaussianart-llm-configuration). The upstream independent deployment below remains supported.

Use GaussianArt's own Dockerfile and Compose file. The catalogue does not need to build an image when the generator already runs on another host.

```sh
git clone --branch v0.1.6 https://github.com/takago/GaussianArt.git
cd GaussianArt
cp -n .env.example .env
chmod 600 .env
# Edit .env: unique GS_GENERATOR_KEY, optional LLM endpoint/model/credentials.
# Use the appropriate host interface for GS_ART_BIND and restrict the firewall.
docker compose config --quiet
docker compose up -d --build
curl -fsS http://127.0.0.1:8103/health
```

Use a distinct key, never the catalogue key. Docker localhost is the container itself: configure an LLM URL reachable from the container. The upstream Compose mounts the Linux host CA bundle read-only (override with `GS_ART_HOST_CA_FILE` if necessary). Keep TLS and hostname verification enabled by default; use GS_ART_LLM_VERIFY_TLS=0 only on an isolated development network. On a remote host use verified HTTPS with restricted access; explicit private HTTP is only for an isolated development network. A change to `.env` or the CA bundle requires `docker compose up -d --force-recreate` (not a rebuild); it loses retained remote jobs. Finish or cancel jobs and complete cleanup first.

For native deployment, see the upstream [service guide](https://github.com/takago/GaussianArt/blob/v0.1.6/docs/SERVICE.md). The optional catalogue-side `make gaussianart-image ART_ROOT=/path/to/GaussianArt-v016` builds the exact upstream tag from tracked source only; use `compose.gaussianart.yaml` and the separate `.env.gaussianart.example` if needed. Do not build or start another service when one is already running. See [development notes](V040-DEV2.md) for network and migration details.

## Register once and generate

1. Open the running catalogue and connect with its administrator key.
2. In Services, enter name, reachable origin (e.g. `http://darkmoon:8103` in isolated development), and the GaussianArt `GS_GENERATOR_KEY`. Enable HTTP only when required on a trusted private network. Discover and register once, not once per model.
3. In Generate, select the service and its advertised generation mode/output format. Enter a unique artwork name and the mode-specific parameters. Use Jobs to follow progress. Completed outputs appear in Objects and can be viewed or downloaded.

| Model | Output | LLM |
|---|---|---|
| `gaussianart-static` | SPZ v4 | required |
| `gaussianart-animated` | animated GLB | required |
| `gaussianart-circle-static` | SPZ v4 | optional |
| `gaussianart-circle-animated` | animated GLB | optional |

SPZ models require the official encoder. A circle-only service without an LLM exposes no free models and no theme prompt. Circle text is required, center text and repeat optional, quality defaults to high (free generation: standard). Theme prompts cannot replace the literal inscription. LLM endpoint/model/key/reasoning settings are service-wide and not sent by the catalogue. See the upstream [API contract](https://github.com/takago/GaussianArt/blob/v0.1.6/docs/GENERATOR-API.md) and the [common contract](GENERATOR-API.md). Refresh connection/models when capabilities change. Older individual registrations can be consolidated using the identical URL/key/HTTP policy when idle; see [migration](V040-DEV2.md).

## Import examples without generation

```sh
python tools/import-gaussianart-samples.py --samples /path/to/GaussianArt/samples
python tools/import-gaussianart-samples.py --samples /path/to/GaussianArt/samples --apply
```

The first command validates pinned v0.1.3–v0.1.5 inventories and assets; the second imports into a running catalogue (administrator key from environment or hidden prompt). Identical versioned names and hashes are skipped; conflicting content is not overwritten. No automatic download or bundled GLB duplicates. v0.1.6 ships the unchanged v0.1.5 sample inventory and assets.

## Validation status

Developer reported successful Docker service startup on a separate host and invocation from Server dev2. Development CPU tests exercised the real v0.1.4 service (same API code as v0.1.5) with an offline Japanese circle, signed GLB publication, persisted remote job ID and cleanup, and seven v0.1.4 sample imports. Do not infer successful free LLM generation, official static SPZ, complete browser GPU rendering, Quest playback, or GPU inference from connectivity. Full catalogue Docker and GPU generator Docker/runtime validation remain pending.
