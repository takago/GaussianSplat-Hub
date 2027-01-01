# GaussianSplat-Hub v0.7.1 — Docker deployment / 導入・運用

This is a source-only distribution. Formerly GaussianSplat-Server. The GitHub rename is not performed by the installer. Generator API and model formats are unchanged. v0.7.9-dev1 removes content signatures from the REST API; client and maintenance migration must be verified before deployment. The original Compose files and native deployment remain supported. The setup/management scripts are operator helpers, not a network service; they never expose a Docker socket to Hub or a generator.

## Requirements / 前提

Local Linux Docker Engine, Compose v2.24.4 or newer (private port reset and multiple env files), Python 3.11+; git for Art, curl for automatic UniSHARP checkpoint download. GPU services require x86-64, appropriate NVIDIA driver and Container Toolkit; actual Torch GPU/BF16 allocation and arithmetic probe after build, using the selected service image with `--pull never` and `--rm`. A missing named `nvidia` runtime is a warning, not a gate; a failed actual GPU probe stops setup before Idol weight download/service startup. No separate Ubuntu/CUDA diagnostic image is pulled; normal build dependencies/images and service cache remain. No sudo, package-manager or driver changes are automatic. ARM64 GPU recipes are not covered. Docker build, actual deployment and GPU inference are not validated in the development sandbox. Use a local Docker daemon (not a remote Docker context); local paths and port checks refer to this host. Run from a dedicated trusted checkout. Do not put arbitrary secrets or data in Docker build contexts. `.hub/` is ignored by Git and Docker.

## Fresh installation / 新規導入

```sh
bash setup.sh                            # interactive service selection
bash setup.sh server                     # CPU-only, port 8000
bash setup.sh idol --accept-idol-licenses # port 8101
bash setup.sh unisharp --accept-unisharp-nc # port 8102
bash setup.sh gaussianart                 # port 8103, CPU
bash manage.sh status
```

Only install needed services. Review [Idol pins and licenses](IDOL.md), [UniSHARP/UniK3D non-commercial licenses](UNISHARP.md) and [GaussianArt](GAUSSIANART.md) before acceptance. The upstream Idol code runs locally (`trust_remote_code=True`); do not distribute non-commercial images or weights as part of Hub's MIT release. No license acceptance is inferred. Idol download is cached. UniSHARP downloads the official primary checkpoint and verifies the pinned SHA-256; `--checkpoint /absolute/pretained_model.pt` on first setup reuses a reviewed local copy (must be readable by container UID 10001); dependency models may still download during inference. The checkpoint is loaded with pickle-capable upstream code, not a sandbox. Both GPU services reserve the GPU independently; no shared VRAM scheduler. The first jobs can download additional background/dependency models. Art builds from the exact upstream v0.1.6 Git archive; `--art-root /path/to/GaussianArt` can reuse a checkout containing the verified tag. LLM settings are not inherited automatically; explicit sync-ai is available. New Art offers interactive LLM settings (offline circles by default); see the dedicated section below. Do not use `localhost` for an LLM on another host. Existing independent Art deployments are not replaced; continue using their upstream Compose and register in Hub. See [GAUSSIANART.md](GAUSSIANART.md).

New `.env`, `.env.idol`, `.env.unisharp`, `.env.gaussianart` and Art service env have separate random keys; files are private and never overwritten by ordinary setup (explicit Art configuration edits only its managed service env). Environment variables already exported as `GS_*` are deliberately ignored by the CLI so they cannot override the selected env file. Compose parses the env files; the CLI does not execute them as shell scripts. On repeated setup existing containers are started but not rebuilt/recreated. Config edits require explicit restart; a source update requires deliberate manual rebuild/release procedure. Existing keys and binds are retained. Explicit port overrides use a separate private file; see below. A failed setup leaves already-installed services, caches and partial state intact for inspection/retry; it does not delete volumes. Keep the checkout location and `.hub` state stable. Do not run two setup processes concurrently.

## GaussianArt LLM configuration

On the generator host, `bash setup.sh gaussianart --local` (or remote-host setup without `--local`) offers LLM, offline circles or keep settings after image build when run interactively. Noninteractive fresh setup remains offline unless the operator provides settings beforehand. For an existing managed deployment:

```sh
bash manage.sh config gaussianart
bash manage.sh test-llm gaussianart
```

