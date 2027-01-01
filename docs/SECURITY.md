# Security and asset delivery

See [TLS and key management](TLS.md) for Caddy/Nginx external TLS termination, read-only CA mounts, client compatibility.

- Content signing is removed in v0.7.9-dev2. Authenticate the endpoint using trusted HTTPS, verify manifest identity, revision, asset roles, length and SHA-256 before loading. A hash from an untrusted endpoint does not prove authenticity. Offline verification checks integrity only; it does not establish sender identity or freshness.
- Certificate validation defaults to ON. A development-only per-service bypass cannot protect API keys from impersonation. Prefer a trusted internal CA. No arbitrary user URL or remote code execution in the content server; administrators may register trusted Generator API origins.
- API key required for mutations; default all reads require it. Public-read mode is explicit. One key is currently an administrator key; do not distribute it to untrusted readers. A separate read-only key / scoped authorization is deferred; public reads are deliberately public. Restrict access and use HTTPS and firewall. `/health` and management page are public; the management page requires the key to operate. No CORS enabled. Do not log secrets. API key in browser memory only; do not use remote HTTP with secrets. Swagger UI uses external UI assets by default, so disable/exclude `/docs` behind the proxy for restricted deployments if needed.
- Bounded model file/record counts, strict SPZ TOC and one ordinary Zstd frame per attribute, no dictionaries, bounded windows and output, quaternion/opacity checks; GLB checks a limited self-contained subset, accessor ranges, finite data, hierarchy and animation. Native code remains an attack surface; use trusted sources, nonroot containers, memory cap, reverse proxy body/rate/concurrency limits. Per-file and request limits exist, total storage quota, robust DoS resistance and multi-tenant authorization are not implemented. A single processing import at a time; native conversion is an isolated subprocess with timeout, not a security sandbox.
- SQLite and file storage use same-volume staging and atomic rename before DB commit. Single process only. A crash between rename and commit or deletion can leave orphan directories; no automatic garbage collection. Stop service before backup/restore; back up configuration, database and files together. Do not share data directory across independent server instances.

## Offline test

Save the API detail JSON and all listed asset files in a directory with manifest filenames. Run:

```sh
python tools/verify-download.py envelope.json ./download
```

This tool checks lengths and SHA-256 against the saved manifest, not its authenticity. This tool does not decode geometry and is not the Viewer client.

## Optional Generator API boundary (preview1)

The content server is the HTTP client. No incoming worker API, shared signing key, Docker socket, remote shell, or process manager. Services are administrator-configured HTTP(S) origins, not arbitrary job input URLs; redirects, URL credentials, paths, fragments, query strings and environment proxy routing are rejected. TLS certificate verification is enabled by default; explicit per-service opt-out is development-only. Both Generator API and external AI use the system CA store or explicitly configured combined CA bundle. Loopback HTTP is allowed; remote HTTP requires an explicit per-service opt-in for isolated development networks only. Use a trusted TLS endpoint and firewall for remote use. Administrator service registration deliberately permits private-network endpoints; it is not a multi-tenant SSRF sandbox. Restrict administrator access and outbound network permissions. Do not register untrusted services.

Use a different generator bearer key for each service, never the catalogue admin key. Generator keys are stored in SQLite in the private data directory (not encrypted at rest); they are never returned by service APIs. Keep DB/WAL/backups and filesystem permissions private. No user-uploaded model code or checkpoints, no credentials in remote result URLs. Generator-side data is temporary; result descriptors and fixed paths are checked, payload sizes and hashes validated, and the existing catalogue transaction checks that the job is still active before publication.

Jobs, input images, and service configuration are administrator-only even with public content reads. Mock generators are restricted to isolated automated tests. Upstream inference code has its own license and execution risks. Run it as a separate unprivileged process/container with reviewed pinned code and weights. The UniSHARP subprocess is not intentionally given any API keys; code isolation still requires deployment restrictions. See [GENERATORS.md](GENERATORS.md).

## Preview1 editing and browser Viewer

Geometry remains immutable; edits create a new manifest revision. Old revisions may be replayed; no revocation guarantee. Thumbnail blobs are internal hash-named files with stable wire names. Back up all files and DB together. Browser static code is local and the renderer receives model bytes rather than credentials; use trusted HTTPS or loopback for Web Crypto. Do not expose writable Viewer assets. The text prompt is retained in admin-only job parameters and may be revealed by generated artwork; never include secrets.

## v0.4.0-dev1 discovery and samples

Administrator discovery accepts only a configured HTTP(S) origin and dedicated generator key; it uses the existing origin, redirect, proxy and TLS checks. Supported model IDs and metadata are matched to the pinned local contract. No provider settings, credentials or unknown metadata are forwarded. Job forms reject unknown and duplicate fields. Dispatch rechecks the advertised fields before sending a job; a capability change cannot silently enable an LLM parameter. The sample tool pins the v0.1.3–v0.1.5 release manifest SHA-256 values and verifies each local GLB before an explicit authenticated import. It never downloads from a manifest-provided URL, overwrites content, or auto-registers on startup. Existing catalogue authorization, format verification and storage remain unchanged.

## v0.4.0-preview1

Automatic discovery does not expand the allowlist or bypass noncommercial acknowledgement. The local UUID and persisted remote UUID are distinct for server-issued jobs; only a validated remote ID is used in fixed result paths. An Idempotency-Key contains the local job UUID, not credentials; remote restart/expiration can invalidate retry deduplication. Keep TLS verification enabled and do not send credentials over public plaintext HTTP. Back up before consolidating legacy service records. See [dev2](V040-DEV2.md).

## External AI and AI Test (v0.7.0)

External endpoints and role bindings are administrator-only, including model probes and playground requests. Provider keys are stored in the private SQLite database and backups, not encrypted at rest; they are not returned by settings APIs or MCP. Use separate keys and protect the volume and backup archives. The admin is trusted to choose private-network endpoints; this is not a multi-tenant SSRF boundary. Restrict egress at deployment. TLS verification is enabled by default; disabling it or using HTTP can expose credentials and prompts. Use a trusted CA. No redirects or environment proxy routing; image URL responses are limited to the configured origin with no provider bearer on download. Image size and type are bounded and validated for preview and durable jobs. Model-list tests do not infer; explicit inference tests may be billed, and there are no automatic paid-request retries. External services may retain submitted inputs; do not submit secrets. A cancelled/uncertain external request may still incur a charge. See [AI services](AI-SERVICES.md).
