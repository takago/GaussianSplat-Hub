# UniSHARP — Scene generator (experimental, non-commercial)

See [GENERATORS.md](GENERATORS.md) for independent API and Docker startup.

## Provenance and licensing

Upstream source: https://github.com/Insta360-Research-Team/UniSHARP/tree/5263322553d3e6eff405976dc900bc5de36b7ba8

- Code revision `5263322553d3e6eff405976dc900bc5de36b7ba8` and official model https://huggingface.co/Insta360-Research/Unisharp/blob/main/pretained_model.pt (4.73 GB).
- Expected checkpoint SHA-256 `1ccc570f51f9025431f4a5d672ab1e6f90a70d4b9383ada1d9a9b7a6755dd4f7` (Hugging Face file pointer).
- UniK3D source revision `29f7862f3c3ee79c53ef0153dfc901ce511df575`; compatibility with this specific revision is not yet tested. UniSHARP's adapter can fall back to a Hugging Face UniK3D pretrained loader when the local hubconf API differs; this is an upstream dependency path, not yet a fully pinned offline model bundle. Review and verify the downloaded dependency checkpoints during GPU testing before production use.
- Code and primary checkpoint are CC BY-NC 4.0: https://huggingface.co/Insta360-Research/Unisharp/blob/main/LICENSE . UniK3D also uses a non-commercial license. Attribution: Insta360 Research Team, UniSHARP: Universal Sharp Monocular View Synthesis (https://arxiv.org/abs/2606.07514). No upstream code or model weights copied into this repository. Do not use the optional worker commercially without appropriate permission. Review the complete license and dependencies. Do not distribute a built worker image or checkpoint under the server's own license.
- The upstream checkpoint loader uses `torch.load(..., weights_only=False)`; only install the reviewed source and checksum-verified checkpoint, as an unprivileged, separate worker. A Git/hash check is not a sandbox. Native deployment must isolate the worker from other users' sensitive files. Do not use untrusted checkpoint paths. The worker token is not intentionally passed to the inference subprocess. Dependency code can still access its worker environment/filesystem. Never mount the catalogue, signing key or admin secrets into the worker container.

## Native GPU setup (unverified)

Use a separate GPU environment on a compatible CUDA 12.8 x86-64 system. Install Python 3.12 and CUDA/build tools first.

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
  -r requirements-convert.txt -r requirements-generator-api.txt httpx==0.28.1
python -m pip check
mkdir -p "$HOME/unisharp-weights"
hf download Insta360-Research/Unisharp pretained_model.pt --local-dir "$HOME/unisharp-weights"
sha256sum "$HOME/unisharp-weights/pretained_model.pt"
```

Check the SHA-256 above before launch. The worker validates the checkpoint and code revisions. The official inference script generates previews as well as PLY; each job runs in a separate child process. Do not oversubscribe shared GPU memory.

## Input and export design

- `projection=perspective` or `panorama`. ERP must be exact 2:1 after EXIF orientation, not an arbitrary wide image. No subject cropping, no background removal, no panorama splitting. Worker requires opaque images. Resize without stretching to a long edge of 768 (perspective) or 1280 (ERP). With two Gaussians per pixel, a 1280x640 image implies 1,638,400 records; actual count comes from the export. The 1536x768 upstream maximum would imply 2,359,296 and can exceed the existing 2,097,152 cap. Never silently downsample generated records; reject over-limit results and use smaller input. Keep Scene dimensions, origin and coordinates; do not apply Idol Object normalization.
- Official `infer_unisharp.py --save-ply` writes a PLY with vertices plus extrinsic/intrinsic/image_size/frame/disparity/color_space/version elements. Its `src_w2c` is identity, ERP and pinhole rays use OpenCV RDF, sRGB SH0, log scale, logit opacity and WXYZ quaternions. The adapter checks the known binary layout, identity extrinsics, sRGB/version marker, byte length, finite geometry, rotation norms, coordinate bounds and count, strips supplemental elements into standard vertex-only PLY, clamps opacity logits (including valid ±infinity endpoints), and calls the existing official SPZ v4 converter. No general-purpose PLY parser or relaxation of public import validation is introduced.
- Source origin is preserved (RDF). An optional signed `model.cameras.json` contains a virtual perspective reference at the source origin with identity rotation, 512x512 and 90-degree FoV; it is not the actual calibrated input camera or a panorama camera. The Viewer already supports INRIA perspective reference poses; its actual placement and orientation need device verification. No floor-height/scale estimation or extra generated camera trajectories are asserted. Novel-view results are inferred from one image and are not guaranteed correct outside captured/nearby views.
- SPZ uses the existing format and verification, no Viewer update required at API level. Generated model and virtual camera/thumbnail are SHA-256 hashed and signed by the CPU server, not the GPU worker. A scene thumbnail is the source image, not a 3D render. The primary and dependency license terms need to be considered before distributing generated content.

## GPU acceptance

Validate real UniSHARP exports, camera placement, panorama seams, novel-view quality, GPU time/VRAM, dependency weights and cancellation. CPU synthetic PLY and mock Scene tests do not exercise upstream model inference.
