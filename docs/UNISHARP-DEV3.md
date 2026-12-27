# UniSHARP Scene generation — v0.2.0-dev3 (experimental)

> Historical development notes. dev4 replaces Pull deployment with the independent Generator API. Use [GENERATORS.md](GENERATORS.md) for current setup/commands; numeric, dependency and license notes below remain relevant.

## Scope and provenance

Development baseline is the supplied v0.2.0-dev2 patch (CPU job queue, Idol, mock Object). This change adds optional UniSHARP Scene jobs and a separate `mock-scene` worker. No schema migration is required: the existing generator column determines the collection. Existing Scene/Object catalogue records, immutable signatures, UUIDs, admin/worker credentials, API v1 and Viewer compatibility are preserved. The CPU service still does not import torch or require a GPU.

Upstream source: https://github.com/Insta360-Research-Team/UniSHARP/tree/5263322553d3e6eff405976dc900bc5de36b7ba8

- Code revision `5263322553d3e6eff405976dc900bc5de36b7ba8` and official model https://huggingface.co/Insta360-Research/Unisharp/blob/main/pretained_model.pt (4.73 GB).
- Expected checkpoint SHA-256 `1ccc570f51f9025431f4a5d672ab1e6f90a70d4b9383ada1d9a9b7a6755dd4f7` (Hugging Face file pointer).
- UniK3D source revision `29f7862f3c3ee79c53ef0153dfc901ce511df575`; compatibility with this specific revision is not yet tested. UniSHARP's adapter can fall back to a Hugging Face UniK3D pretrained loader when the local hubconf API differs; this is an upstream dependency path, not yet a fully pinned offline model bundle. Review and verify the downloaded dependency checkpoints during GPU testing before production use.
- Code and primary checkpoint are CC BY-NC 4.0: https://huggingface.co/Insta360-Research/Unisharp/blob/main/LICENSE . UniK3D also uses a non-commercial license. Attribution: Insta360 Research Team, UniSHARP: Universal Sharp Monocular View Synthesis (https://arxiv.org/abs/2606.07514). No upstream code or model weights copied into this repository. Do not use the optional worker commercially without appropriate permission. Review the complete license and dependencies. Do not distribute a built worker image or checkpoint under the server's own license.
- The upstream checkpoint loader uses `torch.load(..., weights_only=False)`; only install the reviewed source and checksum-verified checkpoint, as an unprivileged, separate worker. A Git/hash check is not a sandbox. Native deployment must isolate the worker from other users' sensitive files. Do not use untrusted checkpoint paths. The worker token is not intentionally passed to the inference subprocess. Dependency code can still access its worker environment/filesystem. Never mount the catalogue, signing key or admin secrets into the worker container.

## GPU-free test (recommended now)

Keep production service/data intact. Apply the dev3 patch on dev2. Use the existing CPU environment and existing `.env` / `.env.worker` from dev2. Stop any earlier test server on port 8001 first.

```bash
source .venv/bin/activate
make test PYTHON=python
set -a; source .env; source .env.worker; set +a
GS_ENABLE_MOCK=1 GS_DATA_DIR="$PWD/data-dev3" \
  python -m uvicorn server.main:create_app --factory --host 127.0.0.1 --port 8001 --workers 1
```

In a second terminal at the repo root:

```bash
source .venv/bin/activate
set -a; source .env.worker; set +a
unset GS_API_KEY
python -m generators.idol.worker serve --generator mock-scene \
  --server http://127.0.0.1:8001 --fixture "$HOME/Downloads/train.spz"
```

In http://127.0.0.1:8001/ enter the admin API key, Generate, choose **Mock Scene (TEST ONLY)**, select **normal photograph** for an arbitrary opaque RGB image, or choose **360° ERP** and an opaque 2:1 panorama, enter a name, submit. Jobs should finish, and Scenes (not Objects) should contain `[MOCK] <name>`. This is an existing SPZ fixture, not reconstructed from the input. The input is stored until the job is deleted. To test cancellation, add `--mock-delay 15` to the worker. For Quest tests configure a test LAN connection only with trusted TLS or development public-read and separate key trust; the loopback-only example is not reachable by Quest.

