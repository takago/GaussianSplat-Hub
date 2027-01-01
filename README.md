# GaussianSplat-Hub v0.7.7

TLS now uses existing host certificates and CA trust; new catalogues can run without a signing key. Existing signing settings and signed content remain intact. Generator discovery remains persistent, and REST API v1 is unchanged. MCP uses the same verified HTTPS endpoint and API key (`GS_API_KEY`) as REST, with an explicit Host allowlist. For upgrades use the reviewed v0.7.7 manager and preserve the running configuration and signing setting. See [TLS and key management](docs/TLS.md), [API](docs/API.md) and [release checks](docs/RELEASE-CHECK.md).

[日本語](README.ja.md) | [REST API](docs/API.md) | [MCP](docs/MCP.md) | [Deployment](docs/DEPLOYMENT.md)

**A self-hosted platform for generating, managing and delivering 3D Gaussian Splatting (3DGS) content.**
Create 3D assets from images or text, browse them in a web viewer, and use them from XR applications or AI agents. Developed by Takago Laboratory, Kanazawa Institute of Technology. Formerly GaussianSplat-Server.

**New in v0.7.7:** [Idol-oriented prompt refinement](docs/AI-SERVICES.md#idol-oriented-prompt-refinement-v076) adapts the image composition to the subject and intended reconstruction. Refinement is automatic for text-to-object and text-to-scene when a Hub LLM is assigned; the WebUI and API support explicit opt-out.

## What can it do?

| Task | Interface or service |
|---|---|
| Upload, search, view and download 3D assets | Web UI and built-in 3D viewer |
| Reconstruct objects or scenes from photographs | Optional Idol / UniSHARP generators |
| Generate 3D objects or panoramic scenes from text | External image/panorama API → Idol / UniSHARP |
| Test an LLM or image generator without registering assets | AI Test / Playground |
| Generate animated circles and 3D art from text | Optional GaussianArt generator |
| Integrate with Unity, StereoKit, Python and others | REST API, OpenAPI, five language examples |
| Search or generate assets from an AI agent | Optional embedded MCP |
| Maintain, update and back up the installation | `manage.sh` |

Supports SPZ and compatible Gaussian GLB, including animation. PLY/SPLAT import uses the official SPZ encoder. SHA-256 and optional ES256 signatures support verified delivery. The Hub itself is CPU-only; generators can run on separate machines.

```mermaid
flowchart TD
    A[Web browser] --> H[GaussianSplat-Hub]
    B[XR and applications / REST] --> H
    C[AI agent / MCP] --> H
    H --> D[(Assets, jobs, signing key)]
    H --> I[Idol / GPU]
    H --> U[UniSHARP / GPU]
    H --> G[GaussianArt / CPU]
    H --> AI[External LLM / image generation APIs]
```


## 1. Quick start (Linux + Docker)

Install Git, Python 3.11+, Docker Engine and Docker Compose v2.24.4+ (or a compatible newer release). Run as a user authorized to use Docker.

```bash
git clone --branch v0.7.7 https://github.com/takago/GaussianSplat-Hub.git
cd GaussianSplat-Hub
bash setup.sh server --port 8000
bash manage.sh status
```

The first build includes the Viewer and official SPZ encoder. No GPU is required.

1. Open **http://127.0.0.1:8000/** in your browser.
2. Enter `GS_API_KEY` from the generated private `.env` and click Connect.
3. Upload an SPZ or GLB model under Contents, choosing Scene or Object.
4. Search the catalogue and open a model in the viewer.

Loopback is the default bind. For a remote host, use an SSH tunnel such as `ssh -N -L 8000:127.0.0.1:8000 USER@HOST`, then open the same local URL. Restrict ingress and use trusted HTTPS for network access; do not expose bearer keys over untrusted HTTP.

For LAN/VPN use, prefer verified HTTPS using your existing CA. Caddy (recommended) or Nginx terminates TLS outside the Hub using the host certificate/key. Bind the HTTP backend to loopback. The optional Compose CA overlay mounts only the host trust bundle read-only. New installations use `GS_SIGNING=auto` (unsigned without a key). Keep signing enabled for Unity clients at GS-DotNet v0.2.6; StereoKit supports optional signatures. See [TLS setup and migration](docs/TLS.md).

## 2. Generate content (optional)

Install only the generators you need. For a **new** same-host setup, `--local` creates the private Docker network and registers services automatically. For an existing standalone Hub, review [same-host setup](docs/DEPLOYMENT.md#same-host--同一ホスト) first.

```bash
bash setup.sh server gaussianart --local
bash setup.sh idol --local --accept-idol-licenses
bash setup.sh unisharp --local --accept-unisharp-nc
```

| Generator | Input → output | Requirements |
|---|---|---|
| [Idol](docs/IDOL.md) | Photo → Object / SPZ | NVIDIA GPU, review model licenses |
| [UniSHARP](docs/UNISHARP.md) | Photo/panorama → Scene / SPZ | NVIDIA GPU, non-commercial terms |
| [GaussianArt](docs/GAUSSIANART.md) | Text → SPZ / animated GLB | CPU; LLM for free generation, not required for circles |

Use license flags only after reviewing and accepting the relevant terms. GPU services do not share a VRAM scheduler. For a remote generator, register its reachable URL and dedicated key once in **3DGS生成サービス** (3DGS generators). Choose a model in Generate, monitor Jobs, and open the validated result in Contents.

Configure the GaussianArt LLM on its generator host with `bash manage.sh config gaussianart` and test connectivity with `bash manage.sh test-llm gaussianart`. [Detailed deployment guide](docs/DEPLOYMENT.md).

### Text-to-Object and Text-to-Scene

**Example: create a bowl of ramen from text.**

1. In **3DGS生成サービス** (3DGS generators), confirm that Idol is online.
2. In **外部AIサービス** (External AI), register your OpenAI-compatible image endpoint (base URL including `/v1`, model, optional API key and image size). Assign it to the Object image role. Optionally register an LLM and assign it to Hub prompt rewriting.
3. Open **AI Test**. Try the LLM or image service alone, then choose Text-to-3DGS, select Idol, enter a name and prompt, and run **Generate and register**. Inspect the intermediate image, job state and finished 3D asset. Single-service tests do not create catalogue entries; full generation does.

For a Scene, assign an actual equirectangular 360°×180° panorama provider and use UniSHARP. A 2:1 image alone is not proof of spherical projection. The panorama pipeline is implemented and mock-tested; real provider/geometry quality is not yet established. Unassigned features remain disabled. No external model weights are bundled.

In **Generate**, use an image file, paste an image (Ctrl+V / ⌘V), capture a webcam frame (HTTPS or localhost), or enter a text prompt. Image preview precedes upload. The existing generator and job APIs are shared with MCP and REST.

External AI services can be edited in place. LLM effort `auto` omits `reasoning_effort`; explicit values are sent unchanged. TLS verification is on by default. Prefer a trusted CA over disabling it. Model-list checks do not request inference; connection tests and AI Test may incur provider charges (inline notice, no recurring billing dialog).

To use a registered LLM for managed GaussianArt, assign the Art role, finish jobs and explicitly run `bash manage.sh sync-ai gaussianart --ack-stop`. Managed Art v0.1.6 also synchronizes the explicit TLS verification setting (enabled by default). Update Art separately before syncing. [AI setup and API contract](docs/AI-SERVICES.md).

## 3. Use from programs (REST API)

No dedicated SDK is required. The running Hub provides Swagger UI at `/docs` and OpenAPI at `/openapi.json`.

```bash
export GS_HUB_URL=http://127.0.0.1:8000
read -rsp 'Hub API key: ' GS_API_KEY; echo
export GS_API_KEY
bash examples/curl/hub.sh list objects
python3 examples/python/hub.py list scenes
```

| Language | Example |
|---|---|
| Shell / curl | [hub.sh](examples/curl/hub.sh) |
| Python | [hub.py](examples/python/hub.py) |
| C# / .NET | [Program.cs](examples/csharp/Program.cs) |
| JavaScript / Node.js | [hub.mjs](examples/javascript/hub.mjs) |
| C++ / libcurl | [hub.cpp](examples/cpp/hub.cpp) |

The [example guide](examples/README.md) covers generation requests, asynchronous jobs, retrieval and SHA-256 verification (C++ demonstrates JSON operations only). See [REST API](docs/API.md) for the complete contract. Do not distribute the Hub administrator key in public client apps. For XR rendering, see [GaussianSplat-DotNet](https://github.com/takago/GaussianSplat-DotNet).

## 4. Use from AI agents (embedded MCP)

MCP shares the Hub port at `/mcp`; no separate container is needed. It is disabled by default. Pause all client writes and finish jobs before enabling it:

```bash
bash manage.sh config-mcp server --mcp-mode read --ack-stop
```

Use the existing Hub `GS_API_KEY` for `Authorization: Bearer <Hub API key>`; no separate MCP key or prompt. Share this administrator credential only with trusted clients. When upgrading from v0.7.4, the old MCP key stops working as soon as the new image starts. Reapply the existing MCP mode to remove the legacy key from the active overlay; backups retain prior settings. For Caddy HTTPS on a private LAN/VPN, add the exact external Host (including non-default port):

```bash
bash manage.sh config-mcp server --mcp-mode read --mcp-hosts michael.example.edu:37750 --ack-stop
```

Then use `https://michael.example.edu:37750/mcp` with the trusted CA. Local HTTP/SSH tunnels remain supported; no Host rewriting is needed.

```bash
python3 -m venv .mcp-venv
.mcp-venv/bin/python -m pip install -r requirements-mcp.txt
.mcp-venv/bin/python tools/mcp-tester.py --url http://127.0.0.1:8000/mcp hub_info
```

After read tests, optionally change the mode to `generate`, or use `off` to disable MCP. Both use the same command and `--ack-stop`. This is a private interface, not a public OAuth or multi-user service. [MCP setup, examples and security](docs/MCP.md).

## 5. Maintain the installation

| Operation | Command |
|---|---|
| Status / running versions | `bash manage.sh status` / `bash manage.sh version` |
| Logs | `bash manage.sh logs server` |
| Stop / start | `bash manage.sh stop server` / `bash manage.sh start server` |
| Check releases | `bash manage.sh check-update` |
| Plan an update | `bash manage.sh update server --target v0.7.7` |
| Back up | `bash manage.sh backup server --ack-stop` |
| Plan recovery | `bash manage.sh rollback server` |

Pause all writes, edits and direct generator clients; finish jobs and remote cleanup before maintenance. `--ack-stop` acknowledges these conditions; it does not enforce an admission lock. Applying an update or rollback requires `--apply --ack-stop`. The selected service alone is recreated and production data is never automatically overwritten. Use the managed commands rather than bare Compose in a managed deployment. Keep private backups securely off-host.

- [Deployment](docs/DEPLOYMENT.md) / [Maintenance](docs/MAINTENANCE.md) / [Backup and restore](docs/BACKUP-RESTORE.md)
- [Security](docs/SECURITY.md) / [Native setup, development and tests](docs/DEVELOPMENT.md)
- [Release notes](RELEASE_NOTES.md) / [Release verification](docs/RELEASE-CHECK.md)

## For developers: prepare a release

Run `bash publish.sh doctor`, `bash publish.sh bootstrap`, then `bash publish.sh prepare` in a reviewed development checkout. These commands do not publish anything. See [release verification](docs/RELEASE-CHECK.md) for prerequisites, acceptance and publication.

## License and citation

The Hub code is [MIT licensed](LICENSE). Generators, models and third-party libraries have their own terms; see [third-party notices](THIRD-PARTY-NOTICES.md). For research use, cite the exact version via [CITATION.cff](CITATION.cff) and separately acknowledge upstream models.
