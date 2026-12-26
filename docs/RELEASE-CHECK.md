# v0.1.0 release checklist

Use the existing Linux environment and data. Stop the server and back up the entire data directory (including SQLite and signing key) plus `.env` securely before updating. Do not delete or regenerate either. No Docker is required for this release; Docker build/start/restart testing is deferred and explicitly documented.

## Native tests

```sh
source .venv/bin/activate
python -m pip install -r requirements-dev.txt -r requirements-convert.txt
bash publish.sh prepare
```

The script checks a clean Git tree, pinned official SPZ provenance and requires all pytest cases to run and pass (including PLY/SPLAT). It records HEAD only after success. It never starts a production server or changes data. Use a separate test data root or disposable records for manual tests. Confirm browser import/search/download/delete, PLY/SPLAT conversion, existing SPZ and animated GLB byte preservation, camera sidecar and thumbnail, restart with persistent signing identity, required auth and public read, and Viewer remote display. Check an invalid signature is refused using the companion `make remote-test`. Review limitations and security guidance. Record Docker as not verified; avoid internet exposure without validated HTTPS.

## Publication

Create a new empty GitHub repo `takago/GaussianSplat-Server` if it does not exist; never overwrite a preexisting repository. Initialize or use the existing local Git repo, stage **only** source/docs/scripts/config examples (not `.env`, data, credentials, venv or model files), commit and attach the correct origin. Use a clean `main` branch. `bash publish.sh --check-origin` checks identity/connectivity; `bash publish.sh publish --linux-verified --docker-unverified` publishes only after `prepare` and manual native checks. The latter explicitly acknowledges Docker deferral. Atomic push of main/tag to empty remote, then GitHub release creation; no force push. If an error occurs after push, inspect remote before retrying.
