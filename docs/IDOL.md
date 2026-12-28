# Idol — standalone generation and implementation notes

For the independent API server and Docker deployment, see [GENERATORS.md](GENERATORS.md). Managed Docker generation was reported working in dev6; the standalone recipe and numerical parity remain to be validated.

## Native GPU environment (recommended first)

Run from repository root. Use a separate environment from the CPU server. Install a CUDA-enabled PyTorch build appropriate for the actual GPU/driver/architecture. Example for a compatible x86-64 CUDA 12.8 system (not a universal ARM64/DGX Spark command):

```sh
sudo apt install python3-venv git build-essential cmake zlib1g-dev libzstd-dev libzstd1
python3 -m venv .idol-venv
source .idol-venv/bin/activate
python -m pip install --upgrade pip
python -m pip install torch==2.10.0 --index-url https://download.pytorch.org/whl/cu128
python -m pip install -r generators/idol/requirements.txt -r requirements-convert.txt pytest
python -m pip check
python -c 'import torch,diffusers; print(torch.__version__,torch.version.cuda,diffusers.__version__); assert torch.cuda.is_available() and torch.cuda.is_bf16_supported(); print(torch.cuda.get_device_name())'
make idol-test PYTHON=python
```

Diffusers is fixed at 0.43.0, newer than the upstream recipe's documented 0.42.1. Compatibility is an actual GPU acceptance gate, not a verified claim. If using an existing suitable GPU venv, inspect its versions before installing; do not change the CPU server venv or replace working CUDA packages unnecessarily. `pip freeze` after successful tests records the effective dependency set. CPU-only tests do not need torch/diffusers/rembg; use the existing server venv with `requirements-dev.txt` for them. The pinned official `spz` is required for the parity test (otherwise skipped). Generation also checks installed SPZ VCS provenance, so install it from `requirements-convert.txt`, not a generic PyPI wheel.

### Download once, review before execution

```sh
python -m generators.idol.worker download --accept-model-licenses
```

This fetches fixed snapshots, not `main`, to `GS_IDOL_CACHE` (default `~/.cache/gaussiansplat-idol`). It prints snapshot locations. Review upstream source and license files before executing. No upstream source or weights are bundled in this repository. `trust_remote_code=True` executes the downloaded Python code; this is an administrator-only local CLI, not an arbitrary-repository API. Only the two fixed repositories are used. The five component paths are overridden to the fixed local weights snapshot, rather than allowing unpinned implicit downloads. HF offline mode is enabled for generation. `rembg` may still download its separate ONNX model on first use; its default cache is `~/.u2net` (override `U2NET_HOME`). It uses CPUExecutionProvider. No HF credentials are required if repositories are public; do not pass the server admin key to a generator.

- Blocks: https://huggingface.co/OzzyGT/idol_custom_blocks/tree/9bf98bdee814787ad25b805fdfdfc9e145d95e1b
- Weights: https://huggingface.co/OzzyGT/idol_diffusers/tree/356fa10b889cb238c6536c6f0fc92548c3171081 (upstream repository ~4.48 GB; allow additional cache/install space)
- SPZ: https://github.com/nianticlabs/spz/tree/467602e5fb483717f1b83a7cc3b63a11d1f1b6ab
- Reference recipe: https://github.com/asomoza/diffusers-recipes/tree/main/models/idol
- Modular API: https://huggingface.co/docs/diffusers/v0.43.0/api/modular_diffusers/pipeline

### Generate, compare and display

```sh
python -m generators.idol.worker generate \
  --input "$HOME/Downloads/first.png" \
  --output-dir "$HOME/Downloads/idol-dev1-32k" \
  --gaussians 32768 --compare-ply
```

For a transparent PNG the default `--background auto` preserves its existing alpha. For opaque images it runs u2net; `--bg-model isnet-general-use` is an alternative; `--background keep` skips removal but still crops/resizes and composites on black. `--background remove` forces removal. Input is single PNG/JPEG/WebP with file/pixel bounds, EXIF orientation applied; empty masks rejected. Default margin 0.10 each side, size 1024, seed 42, 50 inference steps. Valid Gaussian counts are 32768–1048576 in multiples of 32; default 262144. No camera export or Scene generation. Input thumbnail is not a rendered model preview.

Results: `model.spz` (extension-free v4 SH0), `prepared.png`, `thumbnail.png`, `report.json`; `--compare-ply` additionally emits `reference.ply` and `reference.spz` using the existing server converter. Output directory must not exist; staging prevents publishing partial normal-failure results. Process termination may leave a hidden staging directory. No changes to server storage are made. Use the existing web import page to register the generated SPZ as an Object, optionally supplying `thumbnail.png`. Server applies its existing validation and ES256 signature; use Viewer v0.2.1 to acquire and display it. Compare the same PLY/reference SPZ/direct SPZ, with the same display budget/orientation. Keep private inputs in local storage.

```sh
python -m generators.idol.worker generate \
  --input "$HOME/Downloads/first.png" \
  --output-dir "$HOME/Downloads/idol-dev1-262k" \
  --gaussians 262144 --repeat 2
```

Two sequential runs reuse one loaded pipeline (same seed), output `run-001/model.spz` and `run-002/model.spz`. Single-run output is directly under the destination. A cold start loads only when generation is requested; close removes the pipeline reference, runs GC and empties CUDA allocator cache. Process exit releases the CUDA context. This describes the standalone CLI; the independent API has a 300-second default idle policy. No model is loaded by the CPU server. Report includes actual synchronized load and inference times, CPU tensor conversion time, SPZ encode/validation time, counts and size, PyTorch CUDA allocated/reserved peaks (not total device VRAM), post-unload allocator values, package versions and upstream pins. Use `nvidia-smi` separately to inspect overall GPU memory before/after process exit.

## Numeric conversion and validation

Input tensors: batch size 1; xyz `[1,N,3]`; SH0 `features_dc` `[1,N,1,3]`; opacity `[1,N,1]`; scale `[1,N,3]`; quaternion WXYZ `[1,N,4]`. Shape/count/ranges/finiteness and quaternion norm are validated. Convert positions `(x,-z,y)` and rotate the quaternion by +90 degrees around X, following the user's earlier PLY recipe; normalize, then reorder to XYZW. Use logit(alpha clipped to 1e-6..1-1e-6), log(scale floored at 1e-6), DC unchanged. The resulting numerical PLY frame is passed to official encoder as RDF, matching existing server PLY conversion; stored RUB is decoded back to RDF by Viewer. The Y-up label alone does not define a world frame. SPZ quantizes and may clamp attributes; it is not lossless. Server inspector validates the produced file, count, degree and visible opacity. Test the actual orientation in Quest. Reference comparison checks decoded positions, scales, colors, opacity and SH with 1e-5 absolute tolerance, and sign-invariant quaternion distance <= 0.005 (allows a quantization-boundary difference); this is not an original-vs-quantized quality score.

## GPU acceptance

Run 32k/262k/1M jobs with the pinned encoder, compare PLY/direct SPZ, record GPU time and memory, check unload/reuse, and display in Quest. CPU tests exercise synthetic attributes and mocked runners; they do not validate GPU inference.