Enter the API Base URL including `/v1`, model ID, API key (hidden; blank preserves it, `CLEAR` removes it), reasoning effort, response mode and streaming choice. HTTPS certificate and hostname verification defaults to enabled; enter 0 only for isolated development. HTTP requires explicit isolated-network consent. Container `localhost` is not the host. Other options (CA file, timeout, attempts, token limit, stream usage) remain editable in `.hub/gaussianart-service.env`; existing generator key and unrelated settings are preserved. Complex dotenv or custom service-env paths require manual editing. No Hub administrator key or LLM key is sent to a remote client. Do not run simultaneous setup/config operations.

Proposed LLM settings are tested in a disposable Art container (no published ports); the previous settings are restored if the test fails before recreation. Only after a successful test and explicit acknowledgement for existing services does config recreate the service. Recreating drops ephemeral jobs; complete them and cleanup first. A failed recreation can leave desired settings saved, and the old service may not be running; inspect and retry. Refresh model discovery with Services > Test in Hub WebUI (or `manage.sh register gaussianart` for managed local registration). Independent upstream Art deployments are not modified.

The test uses the actual pinned GaussianArt planner, configured model, credentials, streaming/response mode and TLS trust to request a small JSON completion. It checks the response, reports elapsed time or a sanitized error, and does not generate artwork. Provider charges may apply. `test-llm` checks the running container's environment (not unapplied edits); offline mode reports no test. This is an operator-host test, not a remote WebUI action. Upstream v0.1.6 has no authenticated LLM-test endpoint; Hub Services > Test only checks generator API/capabilities. Remote LLM test would require an upstream capability and safe authorization; do not expose Docker access or secrets to the Hub. The embedded MCP interface is documented in [MCP.md](MCP.md).

## Same host / 同一ホスト

```sh
bash setup.sh server gaussianart --local
# Later (review licenses first):
bash setup.sh idol --local --accept-idol-licenses
```

`--local` adds the selected services to the labelled shared Docker network `gaussiansplat-hub-local` using per-service Compose overlays under `.hub`. The private HTTP aliases are `gs-hub-idol:8101`, `gs-hub-unisharp:8102`, `gs-hub-gaussianart:8103`. New local generators publish no host ports at all. Hub retains its published port (loopback by default). Existing dev1 local generators retain their old mapping until `manage.sh hide SERVICE --ack-stop` is explicitly run. The installer registers each local generator through Hub's authenticated REST API after readiness checks, including a generator-only setup when the same checkout already manages a running local Hub. Re-running setup for an existing local generator retries registration without rebuilding/recreating it. Installing Hub later also registers already-running managed local generators in the same checkout. If Hub is not installed or is stopped, setup reports pending registration; start Hub and use `manage.sh register SERVICE`. A failed registration against a running Hub is a setup error; installed containers and data are retained for retry. `manage.sh register` refreshes an existing matching origin and never deletes/replaces existing registrations. Existing non-managed containers are not silently attached or recreated. A foreign Docker network is not adopted. Anyone with Docker access or a container attached to this network is within the trust boundary; this is not TLS, multi-tenant isolation or public deployment. Use verified HTTPS for untrusted/remote traffic.

## Distributed / 分散配置

On artemis (fresh catalogue only), `bash setup.sh server`; on darkmoon, `bash setup.sh idol --bind 0.0.0.0 --accept-idol-licenses` for an isolated development network, or specify the actual private interface. Existing GaussianArt at port 8103 needs no setup. Bind only the necessary interface, restrict Docker-published ports with appropriate firewall rules, and prefer a verified HTTPS reverse proxy. Open the Hub UI, connect with `.env`'s `GS_API_KEY`, register Idol using the reachable URL and `.env.idol`'s dedicated key; enable remote HTTP only in isolated trusted development. Repeat for other services. Container localhost is not the host. `--bind` on setup is for new env files; change existing managed published addresses with `manage.sh bind SERVICE --bind ADDRESS --ack-stop`. Do not send keys to public HTTP. Remote registration is explicit via WebUI (no SSH, remote Docker or automatic secret transfer). Hub readiness checks health, authenticated `/v1/info`, WebUI, Viewer assets, OpenAPI and MCP initialization when enabled. Generator readiness checks its authenticated model list, not actual generation.

## Host port selection / ホストポートの指定

```sh
bash setup.sh server --port 8080
bash setup.sh idol --port 8111 --bind 192.168.1.10 --accept-idol-licenses
bash setup.sh server gaussianart --local --auto-port
# Existing managed server: finish jobs and back up before recreation.
bash manage.sh port server --port 8081 --ack-stop
bash manage.sh bind server --bind 0.0.0.0 --ack-stop
# Existing dev1 local generator: stop exposing its old host port.
bash manage.sh hide idol --ack-stop
```

