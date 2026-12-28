# v0.5.0-preview1 release checklist

Source-only pre-release from official v0.4.0-preview1 (`1bfc2b2dd8495bd60a6c429a1ee1ca920902f662`), preserving the dev6 runtime implementation. Rename the existing GitHub repository to `takago/GaussianSplat-Hub` (repository ID 1512792319), not a new repository. Historical tags and stable release remain intact. Review the source diff; no secrets, model assets, weights, database or generated Viewer files belong in the commit. Keep Docker project/volume names, `.env` and `.hub`. Back up data, keys and configuration together before deployment changes. Finish/cancel jobs and allow cleanup first.

## Prepare (local only)

Use a clean committed checkout descending from v0.4.0-preview1. A separate release-test checkout and Python 3.12/3.13 venv are recommended; install `requirements-dev.txt` and use Node.js 22+/npm. Docker deployment itself does not require a host venv or Node.

```sh
PYTHON=python bash publish.sh prepare --allow-missing-spz
```

Omit the flag if the pinned encoder is installed. The preview exception allows exactly four known encoder-dependent skips when `spz` is absent. Checks: source inventory, version, locked npm install, JavaScript, Viewer build, entire Python suite (at least 265 cases). Failures, unexpected skips or source changes stop preparation. Review `test-logs/`; successful preparation records the exact tested HEAD. No remote writes.

## Operator acceptance

The operator reported successful dev6 Docker deployment and GaussianArt, Idol and UniSHARP generation. Confirm these smoke checks apply to the source being released. No claim of broad GPU compatibility, quantitative quality, full encoder parity, production TLS, backup restore or new Quest playback is made. No runtime refactoring is included.

## Rename and publish (remote writes, operator action)

Check `gh auth status` and the repository ID first. Rename in GitHub Settings or use `gh api --method PATCH repos/takago/GaussianSplat-Server -f name=GaussianSplat-Hub`. Do not recreate the old repository name. Update origin fetch and push URLs, retaining the chosen transport. Do not change Docker project or volume names. Then:

```sh
PYTHON=python bash publish.sh --check-origin
PYTHON=python bash publish.sh publish --docker-verified --generators-verified
```

Flags acknowledge operator smoke checks, not full coverage. The publisher verifies name and numeric ID, origin identity, official base tag, remote main ancestry, preparation and clean HEAD. It pushes main and a new annotated tag atomically without force, then creates a GitHub pre-release. Existing tags/releases are never overwritten. If push or release creation fails, inspect remote state; do not delete tags or force-push to retry. No live containers, volumes or deployment configuration are modified by publication.
