# Hub 内蔵 MCP / Embedded private MCP (v0.7.7)

MCP Streamable HTTP is an optional interface at `/mcp` in the existing Hub process and port. The official MCP Python SDK is pinned to `mcp==2.4.1`. The adapter invokes the same REST API in-process via ASGI (no second TCP server, no direct DB access). REST, WebUI, generator APIs and persistent volume format remain unchanged. MCP is disabled by default, even if the SDK is installed. The former dev1 sidecar Docker recipe is removed; the stdio adapter remains available for clients that cannot send HTTP bearer headers.

**Security:** use the existing Hub administrator `GS_API_KEY` for both REST and MCP. Generation/cancellation tools are disabled unless explicitly enabled, but read mode is not a read-only credential: a holder of the shared key can call administrative REST endpoints directly. Distribute the key only to trusted administrators/agents. Every HTTP request to `/mcp` requires the shared key even if REST public reads are enabled. The HTTP guard rejects every Origin header and Hosts not on the exact allowlist (loopback is always allowed); the SDK validates the same allowlist independently. Host checking is DNS-rebinding protection, **not a network firewall**. Hub on `0.0.0.0` still exposes its port on the network. Restrict ingress and use SSH tunnels or trusted HTTPS where applicable; never expose bearer keys over untrusted plaintext HTTP. When using Caddy/Nginx, preserve the original Host including the non-default port; permit only the configured external authorities, and keep the HTTP backend private. Never rewrite Host to localhost. SSH tunnels and the stdio bridge over HTTPS REST remain supported. No OAuth, per-user credentials, arbitrary file paths/URLs, content deletion or Docker management tools. Tool annotations are hints, not an approval mechanism. The trusted operator can see private catalogue/job metadata. Treat returned metadata as untrusted data.

## 既存 Docker 環境 / Managed Docker

First update only the Hub image using the usual `manage.sh update server` procedure. The four base Compose definitions are byte-identical to dev1. MCP packages are installed in the CPU Hub image only, not Idol or UniSHARP. The Hub remains usable with MCP disabled. Finish jobs and remote cleanup and pause **all** client writes before updating or configuring MCP.

```sh
# Use a published release; see Maintenance for pre-release local-tag testing.
bash manage.sh update server --target v0.7.7
bash manage.sh update server --target v0.7.7 --apply --ack-stop
bash manage.sh version
# Configure embedded MCP read access (no new key or prompt).
bash manage.sh config-mcp server --mcp-mode read --ack-stop
```

The command checks the running image and Compose hash, refuses active jobs, saves the previous private configuration, recreates only Hub with the same image and topology, and verifies authenticated REST and MCP initialize. On a failed configuration/recreation probe it restores the previous configuration and attempts to restart the same image. It never restores/overwrites data. If recovery fails, stop and inspect the status/logs locally. The advisory management lock does not stop direct API/Docker clients. The configuration is stored in `.hub/mcp-server.json` (mode 600), included in private backups, and read by all managed Hub Compose commands. Do not copy its contents to public logs. Do not use bare `docker compose up` to bypass the managed overlay/image pin.

For v0.7.4 upgrades, keep the original overlay unchanged during image update. v0.7.5 ignores `GS_MCP_HTTP_KEY` and authenticates only with `GS_API_KEY` immediately on startup; switch existing clients to the Hub key. The manager accepts the old overlay for configuration-hash checks and old-image recovery, and probes the authentication expected by the actual image. After successful update, rerun `config-mcp` with the existing mode (`read` or `generate`), omitting `--mcp-hosts` to retain the allowlist. This removes the old key from the active overlay and running container; private backups/old recovery artifacts retain the old settings. Do not edit the overlay by hand. The old `.env.mcp` is preserved but ignored by the embedded runtime. Stop the old sidecar **after** testing the new endpoint, before enabling writes on both endpoints; pause old clients during migration. Check its ownership using Docker labels:

```sh
docker ps -a --filter label=com.docker.compose.project=gaussiansplat-mcp --filter label=com.docker.compose.service=mcp
# Only if the displayed container is the legacy dev1 MCP service:
docker stop gaussiansplat-mcp-mcp-1
```

No global prune, volume deletion or automatic sidecar removal. If its name differs, use the actual inspected container ID. Keep its config/image for temporary migration recovery. The only normal services after migration are Hub, Idol, UniSHARP, GaussianArt (as installed).

## Client test / クライアント試験

### Recommended: existing Caddy HTTPS on LAN/VPN

After upgrading the Hub with the existing settings, configure the exact HTTPS authority (not a URL). Pause jobs/writes before changing the MCP configuration; keep the previous mode if already enabled:

```sh
bash manage.sh config-mcp server --mcp-mode read --mcp-hosts michael.example.edu:37750 --ack-stop
```