`--port` specifies the published host port, not the container port, and requires exactly one selected service. A new local generator has no published port, so `--port` is rejected for it. For multiple services, use separate setup commands or `--auto-port` for available alternatives. On conflict, interactive setup offers the first candidate among the next 100 ports; accept, enter a different number, or cancel. Non-interactive setup fails unless `--auto-port` was explicitly passed. A socket probe is advisory: Docker is authoritative and can still reject allocations or races. The chosen port is saved in `.hub/port-SERVICE.env` (read by Compose after the original env); original API keys, binds and settings are not modified. If an override exists, change it through the management command rather than editing the old env port. Setup displays the effective host endpoint. Existing containers are never silently recreated by setup. `manage.sh bind` uses `.hub/bind-SERVICE.env` to override only the host address; the port, original env, keys and volumes are retained. If the running container already owns the port, the new address is checked by Docker during recreation (a conflict on another interface can still stop the operation); otherwise a socket precheck is performed. A failed recreation may require changing the desired setting and retrying. `manage.sh port`, `bind` and `hide` explicitly recreate only the named container, interrupt active jobs, and preserve its volumes. On Docker failure the desired setting remains for inspection and retry; the old service is not guaranteed to be running. Use the same checkout/state and managed commands. For existing local generators the hide action requires a previously configured `--local` network; verify Hub uses the internal alias before hiding. Manual Compose commands without the managed overlays may publish the old port again.

`--local` means one Docker host, not different hosts. On separate hosts Hub still needs a private reachable route to the generator (restricted interface/firewall, VPN or verified HTTPS proxy). WebUI/XR clients only need Hub access and never the generator endpoint or its key. The local network is a trust boundary, not an air gap: generators retain outbound network access for model downloads/LLM.

## Existing data / 既存データ

Before migrating, stop submissions, finish/cancel active jobs and wait for remote cleanup. Back up the native data directory or existing volume, API key env and signing identity together. Native Server stays supported; `data/` is NOT copied into Docker and setup refuses nonempty local `data/` for new catalogues. Data in other checkouts or custom `GS_DATA_DIR` cannot be detected. Do not switch your production client to a new empty Docker catalogue unintentionally. Native-to-Docker migration and backup restoration remain manual, requiring explicit review and verification.

Fresh catalogue Compose project is `gaussiansplat-server` (old identity intentional); volume `gaussiansplat-server_gs_data`. For an existing labelled volume, inspect `docker volume ls --filter label=com.docker.compose.volume=gs_data` and use the actual old project name, with its original `.env`: `bash setup.sh server --server-project OLD_PROJECT`. The CLI records that choice in `.hub/server-project`; changing it is refused. If multiple catalogues exist, choose explicitly. This does not recreate an existing container or change the volume. For image-only upgrades of existing managed containers, see [maintenance](MAINTENANCE.md). Compose recipe changes still require manual migration. An old running service at a conflicting port is not stopped automatically. Do not rename volumes or Compose projects merely because the product brand changed. Generator projects retain existing names (`gaussiansplat-idol`, `gaussiansplat-unisharp`); Art managed here uses `gaussiansplat-gaussianart`.

## Operation / 運用

| Command | Meaning |
|---|---|
| `bash manage.sh status` | Show selected/local configured containers |
| `bash manage.sh start idol` | Start existing container, no rebuild |
| `bash manage.sh stop idol` | Stop existing container; finish jobs first |
| `bash manage.sh config gaussianart` | Interactive LLM configuration, test before applying |
| `bash manage.sh test-llm gaussianart` | Test actual running LLM settings |
| `bash manage.sh restart gaussianart --ack-stop` | Force recreate using existing image and env; lose ephemeral remote jobs |
| `bash manage.sh port server --port 8081 --ack-stop` | Change published port and recreate named container |
| `bash manage.sh bind server --bind 0.0.0.0 --ack-stop` | Change host bind address without changing the port |
| `bash manage.sh hide idol --ack-stop` | Remove published ports from existing local generator and recreate |
| `bash manage.sh logs idol` | Follow logs (Ctrl-C stops following only) |
| `bash manage.sh register gaussianart` | Register/refresh a local-network service |
| `bash manage.sh uninstall idol --dry-run` | Inspect uninstall targets (no mutation) |
| `bash manage.sh uninstall all --ack-stop` | Remove managed Docker services and images, keep data |
| `bash manage.sh version` | Show source and running image identities |
| `bash manage.sh check-update --include-preview` | Read published release information |
| `bash manage.sh update server --target TAG` | Plan a single-service image update |
| `bash manage.sh rollback server` | Plan recovery of the last managed update |
| `bash manage.sh backup server --ack-stop` | Stop catalogue, verify data/config archive, restart if previously running |
| `bash manage.sh verify-backup --backup-dir DIRECTORY` | Verify backup integrity without Docker changes |

