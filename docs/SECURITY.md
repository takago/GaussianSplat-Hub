# Security and signed distribution

- Server writes a P-256 private key (`signing-key.pem`, mode 0600) on first startup. The key persists in the data volume. Back up securely, never commit it. Missing key with signed records fails startup. No automatic rotation or revocation mechanism; don't replace a key in place. Unsigned mode affects new registrations, not existing signatures.
- JWS compact (RFC 7515 / RFC 7518 ES256): protected header `alg=ES256`, `typ=JWS`, `kid=hex(SHA256(SPKI DER))`; payload is the exact UTF-8 JSON of the immutable manifest; Base64url without padding; signature is 64 bytes `r || s` (not ASN.1 DER). Verify the original encoded header/payload, not reserialized JSON. Compare the envelope's manifest against the verified payload and use the verified payload. Check expected server key, collection/id/revision, file roles, size and SHA-256 before loading. Do not trust keys obtained solely from an unverified TLS connection. Signed old content can be replayed; no freshness/revocation guarantee in v0.1.0. A signed manifest is not proof of safe geometry or license.
- Viewer v0.2.0 policies: required = reject missing or invalid signature; optional = accept truly unsigned content with a clear status, reject failed/unknown signature unless an administrator explicitly establishes trust; disabled = skip signature verification, still verify bounded file structure and digest if available. Never reinterpret a failed signature as absent. TLS independently defaults to certificate validation ON. A development-only per-server bypass is available, but cannot protect API keys from impersonation. Prefer a trusted internal CA. No untrusted arbitrary code or URL fetching by this server.
- API key required for mutations; default all reads require it. Public-read mode is explicit. One key is currently an administrator key; do not distribute it to untrusted readers. A separate read-only key / scoped authorization is deferred; public reads are deliberately public. Restrict access and use HTTPS and firewall. `/health` and management page are public; the management page requires the key to operate. No CORS enabled. Do not log secrets. API key in browser memory only; do not use remote HTTP with secrets. Swagger UI uses external UI assets by default, so disable/exclude `/docs` behind the proxy for restricted deployments if needed.
- Bounded model file/record counts, strict SPZ TOC and one ordinary Zstd frame per attribute, no dictionaries, bounded windows and output, quaternion/opacity checks; GLB checks a limited self-contained subset, accessor ranges, finite data, hierarchy and animation. Native code remains an attack surface; use trusted sources, nonroot containers, memory cap, reverse proxy body/rate/concurrency limits. Per-file and request limits exist, total storage quota, robust DoS resistance and multi-tenant authorization are not implemented. A single processing import at a time; native conversion is an isolated subprocess with timeout, not a security sandbox.
- SQLite and file storage use same-volume staging and atomic rename before DB commit. Single process only. A crash between rename and commit or deletion can leave orphan directories; no automatic garbage collection. Stop service before backup/restore; back up key, database and files together. Do not share data directory across independent server instances.

## Offline test

Save the API detail JSON and all listed asset files in a directory with manifest filenames. Obtain the public key PEM through a trusted channel (confirm fingerprint out of band). Run:

```sh
python tools/verify-download.py envelope.json ./download --public-key trusted-server.pem
```

Explicit `--allow-unsigned` permits only absent signatures; an invalid signature is never accepted. This tool does not decode geometry and is not the Viewer client.

## dev2 generation boundary

GPU workers have an independent token, no signing key or direct catalogue DB
access. Jobs and inputs remain admin-only, even for public content reads. Job
lease and terminal status are checked again inside the catalogue commit; stale
results cannot be published. Mock is explicitly opt-in and visibly labeled.
See [IDOL-DEV2.md](IDOL-DEV2.md) for limits, retention, timeout and deployment
constraints. Keep the worker token private, and use validated HTTPS outside
an isolated development network.
