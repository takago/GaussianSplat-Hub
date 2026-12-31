# TLS and optional content signing / TLS・コンテンツ署名

The Hub does not issue, renew, or install certificates. Use the host/organization's existing PKI. TLS and ES256 content signatures are independent. TLS protects the live connection and API keys; an independently trusted signature can also authenticate content offline. SHA-256 alone authenticates neither the server nor the manifest.

## Signing / 署名

| `GS_SIGNING` | Behaviour |
| --- | --- |
| `auto` (default for new installations) | Unsigned on an empty/keyless catalogue; preserve signing when a legacy signing key or signed record exists. A missing key for signed records is an error. |
| `0` | New content unsigned; do not generate a key. Retain existing key and signed records; their public key remains available for verification. Signed record edits still require signing to be enabled. |
| `1` | Enable ES256 using the existing `/data/signing-key.pem`, creating a separate P-256 key only when enabled and there are no old signed records. |

`GET /v1/info.signing` indicates whether new content is signed. `kid` is nullable and may remain present for historical signed records when signing is off. `/v1/signing-key` returns 404 only when no public key is available. Unsigned envelopes contain `signature: null`. No change to the REST paths, asset hashes, size/format checks or access key. Signing failures are errors; never publish an unsigned substitute. Keep the old signing key and backup; do not reuse the TLS key or delete old signed records to switch modes.

既存の `.env` の `GS_SIGNING=1` は維持されます．新規環境では `auto` が既定で，署名鍵なしに起動できます．明示的な `0` は今後の登録・生成のみ未署名にします．過去の署名を削除しません．過去の署名付き作品を編集する際は署名を有効にしてください．既存の署名鍵を削除しないでください．

## 1. External TLS termination (Caddy recommended) / TLS終端

The Hub always serves HTTP. Caddy or an existing Nginx owns the server certificate and private key; neither file is mounted into the Hub. Caddy is a host-level service, not a required Hub dependency. An isolated proxy network is also possible; the following example assumes Caddy runs directly on the same host.

First complete the image update with the current settings (see migration below). Finish jobs and pause client writes. If the Hub is already managed, restrict the existing HTTP port to loopback using the existing manager:

```sh
bash manage.sh bind server --bind 127.0.0.1 --ack-stop
bash manage.sh status
```

For a new installation the default bind is already loopback. Do not expose the HTTP backend externally. Configure a host firewall to allow the HTTPS port only from authorized LAN/VPN networks. The following site block is also available as [Caddyfile.example](Caddyfile.example). Replace the example hostname, ports and certificate paths; do not overwrite other sites in the host Caddyfile. The existing certificate must include the hostname (or IP SAN if using an IP). The certificate file starts with the leaf and includes required intermediates.

```caddyfile
https://michael.example.edu:27751 {
    tls /etc/ssl/certs/michael-fullchain.pem /etc/ssl/private/michael.key

    reverse_proxy 127.0.0.1:27750
}
```

Caddy must be able to read the certificate and key using a narrowly scoped ACL/group policy; never make the private key world-readable. Use your host's package/service management and validate as the service user (example for the usual systemd package):

```sh
sudo -u caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo systemctl reload caddy
curl --fail --show-error https://michael.example.edu:27751/health
```

