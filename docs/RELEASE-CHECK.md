# v0.7.7 regular release verification

Regular release v0.7.7 based on published v0.7.6. Do not publish before preparation and acceptance. Preserve the running effective Compose configuration for image-only updates; apply the optional CA overlay and proxy topology changes only after the image update. Use a reviewed Git checkout, not the live volume, for development tests.

## Local checks (artemis or another development host)

On a new Debian/Ubuntu/Mint development host, install the system prerequisites once:

```bash
sudo apt update
sudo apt install git python3-venv python3-dev build-essential pkg-config libcurl4-openssl-dev cmake ninja-build zlib1g-dev libzstd-dev libzstd1 curl openssl
```

Install Node.js 22+, the .NET 10 SDK and GitHub CLI separately; ensure they are on PATH. Python 3.12/3.13 is recommended. Use `gh auth login` if needed before publishing.

```bash
bash publish.sh doctor     # reports missing prerequisites together; may fail before bootstrap
bash publish.sh bootstrap  # isolated .release-venv, all Python requirements including pinned SPZ
bash publish.sh prepare    # complete build and regression; never pushes
```

The release script automatically uses `.release-venv/bin/python` when present. To reuse an existing virtual environment, explicitly use `PYTHON=.mcp-venv/bin/python` for each command. Bootstrap never runs sudo or installs packages into system Python. The release environment and generated files are ignored by Git and Docker.

`prepare` checks prerequisites first and runs the C++/C# builds before the longer tests; failure names the stage and its `test-logs/release-*.log`. Fix the cause and rerun prepare. All checks still run, including the pinned SPZ encoder, official MCP SDK, Viewer and the REST examples with disposable mock services. No skipped tests are accepted. The CPU suite does not replace deployment acceptance. Review the exact commit and full regression results.

Optional browser regression (Playwright and Chromium installed separately):

```bash
python web-viewer/tests/generation_form_browser.py --chromium /usr/bin/chromium
```

The `--synthetic` option uses an offline DOM test and canvas video stream without a camera device or network; it does not establish real browser permission or origin behavior. Verify real camera permissions on deployment separately.

## Deployment acceptance (michael or isolated equivalent)

- Finish all client jobs and remote cleanup, pause writes and direct generator clients, verify backup. Confirm scope and image IDs with `manage.sh version`.
- Update the Hub only from a reviewed candidate local tag (e.g. a previously reviewed v0.7.7 test image; verify the final candidate too) if testing the new image before publication. Confirm WebUI `/`, Viewer `/viewer/`, `/openapi.json`, authenticated REST and embedded MCP (including auth denial). Recreate via managed commands and recheck WebUI; the temporary chmod must no longer be needed. Confirm generator containers, ports, volume and signing key unchanged.
- Verify existing SPZ/GLB delivery and actual browser rendering. With generation explicitly enabled, use MCP Tester to create a GaussianArt circle, LLM free art if configured, an Idol Object and a UniSHARP Scene; check job completion and catalogue results. Test read/off/generate mode and denial as appropriate. Check no old MCP container is running. Do not publish credentials.
- Test backup restore to an isolated volume and verify contents/signature. Review failure recovery on a disposable installation: a deliberately bad candidate should not commit; recovery must not overwrite production data. Generator-image updates require their own deployment-specific acceptance and are not needed just to upgrade the Hub. Record hardware/versions, results and any remaining limitations.

- Verify the separate generator and external AI pages, file/paste/camera preview and explicit image submission. Check camera on HTTPS or SSH-forwarded localhost, and file/paste on ordinary HTTP. Confirm switching pages or input mode stops the camera.
- Verify draft/saved connection tests, model-list and inference modes, effort auto omission and explicit settings, and the previous-registry migration. Verify external AI role assignment, no-key exposure, missing-service behavior, actual Text-to-Object with a permitted provider, generated input download, prompt rewriting on/off and MCP tools. Test actual ERP Text-to-Scene when a permitted provider exists; record it as unverified if absent, not as a successful test. Verify AI Test standalone outputs do not register content and a full job does. The panorama path is a framework until real provider/UniSHARP quality is verified.
- Verify managed GaussianArt image-only update, version/revision labels, unchanged other container IDs, TLS enabled/disabled sync, old-image rejection, failed-probe recovery, and signed free-art GLB generation. Verify managed GaussianArt sync and upgrade from an isolated copy of v0.7.0. Confirm no automatic rollback after new catalogue/AI data has been written. Do not treat mock generation as actual GPU/quality validation.

