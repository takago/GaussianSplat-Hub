# Web Viewer v0.3.0-dev1 — isolated Three.js experiment

## Scope / evidence

Base: GaussianSplat-Server `v0.2.0-preview1` (GitHub tag target reported as
`77f0d57f7a2aea11fbaebc56297a4e4f2ec40540`), compatibility fixtures from
GaussianSplat-DotNet `v0.2.2`. All changes are additive. Existing FastAPI,
CSP, catalogue, database, API keys, signature, generators and Docker recipes
are untouched. No push, release or database migration.

This is a **candidate**, not a GPU-tested release. The development environment
could inspect the exact tag files and both magic-circle GLB headers through
GitHub, but could not clone Git repositories or fetch npm packages from its
container. The patch was prepared against an empty staging tree using only
new paths checked against the tag tree; actual `git am` against the tag and
upstream CPU/Mock tests must be performed locally. Do not promote it to a
release before browser and regression tests. Three.js is a first experiment;
PlayCanvas comparison and final selection remain open.

## Start (Linux)

From a clean checkout of the Server tag with this patch applied:

```sh
cd web-viewer
# Node 22+ recommended; network needed only here. Exact direct dependency.
npm install --ignore-scripts --no-audit --no-fund
# npm generates package-lock.json; review and retain it in the next revision.
npm test
cd ..
python3 web-viewer/build.py
python3 -m unittest discover -s web-viewer/tests -p 'test_*.py' -v
python3 web-viewer/serve.py
```

Open http://127.0.0.1:8765/ in a local browser. Load a trusted local `.glb` or
`.spz` using the file picker. No upload; no catalogue/API key required. Node
is not needed to serve the built static files. The preview binds only to IPv4
loopback; it is not a deployment endpoint. Do not proxy it onto the LAN.
The existing Server at port 8000 is independent. `--port 8766` can change
preview port if required.

## Exact test fixtures

Obtain the companion tag in a separate checkout:

```sh
cd ~/Downloads
git clone --branch v0.2.2 --depth 1 https://github.com/takago/GaussianSplat-DotNet.git GaussianSplat-DotNet-v022-webtest
DOTNET="$HOME/Downloads/GaussianSplat-DotNet-v022-webtest"
git -C "$DOTNET" describe --tags --exact-match
# Install zstd CLI if needed, e.g. sudo apt install zstd
python3 "$DOTNET/tools/spz-fixtures.py" generate /tmp/gs-web-fixtures
```

Return to the patched Server checkout. Run additional structural checks:

```sh
DOTNET_GLBS="$DOTNET/samples/GLB" node --test web-viewer/tests/formats.test.mjs
```

Select files in the UI in this order:

| Fixture | Expected source count | Animation |
|---|---:|---|
| /tmp/gs-web-fixtures/demo.spz | 2880 | static |
| torus-static.glb | 5000 | static |
| torus-animated.glb | 5000 | 4 s |
| robot-animated.glb | 6000 | 2 s |
| magic-circle.glb | 9648 | 12 s; 3 primitives, 4 nodes, 6 tracks |
| magic-circle-namuamidabutsu.glb | 16434 | 12 s; 3 primitives, 4 nodes, 6 tracks |

The GLBs are under `$DOTNET/samples/GLB`. Check the two magic circles from
front, side, back, and during rotations; check pause, seek, loop and closing.
Use WebGL2 first, then Auto/WebGPU. Compare with DotNet `./run.sh <file> --controls`
using matching views and animation times. Original art files are not redistributed
in this patch; see companion repository's sample notes and license notices.

Optional real Chromium smoke (requires Playwright, a display and actual library):

```sh
python3 -m venv /tmp/gs-web-test-venv
/tmp/gs-web-test-venv/bin/pip install playwright
# With a system browser, e.g. /usr/bin/chromium, already installed:
/tmp/gs-web-test-venv/bin/python web-viewer/tests/browser_smoke.py \
  "$DOTNET/samples/GLB" --spz /tmp/gs-web-fixtures/demo.spz \
  --backend webgl --chromium /usr/bin/chromium --output /tmp/gs-webgl-results
```

