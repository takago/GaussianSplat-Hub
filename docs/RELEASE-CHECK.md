# v0.5.1-preview1 release checklist

Source-only pre-release descended from v0.5.0-preview1 (`1b78bb0a86582ac170a1ffc5e805c55d34b7eac6`). Repository ID 1512792319. Keep the existing project/volume identities and credentials; do not rename the repository or reinstall running services.

## Prepare (separate development checkout)

Use Python 3.12/3.13 and Node.js 22+, a clean committed checkout, and the pinned dependencies. Docker runtime itself does not require host Node or a venv.

```sh
python -m pip install -r requirements-dev.txt
PYTHON=python bash publish.sh prepare --allow-missing-spz
```

Omit the flag when the pinned official SPZ encoder is installed. The preview exception permits only the four known encoder-dependent skips if the encoder is absent. Preparation checks the source inventory, version, locked npm install, JavaScript tests, Viewer build, at least 284 Python cases and exact tested HEAD. It does not write remote refs or change Docker.

## Operator acceptance and remaining gates

On 2026-12-29 the operator demonstrated backup, Hub-only update and rollback with v0.5.1-dev1 on michael (Docker 29.10.0 / Compose v5.8.0). The previous Hub image ID, port 27750, API response, and other generator image IDs and uptimes were preserved. The operator reported no apparent problems afterward. Earlier baseline smoke tests covered Idol, UniSHARP and GaussianArt generation. This is limited preview evidence, not confirmation of all acceptance gates.

- Before applying to another environment, follow [maintenance](MAINTENANCE.md#acceptance--実機合格条件) and [isolated restore](BACKUP-RESTORE.md#隔離復元試験docker-実機上で管理者が行う).
- Isolated Docker volume restoration, individual generator updates, failure/interruption recovery on Docker, post-update signature verification, and broad GPU/Quest/TLS acceptance remain outstanding. Do not present these as passed; require them before a production-ready release.
- Review source and logs; do not commit secrets, model data, private backups or generated Viewer files.

## Publish (operator action)

```sh
PYTHON=python bash publish.sh --check-origin
PYTHON=python bash publish.sh publish --maintenance-verified --accept-preview-limitations
```

The flags acknowledge the demonstrated maintenance tests and explicitly accept the remaining preview limitations. They do not assert generator update or isolated recovery success. The publisher checks repository identity, both origin URLs, ancestry, exact tested HEAD and tag/release nonexistence. It atomically fast-forwards main and publishes a new annotated tag without force, then creates a GitHub pre-release. If publication fails, inspect remote state before retrying; do not overwrite existing tags or releases. No live containers or configuration are changed by publishing.
