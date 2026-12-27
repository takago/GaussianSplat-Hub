# v0.3.0-preview1 release checklist

Source-only pre-release. Keep the published tags and stable v0.1.0 intact. Review the entire source diff, no secrets, generated assets, build output or data. Stop the old server and back up `.env`, database, signing key and full asset directory together before upgrading a real catalogue. Do not downgrade edited records or text jobs without restoring the pre-upgrade backup.

## Local preparation

Use the tested dev4-fix1 checkout with the preview changes committed. Activate the same Python venv, install requirements-dev.txt, and have Node.js/npm available. `bash publish.sh prepare` runs the exact locked npm install, JavaScript tests, Viewer build, source allowlist, pinned encoder check and complete Python regression suite. If the official encoder is not installed, `bash publish.sh prepare --allow-missing-spz` permits only the four previously known encoder-dependent skips. No other failure/skip is permitted. Prepare does not push. Review test-logs and the tested HEAD. Do not change source after preparing.

## Native acceptance

Use a disposable catalogue. Verify authenticated registration, list/download/delete, Web Viewer SPZ/GLB and animation, Scene/Object movement, duplicate rejection, thumbnail revision and signing. Check GaussianArt v0.1.0 connection, text job completion, registered output and playback. Check legacy mock generation where available. Record what was actually tested; do not infer static SPZ or GPU generation from an animated GLB result. Docker recipes, actual Idol/UniSHARP inference, remote TLS, Quest compatibility and complete performance checks remain deferred if untested. Do not claim those results.

## Publish

Run `bash publish.sh --check-origin`, then `bash publish.sh publish --linux-verified --gpu-unverified --docker-unverified` only after native checks. Publisher validates origin, old baseline and remote ancestry; pushes main and a new annotated tag atomically, without force, and creates a GitHub pre-release. It does not overwrite an existing tag/release. If a push or release creation fails, inspect remote state before retrying. Keep the logs local. Flags acknowledge remaining GPU/Docker limitations.
