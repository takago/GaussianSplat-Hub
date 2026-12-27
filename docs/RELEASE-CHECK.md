# v0.2.0-preview1 release checklist

Source-only pre-release. The CPU catalogue works independently; real Idol/UniSHARP inference, Docker build/runtime and target-GPU compatibility are not release claims. Do not publish images or upstream model weights. Keep v0.1.0 available as the stable release.

## 1. Prepare and test locally

Use a clean checkout based on the published v0.1.0 history, with dev1–dev4 and preview changes committed. Review `git diff v0.1.0..HEAD` and the release notes. Back up `.env`, the entire old data directory and signing identity while the old server is stopped before upgrading any real catalogue. Never downgrade a migrated DB without restoring its backup.

```sh
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
# Recommended: install the pinned official encoder to execute all tests.
python -m pip install -r requirements-convert.txt
bash publish.sh prepare
```

If the pinned SPZ encoder cannot yet be installed, the **preview only** permits `bash publish.sh prepare --allow-missing-spz`. Exactly the four known encoder-dependent tests may be skipped when SPZ is absent; no other skips or failures are allowed. If installed, its provenance must match the pinned revision. Preparation records the tested commit, does not push, does not change the production DB, and rejects unexpected tracked files, symlinks and uncommitted changes. Review source for secrets as well; an allowlist is not a secret scanner.

## 2. Native smoke check

Start the candidate on a separate data directory/port. Confirm `/health` reports `0.2.0-preview1`. Use the browser: connect, register/search/download/delete a disposable SPZ or GLB without a generator, open Services, verify Generate is disabled without services. Follow [GENERATORS.md](GENERATORS.md) for optional mock Object and Scene registration, result download and cancellation. Check the signing key is unchanged on restart of the same test catalogue. Do not claim real generation based on mock results. Where available verify the Viewer, official PLY/SPLAT conversion and TLS separately. Record any unperformed checks. Do not deploy publicly on plaintext HTTP.

## 3. Publish

The existing `takago/GaussianSplat-Server` repository is the destination. A clean development branch is sufficient; local main need not change. `gh auth status` should identify the intended account. Check both fetch and push URL, remote refs and baseline. The script refuses divergent history, unexpected repository identity, an existing preview tag/release, or a changed HEAD after preparation. It pushes main and the new annotated tag atomically without force, then creates a GitHub **pre-release**. The old tag/release remains untouched. No automatic recovery after an uncertain push or GitHub failure; inspect remote refs and release status first.

```sh
bash publish.sh --check-origin
bash publish.sh publish --linux-verified --gpu-unverified --docker-unverified
```

The flags explicitly acknowledge native manual checks and GPU/Docker deferral. If you have not done the native checks, do not run publish. No upload of credentials, data, checkpoints, test logs, Docker images or compiled binaries. Keep the test logs locally. A GitHub release failure after a successful push can be repaired manually after inspecting the remote tag; do not delete or recreate a published tag to retry.

## 4. Gates for a later non-preview release

Real Idol and UniSHARP (including UniK3D) inference and actual official encoder tests; real PLY/SPZ parity, Gaussian counts, orientation/Scene camera reference, Quest display, GPU time/VRAM, unload and cancellation, Docker build/start/restart, and trusted remote HTTPS. Do not market the preview as validated production generation. GaussianArt and multi-view reconstruction are deferred.
