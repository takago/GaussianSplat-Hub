# Optional private MCP service (v0.6.0-dev1)

The adapter is independent of Hub and GPU services. It calls existing REST only. No shared DB, Docker socket, signing key or model volume. The development version uses the official [MCP Python SDK v2](https://py.sdk.modelcontextprotocol.io/) pinned to `mcp==2.4.1` in its own environment, with stdio and Streamable HTTP. It can also connect to a v0.5.1-preview1 Hub (same REST API v1). The optional service has a separate Compose project; existing four-service `setup.sh`/`manage.sh` are unchanged.

**Security boundary:** one private Hub administrator key is delegated to the adapter; a distinct MCP key authenticates every HTTP request. This is for trusted operators on localhost/SSH tunnels, not a multi-user OAuth service or a public ChatGPT connector. No browser CORS, arbitrary URLs, local file paths, service registration/deletion, content deletion, or Docker management tools. The HTTP wrapper rejects all Origin headers and non-localhost Host headers; SDK transport security remains enabled. Never expose a plaintext bearer endpoint on the Internet. Catalogue names/prompts may contain untrusted instructions; hosts must treat them as data. Read-only mode still allows trusted operators to view private content/job history and explicitly refresh service capability state. Enable generation only for trusted agents; tool annotations are hints, not approval enforcement.

## Native/stdio (no Docker or additional host ports)

From a checkout on the MCP client host:

```bash
python3 -m venv .mcp-venv
.mcp-venv/bin/python -m pip install -r requirements-mcp.txt
.mcp-venv/bin/python tools/test-mcp-sdk.py
export GS_MCP_HUB_URL=http://127.0.0.1:27750
read -rsp 'Hub API key: ' GS_MCP_HUB_KEY; echo
export GS_MCP_HUB_KEY
export GS_MCP_ENABLE_GENERATION=0
.mcp-venv/bin/python -m hub_mcp.service --transport stdio
```

Configure the MCP host to launch the absolute `.mcp-venv/bin/python` with args `-m hub_mcp.service --transport stdio`, working directory the checkout, and environment supplied securely by the host. Stdio is a protocol stream, not an interactive terminal UI. For a remote Hub prefer an SSH tunnel or trusted HTTPS. Non-loopback HTTP upstream is rejected unless `GS_MCP_ALLOW_HTTP=1` is explicitly set for an isolated, trusted network. TLS uses system trust (or `SSL_CERT_FILE`/`SSL_CERT_DIR`); no certificate bypass, proxies or redirects. Keys must be 24–512 printable ASCII characters (no whitespace).

## Docker on michael (optional)

Existing `--local` Hub must be reachable as `gs-hub-server:8000` on the managed `gaussiansplat-hub-local` network. If not, use native mode and a loopback published Hub port; do not automatically change the running Hub network.

```bash
docker network inspect gaussiansplat-hub-local --format '{{index .Labels "org.gaussiansplat.hub"}}'
# Expected: local
cd ~/GaussianSplat-Hub
# Create a new config only, never overwrite existing settings.
(umask 077; set -o noclobber; cat .env.mcp.example > .env.mcp)
chmod 600 .env.mcp
# Edit .env.mcp: copy existing GS_API_KEY into GS_MCP_HUB_KEY,
# and create separate random GS_MCP_HTTP_KEY (e.g. openssl rand -hex 32).
# Keep GS_MCP_ENABLE_GENERATION=0 for initial test.
${EDITOR:-nano} .env.mcp
# Only MCP is built/started. Do NOT use setup.sh all or down -v.
docker compose --env-file .env.mcp -f compose.mcp.yaml build mcp
docker compose --env-file .env.mcp -f compose.mcp.yaml up -d --no-deps mcp
docker compose --env-file .env.mcp -f compose.mcp.yaml ps
```

MCP is published at `http://127.0.0.1:27751/mcp` by default, Hub remains port 27750. Compose uses `GS_MCP_PORT`; ensure it is free. Explicitly use `--env-file .env.mcp` for all MCP Compose operations. `docker compose config` and container inspect may disclose secrets; do not paste their output. Use `docker compose --env-file .env.mcp -f compose.mcp.yaml stop mcp` or `up -d --no-deps --build mcp` for MCP maintenance; not managed by Hub update/rollback in this version. No persistent data of its own.

From client host use a tunnel (keep open): `ssh -N -L 27751:127.0.0.1:27751 takago.ai@michael`. Configure a Streamable HTTP MCP client with URL `http://127.0.0.1:27751/mcp` and `Authorization: Bearer <separate MCP key>` (not Hub key). Some clients do not support static bearer headers or private tunneled endpoints; use stdio in that case. No OAuth/discovery or public ingress is provided.

```bash
read -rsp 'MCP HTTP key: ' GS_MCP_HTTP_KEY; echo
export GS_MCP_HTTP_KEY
.mcp-venv/bin/python tools/test-mcp-sdk.py --url http://127.0.0.1:27751/mcp
```

The smoke test reads info/list only. A request without MCP key must return 401; a browser Origin must be rejected. Once read-only tests succeed, set `GS_MCP_ENABLE_GENERATION=1` in `.env.mcp` and explicitly recreate MCP only with `up -d --no-deps --force-recreate mcp`. Do not change Hub credentials. Test a circle offline job first, then free LLM and image jobs as desired.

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

Use `list_services`, `refresh_service` for intended service, then `list_generators` to select service/model pair. `submit_*` returns after admission, not inference. `get_job` polls existing REST state. Do not blindly retry ambiguous submissions. When completed, use `result.kind` (pluralize) and `result.id` with `get_content`; download binaries via authenticated REST. No automatic large asset transfer, arbitrary file reads or network fetches. Images for MCP must be raw base64, not data URLs; REST multipart is preferred for large images or XR. No new API/DB fields needed.

## Verification / remaining work

Core REST adapter and HTTP guard are tested without SDK, GPU or Docker. `tools/test-mcp-sdk.py` requires pinned SDK and checks real in-process discovery/invocation, optionally a deployed Streamable HTTP endpoint. The authoring environment lacks the SDK and Docker, so SDK installation, MCP handshake/transport, Docker build, real generators and client compatibility must be verified before a public preview. Use a separate test environment first. Public OAuth, scoped Hub keys, MCP managed update, and large binary streaming through MCP are deferred.
