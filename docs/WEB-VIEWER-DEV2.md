# Web Viewer v0.3.0-dev2

Base: GaussianSplat-Server v0.2.0-preview1 (commit 77f0d57f7a2aea11fbaebc56297a4e4f2ec40540), plus the dev1 patch. Three.js 0.188.0 remains fixed. Developer reported dev1 SPZ/GLB and visual parity of magic-circle playback. dev2 integrated GPU rendering has not yet been verified.

## Build / run

From the repository root (after applying the dev2 patch over dev1):

```sh
cd web-viewer
npm install --ignore-scripts --no-audit --no-fund
npm test
cd ..
python3 web-viewer/install.py
```

The build preserves dev1 `web-viewer/dist` and installs a local static tree at `server/web/viewer-dist`. The latter is ignored by Git. The existing Dockerfile copies `server` including this tree if built beforehand. No Node or GPU is needed on the server at runtime. Build artifacts contain upstream license notices. No runtime CDN. Do not rebuild the static directory while browsers are using it; stop the server first. Node dependencies can be kept on a build host. The dependency is pinned; `npm install` generates a lockfile locally (not generated in this environment). No claim of reproducible npm tarball integrity beyond the locally generated lock. For future builds retain it and use `npm ci --ignore-scripts`.

Use your existing `.env` and data directory, or create a separate test data directory. Back up production database/assets/keys first. From the normal Python environment:

```sh
make test PYTHON=python
make run PYTHON=python
```

Go to http://127.0.0.1:8000/ and connect with the existing key. Register existing SPZ/GLB files using normal management UI, then click 閲覧. Closing the modal aborts in-flight fetches and removes the iframe, and the viewer has disposal handlers. The renderer uses WebGPU when available, WebGL2 fallback otherwise. The isolated dev1 local-file flow still runs via `python3 web-viewer/serve.py`.

## Controls

Object: orbit, pan, zoom, reset, optional auto rotation. Animated GLB: play/pause, choose clip, seek. Fullscreen and PNG download available; check screenshot is not blank on each backend. Scene: overview and look-around modes; a Scene SPZ with matching INRIA sidecar starts from first capture camera. Select another camera via dropdown. Capture camera uses RDF world to RUB conversion (x,-y,-z) for position, camera forward column +Z, up column -Y, applying the same basis to both. Vertical FOV from height/fy; viewport aspect may differ from source, so framing may differ horizontally. No world registration inference, no exact intrinsics fit, no collision/floor constraints. Scene without cameras starts in overview. Look-around uses left drag yaw/pitch, right drag local translation, wheel forward/back. No new quality reduction, global sort, or performance guarantee.

## Trust and security

- Existing catalogue API, database, asset bytes, signature schema and auth unchanged. New routes `/viewer/available`, `/viewer/catalog.js`, `/viewer/` and bounded static assets are public code only. No credentials are passed in URLs or the message payload. The existing parent `api` performs authenticated requests; the iframe contains locally installed, same-origin trusted code, not an isolation boundary against malicious code on the same origin. It receives only verified model bytes and display metadata via source/origin-checked messages. No model-triggered external network requests; iframe CSP blocks connections, and the GLB preflight and loading manager reject URI retrieval.
- In a secure context (HTTPS or localhost), the parent verifies SHA-256 and the signed payload, ES256 signature and public-key fingerprint using the current same-origin `/v1/signing-key`. A verification error rejects the content; unsigned is explicitly labelled. This is not independent trust anchoring: authenticate the endpoint / compare its key out of band. If a signed record exists but the signing-key endpoint is unavailable, it is rejected in secure contexts. On ordinary LAN HTTP, WebGL2 may still work, but cryptographic checks unavailable without Web Crypto are explicitly labelled unverified (length and JWS structure checks remain); use trusted HTTPS for real deployments. HTTP cannot protect bearer credentials.
- Root CSP adds only same-origin script and frame sources to its existing policy. Viewer CSP limits scripts to local source + exact importmap hash and wasm-unsafe-eval, with connect-src none. No broad unsafe-eval. Do not expose a writable viewer-dist directory to untrusted users.
- PNG capture downloads a local file only. Existing records are immutable; no thumbnail-update API or signature revision introduced. Registration of new content with an existing PNG remains supported; in-place thumbnail changes deferred until atomic revision semantics are designed.

## Tests

```sh
(cd web-viewer && npm test)
python -m pytest -q tests/test_web_viewer.py
python -m unittest discover -s web-viewer/tests -p 'test_serve.py'
# optional Chromium HTTP/iframe smoke, mock renderer (requires playwright):
python web-viewer/tests/catalog_browser_mock.py --chromium /usr/bin/chromium
# full actual base regression, including CPU/mock tests:
make test PYTHON=python
```

Node tests 23 pass (16 dev1 preflight, 7 new asset/signature tests), static FastAPI tests 4 pass, existing isolated HTTP tests 4 pass, syntax checks pass. Actual Chromium mock attempt blocked by environment policy (`ERR_BLOCKED_BY_ADMINISTRATOR`); not passed. Full upstream repo cannot be cloned in this container (DNS restriction); patch generated against dev1 plus verified upstream hunk context, synthetic application test only. Existing full Server CPU/mock tests, actual npm build, actual browser/GPU integrated rendering, LAN TLS, Docker, screenshot quality and large-model tests not run here.

Manual test: connect; open each GLB and SPZ; play both 12 s magic circles; open a Scene with at least two known capture cameras, switch camera, look/pan/zoom/reset; switch repeatedly between works; close during a large download; take PNG and check pixels; check browser console/CSP and diagnostic FPS; verify access with wrong key, Web Viewer missing, and anonymous public-read if enabled. Check original catalogue DL, upload, delete, generation/mock jobs still work. Test WebGL2 fallback on isolated LAN HTTP without real keys and use HTTPS for production. Browser mock test validates transfer only, not pixels or device lifetime.
