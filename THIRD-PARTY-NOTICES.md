# Third-party notices

The SPLAT conversion logic adapts GaussianSplat-DotNet's `tools/spz-fixtures.py` (MIT; Copyright (c) 2026 GaussianSplat-DotNet contributors). Its MIT license is retained in LICENSE. Proposed server license: MIT, Copyright (c) 2026 GaussianSplat-Server contributors; review before publication.

Dependencies (installed separately, not bundled as source or binaries): Niantic SPZ (MIT, Copyright 2024 Niantic Labs; fixed commit 467602e5fb483717f1b83a7cc3b63a11d1f1b6ab), libzstd (BSD/GPL dual licensing, use BSD option), FastAPI (MIT), Uvicorn (BSD-3-Clause), python-multipart (Apache-2.0), cryptography (Apache-2.0 or BSD), NumPy (BSD-3-Clause), Pillow (HPND). Review resolved transitive licenses and Docker base licenses before distributing images. Links: https://github.com/nianticlabs/spz , https://github.com/facebook/zstd , https://github.com/takago/GaussianSplat-DotNet . No model weights or external datasets included.

## Optional Idol worker (dev1)

No model code or weights are redistributed here. Downloaded upstream code/weights remain subject to their own notices and license terms: [Idol custom blocks (Apache-2.0)](https://huggingface.co/OzzyGT/idol_custom_blocks/tree/9bf98bdee814787ad25b805fdfdfc9e145d95e1b), [Idol Diffusers weights and third-party components](https://huggingface.co/OzzyGT/idol_diffusers/tree/356fa10b889cb238c6536c6f0fc92548c3171081). The latter includes the separate DINOv3 License and Apache-2.0 FLUX.2 VAE. Review the upstream LICENSE, LICENSE_DINOv3 and NOTICE before use. Optional rembg / ONNX Runtime and downloaded segmentation weights have their own license terms; check the selected background model. See docs/IDOL-DEV1.md for exact model provenance. The optional worker uses the same official MIT SPZ encoder as the CPU server.