Backups are private under `.hub/backups/` and contain secrets. See [backup and recovery](BACKUP-RESTORE.md) and [maintenance](MAINTENANCE.md) for the current backup format, scoped update and rollback. Do not overwrite production data automatically. `manage.sh restart` does not rebuild; managed image pins are respected. `--ack-stop` is an operator acknowledgement, not a forced admission barrier. Finish jobs and pause all clients before maintenance. Do not use `down -v`, global Docker prune, or delete `.hub` in normal operation. No GitHub writes are performed by deployment tools. Publication is separate (see RELEASE-CHECK.md).

## Scope / 今後の開発

Test Server Docker including persistence and restore, Idol/UniSHARP GPU inference, Art setup and same-host/remote registration on real hosts. MCP is an opt-in Hub interface; see [MCP setup](MCP.md). Keep REST language-neutral and provide examples rather than a dedicated C# SDK. Keep independent generator APIs, open formats, documented algorithms and permissive core license. See [CITATION.cff](../CITATION.cff) for research attribution; upstream licenses and citations remain separate. The dedicated content CLI was removed; the REST API and offline signature verification utility remain. No generation algorithm changes.

## Uninstall / アンインストール

Use the same checkout on the target Docker host (the saved server project name is used; if absent, only the default `gaussiansplat-server` is selected). Independent upstream deployments or manually named projects are not automatically discovered. Stop active jobs first; no job-draining is performed. Do not run setup/build or another cleanup concurrently.

```sh
bash manage.sh uninstall idol --dry-run
bash manage.sh uninstall idol --ack-stop
bash manage.sh uninstall all --dry-run
bash manage.sh uninstall all --ack-stop
```

The command uses exact Docker Compose project/service labels, not Compose interpolation, so it also works after a partial setup with a missing `.env.idol`. It removes matching containers, standard service image tags (`PROJECT-SERVICE:latest` and the pinned Art image), attributable dangling images, and unused labelled default networks. With `all`, the labelled shared local network is also eligible if empty. Custom tags, unrelated projects, shared/in-use resources, unlabeled dangling images and build cache are not forcibly removed. Docker can still refuse removal; inspect output and retry. No global prune. Existing WebUI registrations remain (offline until reinstalled or removed manually). Reinstall with `setup.sh` using the existing keys/volumes.

**Permanent deletion of Docker data/model volumes** requires both explicit `--purge-data` and confirmation (or `--ack-stop`). Review first:

```sh
bash manage.sh uninstall all --purge-data --dry-run
bash manage.sh uninstall all --purge-data --ack-stop
```

This can delete the catalogue, SQLite database, signing identity, and cached Idol/UniSHARP models. Back up first. Only known labelled volumes of the selected projects are eligible; volumes still referenced by containers are retained. Host `.env*`, `.hub` settings/backups, upstream checkout and host-mounted UniSHARP checkpoint are deliberately retained even in purge mode. This is a Docker-resource cleanup, not deletion of all files or arbitrary images on the host. If using the same project name from multiple checkouts, the command targets that shared project, not a historical checkout version.

日本語：`--dry-run` で削除対象を確認し，`--ack-stop` で停止・削除を明示します．既定では作品・署名鍵・モデルの永続ボリュームを保持します．`--purge-data` を追加した場合のみ対象の永続ボリュームも削除します．ホストの設定・バックアップ・チェックポイントは削除しません．同一プロジェクト名を共有する別ディレクトリの環境も対象となるため，実行前に一覧を確認してください．

## SPZ linker error / SPZリンクエラー

If `spz.abi3.so` fails with `R_X86_64_PC32` against `libzstd.a`, use dev6 or later. The Docker build selects the system shared zstd through `tools/cmake/zstd/zstdConfig.cmake`, keeps the pinned SPZ revision, and checks `import spz`. No host packages, additional diagnostic images or volume deletion are needed. Retry the failed setup; for an already running container, setup intentionally does not rebuild it.

`libzstd.a` の非PICリンクエラーはdev6で対処しました．失敗したセットアップを再実行してください．稼働中のコンテナはsetupで自動再作成しません．
