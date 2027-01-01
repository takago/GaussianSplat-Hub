# TLS / TLS設定

The Hub does not issue, renew, or install certificates. Use the host/organization's existing PKI. TLS authenticates the live connection; SHA-256 checks asset integrity but alone does not authenticate the sender.

## v0.7.9-dev2 migration note

Content signing is removed. Existing v0.7.8 catalogues must contain no non-null `jws` values before startup. Back up with the old manager and clear signatures explicitly under v0.7.8 before upgrading. The nullable legacy column and old backup verification remain temporarily for image rollback; no new keys are generated. `GS_SIGNING` is no longer a runtime setting. Older clients that require a signature or public key must be updated before deployment. Do not disable TLS validation as a substitute.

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

Keep the upstream Host header unchanged and do not enable proxy-header trust in the Hub. Do not cache private responses, strip authentication, or alter the body. Check authenticated `/v1/info`, `/viewer/`, OpenAPI, large uploads and downloads and camera capture. For embedded MCP, enable it explicitly and configure the exact external Host with `bash manage.sh config-mcp server --mcp-mode read --mcp-hosts michael.example.edu:27751 --ack-stop` (use generate only if intended). Keep the actual Host unchanged; the Hub guard and SDK validate it, reject all Origin headers, and require the shared Hub bearer key (`GS_API_KEY`). The holder can also call administrative REST endpoints. Do not expose the backend over external plaintext HTTP. Localhost/SSH tunnels remain supported. Remove an old proxy `/mcp` block only after the new Hub is configured.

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
- When TLS verification is disabled, no sender authentication is established. SHA-256 alone is insufficient. Use trusted HTTPS or forwarded localhost for verified viewing.

## Checks

`python -m pytest -q tests/test_transport.py` covers test-generated CA, external HTTPS proxy topology, rejected unknown CA and hostname mismatch, isolated TLS opt-out and asset integrity.