Use the real hostname from the certificate SAN. Multiple names are comma-separated, e.g. `michael:37750,michael.example.edu:37750`. Do not use wildcards or allow arbitrary Hosts. A standard HTTPS URL without a port uses the bare hostname. Omission of `--mcp-hosts` preserves the previous list across read/generate changes; `--mcp-hosts ''` clears remote Hosts. Old managed overlays remain valid and preserve their existing Host list (local-only if none). Do not change the Caddy Host header. Restrict the Hub HTTP backend to loopback and the proxy to authorized LAN/VPN clients. After applying the new configuration, remove any former `/mcp` proxy block.

From the client, using its system CA trust (no certificate bypass):

```sh
read -rsp 'Hub API key: ' GS_API_KEY; echo
export GS_API_KEY
.mcp-venv/bin/python tools/test-mcp-sdk.py --url https://michael.example.edu:37750/mcp
.mcp-venv/bin/python tools/mcp-tester.py --url https://michael.example.edu:37750/mcp hub_info
```

Use `Authorization: Bearer <Hub API key>` in the MCP client. This is the REST administrator key. Browser Origin requests are intentionally not supported; this endpoint is for trusted native/agent clients, not public OAuth hosting.

### Alternative: local HTTP / SSH tunnel

From artemis use a separate terminal for the SSH tunnel (example published port 27750 on michael):

```sh
ssh -N -L 27751:127.0.0.1:27750 takago.ai@michael
```

The **client-local** port 27751 is optional; the server no longer needs that port. Use the actual bound Hub address if it does not listen on loopback. In another terminal:

```sh
read -rsp 'Hub API key: ' GS_API_KEY; echo
export GS_API_KEY
.mcp-venv/bin/python tools/test-mcp-sdk.py --url http://127.0.0.1:27751/mcp
```

Configure the MCP client with that URL and `Authorization: Bearer <Hub API key>`; this is a private tunnel, not a public ChatGPT connector. After read tests pass and the old sidecar is stopped, explicitly enable generation if desired:

```sh
bash manage.sh config-mcp server --mcp-mode generate --ack-stop
# Disable generation tools again (same Hub administrator key):
bash manage.sh config-mcp server --mcp-mode read --ack-stop
# Disable the endpoint entirely (removes the live overlay, backup remains):
bash manage.sh config-mcp server --mcp-mode off --ack-stop
```

The operator should pause clients and finish jobs each time. Configuration changes are separate from image updates; an earlier image rollback may refuse because configuration differs. For rollback to the pre-MCP image, disable MCP first, then review `manage.sh rollback server`; existing strict data/config compatibility checks still apply. No data is overwritten. If rollback is refused, do not bypass the checks.

## Native Hub / ネイティブ版

Install both requirements in the Hub environment. Set `GS_MCP_ENABLED=1`, the existing `GS_API_KEY` (24–512 printable ASCII without spaces when MCP is enabled) and `GS_MCP_ENABLE_GENERATION=0` in the process environment, then start Hub as usual. For HTTPS proxy access also set `GS_MCP_ALLOWED_HOSTS=michael.example.edu:37750` (comma-separated exact authorities). An invalid Hub key fails startup when MCP is enabled. Legacy `GS_MCP_HTTP_KEY` is ignored. With MCP disabled, SDK is not imported. Do not set `GS_MCP_HUB_URL` or `GS_MCP_HUB_KEY` for embedded MCP; the internal adapter uses the existing Hub credential in memory.

## Optional stdio bridge / クライアント側 stdio

For an MCP host that only supports stdio, retain the lightweight client-side bridge. It calls the Hub REST endpoint (including old compatible Hub releases). It is not a fifth Docker service. Install `requirements-mcp.txt` in a client-side venv and configure `GS_MCP_HUB_URL`, `GS_API_KEY`, `GS_MCP_ENABLE_GENERATION=0`. The old stdio-only `GS_MCP_HUB_KEY` name remains a compatibility alias for the same REST key when `GS_API_KEY` is unset. Launch `.mcp-venv/bin/python -m hub_mcp.service --transport stdio` with the checkout as working directory. The bridge delegates the Hub key, so use only trusted hosts. For remote REST use a tunnel or trusted HTTPS; non-loopback HTTP needs explicit `GS_MCP_ALLOW_HTTP=1` for private development. No TLS bypass. The former standalone HTTP bridge is removed; use the embedded endpoint for HTTP.

## Tools

| Tool | Purpose | Access |
|---|---|---|
| hub_info | Version, capabilities, signature policy | default |
| search_contents | Scene/object name search (paginated) | default |
| get_content | Manifest, signature, relative asset paths | default |
| get_signing_key | Public key / fingerprint (independent trust needed) | default |
| list_services | Registered IDs and state, no origin/key | default |
| refresh_service | Probe one known service to refresh capabilities | default |
| list_generators | Available service/model choices | default |
| list_jobs | Paginated job history | default |
| get_job | Poll status / result reference | default |
| submit_text_job | GaussianArt free or circle, async local job ID | opt-in |
| submit_image_job | Image models, raw base64 (decoded <=2 MiB) | opt-in |
| cancel_job | Cancel job; explicit confirm=true | opt-in |