- Use the reviewed v0.7.2 manager source before the image-only update; the old manager cannot normalize the new registry schema. Test a copy of the v0.7.1 volume, verify the same signing fingerprint, content, credentials and history. Check persisted model choices after 60 seconds, restart, offline/online transitions, automatic discovery and job submission without manual tests, name collisions, and existing GS-DotNet v0.2.6 Unity/StereoKit/Quest clients without recompiling. Test the name timestamp checkbox in both WebUI forms.

- Test the v0.7.2 → v0.7.3 migration with signed data, explicit old signing setting and unchanged keys/IDs. Verify new unsigned catalogue with no key, old signed content and signature failures, `verify_tls` migration and service isolation, actual TLS endpoints using trusted lab CA, CA overlay plus Caddy or Nginx reverse proxy, loopback-only backend, public HTTPS with no TLS key in Hub, MCP Host/Origin/auth denial and explicit allowed Host through proxy, missing/mismatched certificate rejection, certificate renewal/reload, private key permissions and no PKI secrets in backups/source. Check existing signed Unity/StereoKit/Quest, unsigned StereoKit and explicitly record the v0.2.6 Unity unsigned limitation. See [TLS](TLS.md).

- Test v0.7.4 → v0.7.5 image-only update with legacy MCP overlay (both modes and off). Preserve exact old Compose settings during update and verify old-image recovery uses the old credential only on the old image. Immediately on the new image, test SDK initialize/list/tools via Caddy HTTPS using the system CA and existing REST `GS_API_KEY`; reject the old MCP key and invalid/missing keys on MCP, wrong Host, duplicate Host and any Origin (including empty). Keep backend unreachable over remote plaintext HTTP. Test read/generate/off, localhost access, preserved allowlist and explicit clearing. Reapply existing mode to remove the legacy credential from active overlay and running container; verify rollback of configuration on failed probe. Verify fresh enablement without key prompt and no credentials in logs. Confirm generator services, REST/WebUI, volumes and signing policy unchanged.

Do not attest acceptance until all applicable checks for the regular release have been reviewed. Preserve the established release workflow and strict dependency checks.

## Publish (only after the above checks)

```bash
bash publish.sh --check-origin
bash publish.sh publish --acceptance-verified
```

This creates an ordinary GitHub release, not a prerelease. It verifies the prepared commit, original repository identity, published baseline and fast-forward history. It never force-pushes or overwrites an existing tag/release.


## v0.7.6 Idol prompt refinement acceptance

- In a trusted test Hub, assign Hub LLM and a square image provider. With refinement enabled test chibi full body, normally proportioned seated character, bust, explicit full-body standing and realistic style, furniture and food. Inspect original/refined prompts and the actual Krea 2 input. Compare refined vs unrefined with the same Idol seed, Gaussian count, background/margin and client rendering budget; record face and silhouette quality rather than assuming improvement.
- Confirm disabled refinement passes the original text unchanged, image upload bypasses refinement, panorama prompts retain 360×180/zenith/nadir, and MCP `generate_object_from_text` with `refine_prompt=true` uses the same path. Check failures are reported without unintended retry or credential leakage.
- Update only the Hub image with the managed workflow. Retain v0.7.5 acceptance regressions, existing service assignments, Compose settings, data, API key, signing policy and MCP mode. No new schema or generator-image upgrade.

## v0.7.7 automatic refinement acceptance

- Verify omitted/true/false with and without Hub LLM for both text pipelines via REST and MCP. Confirm original/refined prompts and one LLM/image call where applicable. Test failure without silent fallback.
- Verify both WebUI forms start checked, allow explicit OFF, preserve the choice across refresh/mode switching, and never send refinement for image uploads or GaussianArt. Test old clients explicitly sending false.
- Update the Hub image only; preserve generators, data and settings. Real image and 3DGS quality require separate testing.


## v0.7.9-dev2 operational simplification

- Confirm normal startup ignores GS_ENABLE_MOCK, rejects fixture generators, and exposes only real generators to WebUI, REST and MCP. Isolated CPU tests still inject mock services directly.
- Confirm /v1/info has no signing/kid fields, envelopes contain only manifest and SHA-256 is correct, and `/v1/signing-key` is absent. Test legacy unsigned catalogue and refusal of legacy signed records. Verify that the legacy column is removed, the normalized update fingerprint stays equal, and image-only rollback across this schema change is refused. Verify isolated backup restoration and updated DotNet clients before deployment.
- Confirm trusted HTTPS, authentication, actual provider generation and client retrieval on the deployment host; CPU tests alone are not production acceptance.
