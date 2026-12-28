# v0.4.0-preview1 release checklist

Source-only pre-release from official v0.3.0-preview1 (`112064f132cc5be6d4df9cc2b9eb557425b068df`). Stable v0.1.0 and all old tags remain unchanged. Review the complete source diff; no secrets, model assets, weights, database or generated Viewer files belong in the commit. Stop the catalogue and back up `.env`, database, signing key and all asset/job directories together before upgrading a real installation. Finish/cancel jobs and allow remote cleanup before upgrading a generator. Restore the complete backup before downgrading.

## Prepare (local only)

Use a clean committed checkout descending from v0.3.0-preview1. Activate Python 3.12/3.13 venv, install `requirements-dev.txt` and have Node.js 22+/npm available. Use the same interpreter for all steps (e.g. `PYTHON=python bash publish.sh prepare`).

```sh
PYTHON=python bash publish.sh prepare --allow-missing-spz
```

Omit `--allow-missing-spz` if the pinned encoder is installed; it is required for a stable release. The explicit preview exception permits exactly the four known encoder-dependent skips if `spz` is absent. The script checks the tracked file allowlist, version consistency, locked npm install, JS tests, Viewer build, and full Python suite (at least 188 cases). Any other skip, failure, or source change stops preparation. Review `test-logs/`; successful preparation records the exact tested HEAD. No remote writes occur in this step.

## Native acceptance

Use a disposable catalogue. Confirm authenticated import, list/download and signing, metadata/thumbnail changes, existing Scene/Object behaviour, and Web Viewer controls. Register GaussianArt once, refresh advertised models, submit a supported generation and confirm job completion/registered output. Developer reported actual dev2 remote-service invocation; record additional results only when performed. Run mock image regression if possible. Do not claim static SPZ, real LLM generation, browser GPU/Quest playback, remote production TLS, or GPU inference without testing. The preview intentionally defers actual Idol and UniSHARP GPU/Docker tests and full catalogue Docker testing.

## Publish (remote write, operator action)

```sh
PYTHON=python bash publish.sh --check-origin
PYTHON=python bash publish.sh publish --linux-verified --gpu-unverified --docker-unverified
```

`--linux-verified` acknowledges the native checks; `--gpu-unverified` and `--docker-unverified` acknowledge pending GPU-generator and full catalogue Docker coverage (not a denial of GaussianArt service startup). GitHub CLI authentication and repository write access are required. The script verifies origin fetch/push identity, the official base tag, remote main ancestry, local preparation and clean HEAD. It pushes main and a new annotated tag atomically without force, then creates a GitHub **pre-release**. Existing tags/releases are never overwritten. If a push or release creation fails, inspect remote state; do not delete tags or force-push to retry. Keep logs local. No live data, existing `.env`, or running Docker services are modified by publication.