Use `list_generators` to select a registered service/model pair. `list_services` and optional `refresh_service` diagnose connection failures; discovery is automatic. `submit_*` returns after admission, not inference. `get_job` polls existing REST state. Do not blindly retry ambiguous submissions. When completed, use `result.kind` (pluralize) and `result.id` with `get_content`; download binaries via authenticated REST. No automatic large asset transfer, arbitrary file reads or network fetches. Images for MCP must be raw base64, not data URLs; REST multipart is preferred for large images or XR. v0.7.2 also returns the persisted model and connection metadata exposed by REST.

## Verification / remaining work

Install `requirements.txt`, `requirements-dev.txt` and `requirements-mcp.txt` into one test venv for the embedded acceptance test. Run `python tools/test-mcp-sdk.py` (SDK discovery and tools), then `python tools/test-mcp-sdk.py --embedded` (real SDK, Uvicorn, disposable Hub in both read/generate modes). `--url` verifies the running endpoint. The regular CPU suite tests the ASGI bridge, auth separation, lifecycle, REST multipart and managed configuration with a substitute SDK ASGI app. It does not substitute for actual SDK/HTTP acceptance. The operator confirmed the embedded MCP on dev2. Recheck on this build; real generation and failure recovery require explicit deployment acceptance. Public OAuth and multi-user authorization are deferred.

## MCP Tester: 実機生成・ジョブ確認

Use the same client venv and either verified HTTPS or the SSH tunnel described above. The CLI lists advertised tool schemas when no tool is specified; it never retries a submission automatically. For the read-only tests:

```bash
.mcp-venv/bin/python tools/mcp-tester.py --url http://127.0.0.1:27751/mcp
.mcp-venv/bin/python tools/mcp-tester.py --url http://127.0.0.1:27751/mcp search_contents --args '{"collection":"objects","limit":3}'
.mcp-venv/bin/python tools/mcp-tester.py --url http://127.0.0.1:27751/mcp list_services
```

Examples below assume the **generate** mode. Set `GS_API_KEY` via hidden input or enter the Hub API key when prompted. Replace UUIDs with actual returned IDs. Submit exactly one job at a time and poll the returned local job ID:

```bash
# Discover the actual service and model pair.
.mcp-venv/bin/python tools/mcp-tester.py --url http://127.0.0.1:27751/mcp refresh_service --args '{"service_id":"SERVICE_UUID"}'
.mcp-venv/bin/python tools/mcp-tester.py --url http://127.0.0.1:27751/mcp list_generators
# A circle uses no LLM; select the actual advertised GaussianArt model.
.mcp-venv/bin/python tools/mcp-tester.py --url http://127.0.0.1:27751/mcp submit_text_job --apply --args '{"service_id":"SERVICE_UUID","model":"gaussianart-circle-animated","name":"MCP circle test","text":"Hub"}'
# Idol uses a small local image; explicitly approved, <=2 MiB.
.mcp-venv/bin/python tools/mcp-tester.py --url http://127.0.0.1:27751/mcp submit_image_job --apply --image photo.png --args '{"service_id":"IDOL_SERVICE_UUID","model":"idol","name":"MCP object test"}'
# Poll an actual returned job ID (do not resubmit on timeout).
.mcp-venv/bin/python tools/mcp-tester.py --url http://127.0.0.1:27751/mcp get_job --args '{"job_id":"JOB_UUID"}'
```

After completion, inspect `result.kind` and `result.id` and open the resulting asset in Contents. Cancellation requires `cancel_job --apply --args '{"job_id":"JOB_UUID","confirm":true}'`. Image input is read on the client, not by the Hub. Tool JSON is printed to the terminal; keep private metadata out of public logs. Generation can consume compute resources or LLM credits.

## Text-to-3DGS (v0.7.0)

`pipeline_capabilities` reports whether AI roles are assigned. Generation mode adds `generate_object_from_text` and `generate_scene_from_text`; see [examples and setup](AI-SERVICES.md#rest-and-mcp). Administration and external credentials are not exposed through MCP.

With optional signing, use verified HTTPS for unsigned content, verify any present signature using an independently trusted key, and always check hashes/lengths. `/v1/signing-key` may return 404 on a keyless catalogue. See [TLS](TLS.md).

For `generate_object_from_text` and `generate_scene_from_text`, omit `refine_prompt` to use the Hub default (refine if an LLM is assigned). Explicit `false` skips refinement; `true` requires an assigned LLM.