The existing `--generator mock` Object workflow is unchanged. `GS_ENABLE_MOCK` must never be enabled on a production catalogue. `GS_ENABLE_UNISHARP=1` is separate and defaults off. No GPU is required to exercise scene registration, signature, camera hash and downloads via the mock or tests. A mock Scene does not invent a camera for an arbitrary fixture.

## Real worker (once a GPU is available; installation candidate, untested)

UniSHARP uses an independent Python 3.12 environment, not the Idol Diffusers environment. Its official README reports PyTorch 2.8 / torchvision 0.23. Use a compatible CUDA toolkit/compiler for gsplat; the following is an initial Linux x86-64 CUDA 12.8 recipe, not a validated installation for DGX Spark/ARM64. Do not enable fisheye/3DGEER in this phase. UniK3D may download its own dependencies/weights on the first job; review them in a controlled environment and keep the cache. No HF token is passed to the inference subprocess. The exact dependency wheels, UniK3D loader compatibility and CUDA JIT are release gates.

After reviewing and accepting the non-commercial license, create an independent checkout OUTSIDE the server repo and download the official checkpoint. The code validates both Git revisions and the primary checkpoint hash before claiming any jobs.

```bash
UPSTREAM="$HOME/UniSHARP"
git clone https://github.com/Insta360-Research-Team/UniSHARP.git "$UPSTREAM"
git -C "$UPSTREAM" checkout --detach 5263322553d3e6eff405976dc900bc5de36b7ba8
git clone https://github.com/lpiccinelli-eth/UniK3D.git "$UPSTREAM/UniK3D"
git -C "$UPSTREAM/UniK3D" checkout --detach 29f7862f3c3ee79c53ef0153dfc901ce511df575
# from the server repository root; install system build tools, CUDA 12.8 and Python 3.12 first
python3.12 -m venv .unisharp-venv
source .unisharp-venv/bin/activate
python -m pip install torch==2.8.0 torchvision==0.23.0 torchaudio==2.8.0 xformers==0.0.32.post2 --index-url https://download.pytorch.org/whl/cu128
python -m pip install -c generators/unisharp/constraints.txt \
  -r "$UPSTREAM/requirements.txt" -r "$UPSTREAM/UniK3D/requirements.txt" \
  -r requirements-convert.txt httpx==0.28.1
python -m pip check
mkdir -p "$HOME/unisharp-weights"
hf download Insta360-Research/Unisharp pretained_model.pt --local-dir "$HOME/unisharp-weights"
sha256sum "$HOME/unisharp-weights/pretained_model.pt"
```

Start the CPU server with its own venv and `GS_ENABLE_UNISHARP=1` plus `.env.worker`. In the UniSHARP venv at the server repository root:

```bash
set -a; source .env.worker; set +a
unset GS_API_KEY
python -m generators.idol.worker serve --generator unisharp \
  --server http://127.0.0.1:8001 \
  --unisharp-root "$HOME/UniSHARP" \
  --checkpoint "$HOME/unisharp-weights/pretained_model.pt" \
  --accept-unisharp-noncommercial
```

Separate `Idol` and `UniSHARP` workers can run on different GPU hosts; do NOT run both simultaneously on a single undersized GPU. There is no cross-generator VRAM scheduler. GPU selection can be constrained using CUDA_VISIBLE_DEVICES. UniSHARP uses a fresh child process per job and releases that process on completion/cancel/timeout; unlike Idol, it does not keep a warm GPU model. This is deliberate for the first integration because the official script handles loading and rendering. The official CLI also renders preview GIFs; bypassing these and direct tensor-to-SPZ are later performance opportunities, not part of dev3. The worker phase 'generating' encompasses upstream load/inference/rendering; no fabricated step progress is displayed.