On certificate renewal, reload Caddy through the host service procedure (force reload if unchanged config is skipped), not the Hub. Check the actual served certificate and that the clients trust the laboratory CA. See [Caddy TLS](https://caddyserver.com/docs/caddyfile/directives/tls), [reverse_proxy](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy), and [running Caddy](https://caddyserver.com/docs/running). The example assumes the HTTPS port is free and Caddy is already running; for a new host use the normal installation/start procedure. Caddy may also set up HTTP redirects; use the host's existing global HTTP policy and never send bearer keys to a plaintext URL.

Keep the upstream Host header unchanged and do not enable proxy-header trust in the Hub. Do not cache private responses, strip authentication, or alter the body or signature. Check authenticated `/v1/info`, `/viewer/`, OpenAPI, large uploads and downloads and camera capture. For embedded MCP, enable it explicitly and configure the exact external Host with `bash manage.sh config-mcp server --mcp-mode read --mcp-hosts michael.example.edu:27751 --ack-stop` (use generate only if intended). Keep the actual Host unchanged; the Hub guard and SDK validate it, reject all Origin headers, and require the shared Hub bearer key (`GS_API_KEY`). The holder can also call administrative REST endpoints. Do not expose the backend over external plaintext HTTP. Localhost/SSH tunnels remain supported. Remove an old proxy `/mcp` block only after the new Hub is configured.

Existing Nginx users may instead use a server block with `listen 27751 ssl;`, the same server certificate/key and `proxy_pass http://127.0.0.1:27750;`; preserve the original Host including any port (e.g. `proxy_set_header Host $http_host;`), configure body/timeout limits for uploads, disable inappropriate caching/buffering, validate and reload with the normal procedure. No Hub changes are needed for either proxy.

各ホストでCaddy等にTLS終端を集約し，Hubは従来のHTTPのままとします．既存CA・ホスト証明書を用い，HubにTLS秘密鍵を渡しません．27750番はループバック限定，27751番はHTTPSの例です．ポートと証明書SANに合うホスト名は環境に合わせてください．既存HTTPクライアントのURLはHTTPSへ変更が必要です．MCPも正規Hostの許可設定により同じHTTPS経由で利用できます．

## 2. Outbound TLS trust (independent of inbound TLS)

The Hub's Generator API and external LLM/image HTTP clients use the system OpenSSL CA store. Container trust is separate from host trust. On Debian/Ubuntu/Mint, install the laboratory root CA into the host's trust store using the administrator's existing procedure and regenerate the **combined** CA bundle (public roots plus lab CA). Mount that bundle with the optional `compose.ca.yaml` overlay:

```dotenv
GS_HOST_CA_FILE=/etc/ssl/certs/ca-certificates.crt
```

```sh
install -m 600 compose.ca.yaml .hub/ca-server.yaml
bash manage.sh restart server --ack-stop
```

`SSL_CERT_FILE` inside the container points to the mounted read-only bundle. On native installations the OS defaults are used, or set `SSL_CERT_FILE` explicitly to a combined trust bundle. An unreadable/invalid explicit bundle fails closed; redirects and environment proxy routing remain disabled. Never mount a TLS private key as a CA bundle. Other independent generator containers (including GaussianArt) keep their existing trust configuration; managed Art already has its own CA mount (`GS_ART_HOST_CA_FILE`).

External AI and Generator registration/discovery now support `verify_tls` (default `true`); for Generator edits, omission preserves the current value. Disabling it requires an explicit per-service choice, and an existing Generator edit from true to false requires re-entering its key. No global opt-out or retry with disabled TLS. Connection policy changes invalidate the model snapshot. HTTP opt-in is independent. The UI shows disabled verification. Use an administrator-controlled isolated development network only; certificate checks also protect API keys.

## 3. Existing deployment migration (v0.7.2 → v0.7.3)

1. Review/verify backup and current Compose environment. Keep the old `.env`, API keys, catalogue volume and signing key. Ensure the old effective setting is explicitly preserved as `GS_SIGNING=1` if a legacy Compose installation omitted it (old Compose default was `1`); preserve explicit `0` as well. Do not install the optional CA overlay or change the backend bind yet.
2. Switch the management checkout to the reviewed v0.7.3 tag. Use `bash manage.sh update server --target v0.7.3` to review and `bash manage.sh update server --target v0.7.3 --apply --ack-stop` to update after acceptance. The new manager knows the additive Generator TLS column. The effective Compose configuration must match the running container; do not bypass hash or volume checks. If drift is reported, reconcile the original configuration before updating.
3. Confirm existing signed model delivery, key fingerprint, generation services and unchanged other container IDs. Configure outbound CA and Caddy/Nginx afterwards as a separate operator-reviewed topology change. Recreate only as needed with the manager, test HTTPS with the system trust store (no `curl -k`), and confirm the backend is unreachable from another host. The CA overlay and .env paths are in private config backups; externally managed TLS/CA files and proxy configuration are NOT copied by the Hub. Back them up using your existing PKI process.
4. To reverse a CA overlay change, pause clients/jobs, remove only `.hub/ca-server.yaml` (keep CA files), recreate the same image and verify outbound connections. Proxy and bind changes are separate from image rollback; keep the backend private (use SSH tunnelling if necessary). Remove/reconcile new settings before a reviewed rollback. Do not delete the data volume.

## 4. Clients / クライアント

- Default TLS verification ON; use a trusted CA and certificate hostname (IP only when the certificate has the matching IP SAN).
- GS-DotNet v0.2.6 core/StereoKit supports `Optional`, `Required`, `Disabled`. Optional accepts truly unsigned manifests but rejects any present invalid/untrusted signature. Keep the independently trusted public key when historical signed content exists. Verify actual Quest/Android trust-store behaviour on-device; installation of a user CA does not universally establish app trust.
- GS-DotNet v0.2.6 Unity requires `Required` plus a pinned public key and rejects unsigned display. Keep `GS_SIGNING=1` for that client until a compatible Unity release removes those hard requirements. A Hub-only upgrade with existing signing enabled does not require a DotNet upgrade. A future Unity client must preserve all identity, signature (when applicable), length, SHA-256 and SPZ/GLB structure checks; never reinterpret a bad signature as absent.
- When TLS verification and signature verification are both disabled (or no signature exists), no sender authentication is established. A SHA-256 match alone is insufficient. On remote HTTP browser origins Web Crypto may be unavailable; use trusted HTTPS or forwarded localhost for verified viewing and camera capture. The raw download endpoint is not a client-side verification tool; use a verifier for saved bytes.
- Existing signed content can be replayed; signatures do not establish freshness. Offline verification: `tools/verify-download.py ... --allow-unsigned` explicitly accepts only absent signatures. A present signature still needs a trusted public key.

## Checks

`python -m pytest -q tests/test_transport.py` covers test-generated CA, external HTTPS proxy topology using a test proxy (not Caddy), rejected unknown CA and hostname mismatch, isolated TLS opt-out, unsigned content and legacy signed catalogue. Test keys exist only in disposable test directories. Run the full release checks and actual Docker/client acceptance before publication.