The smoke checks metadata, frame callbacks and seek UI, and saves screenshots
and JSON. It does not establish visual equivalence, GPU completion or pixel
correctness. Repeat with `--backend webgpu` if the browser/driver supports it.
Compare screenshots manually, including colored asymmetric SPZ and magic
circle text. Use the diagnostics copy button for reports. FPS is frame-loop
rate including browser overhead, not GPU timing. First-frame ms is JS render
submission time, not time to actual display. Avoid comparing different canvas
sizes, device pixel ratios or backgrounds. For performance testing, record
50k/100k/300k/1M counts, resolution, browser, device and backend; no performance
claim is made here. No external scans are bundled.

## Implementation decisions / limits

- `three@0.188.0` is the only npm dependency, loaded from locally copied ES
  modules. No CDN or build bundler. The lock file is not included because
  registry resolution could not be performed here. Build checks the package
  version and exact upstream ZSTD source before changing the wrapper to use
  atob/Uint8Array and WebAssembly.instantiate (avoids data: fetch). License and
  source notices are preserved. This local adaptation needs real decode tests.
- WebGPURenderer is used for both WebGPU and its WebGL2 backend. Switching
  backend recreates the canvas and clears current model. If Auto fails, try
  explicit WebGL2. Browser/driver support is not guaranteed.
- Use stock SPZLoader, GaussianSplat and explicitly registered GLTF extension;
  the GLB file is not modified. SPZ remains in RUB rather than DotNet's RDF;
  these are related by a 180-degree rotation about X. When sidecars are added,
  transform RDF world positions/orientations consistently; do not flip model
  twice. SPZ SH bands beyond SH0 are stripped before creating the render object
  to match current DotNet rendering. Check color-space, alpha, scale, covariance
  and image parity on real browser. GLB loader quantizes RGBA to 8 bits; upstream
  handling of srgb_rec709_display requires separate evaluation.
- Stock per-primitive sorting is not global across layers. Visually check
  overlap during animations; compare PlayCanvas before committing to an engine.
  No independent dynamic selection, global sort, WebXR or multiple models.
- Both modes use orbit overview navigation in dev1, with different initial
  angles. Capture-camera navigation and proper Scene traversal are dev2 work.
  UI includes reset, rotation, zoom, pan, fullscreen, play/pause and seek.
- The preflight is deliberately narrower than a general glTF loader, rejects
  URIs anywhere in JSON and checks bounded accessors and SPZ stream tables.
  It is NOT a complete file validator (e.g. compressed content and all float
  attributes are not independently validated here). Use trusted test files
  only. Future catalogue integration must use server/formats.py verification
  and independent SHA-256/manifest trust checks. No change to existing CSP.
- Preview CSP has a hash for the inline import map, permits local JS/CSS and
  WASM compilation (`wasm-unsafe-eval`) only; no network fetch, workers, inline
  scripts or broad unsafe-eval. GLB URL modifier also refuses extra requests.
- Model resources are explicitly disposed and mixer uncached when replaced;
  actual GPU memory reclamation, context loss and repeated loading need tests.
- Generator API changes, GaussianArt Docker, catalogue UI integration and
  PlayCanvas comparison are not part of this patch.

## Regression gate

Run existing Server test commands per `docs/DEVELOPMENT.md` and Makefile
on the real checkout. Continue CPU/Mock tests; no Idol/UniSHARP GPU verification
is required for this phase. Do not run destructive data/volume operations.

Locally run in the restricted development container: 16 synthetic format
preflight tests, 4 isolated HTTP/CSP tests, syntax checks and add-only patch
apply in a synthetic clean tree. Browser execution, real Three.js build,
real tag application, existing Server tests and visual/Quest parity are pending.

## Sources

- https://github.com/takago/GaussianSplat-Server/tree/v0.2.0-preview1
- https://github.com/takago/GaussianSplat-DotNet/tree/v0.2.2
- https://github.com/mrdoob/three.js/tree/r188
- https://github.com/mrdoob/three.js/blob/r188/examples/jsm/loaders/SPZLoader.js
- https://github.com/mrdoob/three.js/blob/r188/examples/jsm/loaders/GLTFGaussianSplatLoaderExtension.js
- https://github.com/mrdoob/three.js/blob/r188/examples/jsm/objects/GaussianSplat.js