### Docker (untested)

A separate local-build overlay is provided. Use a readable absolute path to the checksum-verified checkpoint. Make sure the server sees the worker token; set environment in the shell or Compose env files. Do not mount its data volume into the GPU worker. Use a private Compose network; plaintext worker credentials must never traverse an untrusted network.

```bash
set -a; source .env; source .env.worker; set +a
export GS_ENABLE_UNISHARP=1 ACCEPT_UNISHARP_NC=1
export GS_UNISHARP_CHECKPOINT="$HOME/unisharp-weights/pretained_model.pt"
docker compose -f compose.yaml -f compose.unisharp.yaml --profile unisharp up -d --build
```

This recipe targets CUDA 12.8/x86-64 and requires NVIDIA Container Toolkit. It has not been built or run here. Do not distribute the built non-commercial image. Use the same Compose project and data volume if upgrading, back it up first. Never use `down -v` for normal shutdown.

## Input and export design

- `projection=perspective` or `panorama`. ERP must be exact 2:1 after EXIF orientation, not an arbitrary wide image. No subject cropping, no background removal, no panorama splitting. Worker requires opaque images. Resize without stretching to a long edge of 768 (perspective) or 1280 (ERP). With two Gaussians per pixel, a 1280x640 image implies 1,638,400 records; actual count comes from the export. The 1536x768 upstream maximum would imply 2,359,296 and can exceed the existing 2,097,152 cap. Never silently downsample generated records; reject over-limit results and use smaller input. Keep Scene dimensions, origin and coordinates; do not apply Idol Object normalization.
- Official `infer_unisharp.py --save-ply` writes a PLY with vertices plus extrinsic/intrinsic/image_size/frame/disparity/color_space/version elements. Its `src_w2c` is identity, ERP and pinhole rays use OpenCV RDF, sRGB SH0, log scale, logit opacity and WXYZ quaternions. The adapter checks the known binary layout, identity extrinsics, sRGB/version marker, byte length, finite geometry, rotation norms, coordinate bounds and count, strips supplemental elements into standard vertex-only PLY, clamps opacity logits (including valid ±infinity endpoints), and calls the existing official SPZ v4 converter. No general-purpose PLY parser or relaxation of public import validation is introduced.
- Source origin is preserved (RDF). An optional signed `model.cameras.json` contains a virtual perspective reference at the source origin with identity rotation, 512x512 and 90-degree FoV; it is not the actual calibrated input camera or a panorama camera. The Viewer already supports INRIA perspective reference poses; its actual placement and orientation need device verification. No floor-height/scale estimation or extra generated camera trajectories are asserted. Novel-view results are inferred from one image and are not guaranteed correct outside captured/nearby views.
- SPZ uses the existing format and verification, no Viewer update required at API level. Generated model and virtual camera/thumbnail are SHA-256 hashed and signed by the CPU server, not the GPU worker. A scene thumbnail is the source image, not a 3D render. The primary and dependency license terms need to be considered before distributing generated content.
- This is experimental: no GPU inference, real UniSHARP PLY export, real SPZ conversion, Docker build, physical Quest scene playback, browser visual regression or VRAM measurement verified by the authoring environment. See tests for synthetic PLY and live CPU mock Scene. Real execution/quality, source-centered camera placement, sky/floor visibility, panorama seams, near-view translation, GPU cancellation/unload and old Object workflow on Quest are release gates. No GaussianArt, multi-view or training in dev3.

CPU validation at development time (Python 3.13): 83 passed, 4 skipped because the pinned SPZ encoder is unavailable. Includes all 65 dev2 tests, 18 new passing tests (strict synthetic PLY, ERP resize, camera validation, scene API/lease/commit, real HTTP mock Scene, child process cleanup, a stub upstream command exercising the adapter contract); one additional real-encoder test skipped. Python compilation, JavaScript syntax and Compose YAML parsing passed. The stub does not execute the official model. These tests are not claims of GPU inference or Docker compatibility.
