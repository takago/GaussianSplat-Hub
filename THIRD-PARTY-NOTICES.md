# Third-party notices

The SPLAT conversion logic adapts GaussianSplat-DotNet's `tools/spz-fixtures.py` (MIT; Copyright (c) 2026 GaussianSplat-DotNet contributors). Its MIT license is retained in LICENSE. Server license: MIT, Copyright (c) 2026 GaussianSplat-Server contributors; see LICENSE.

Dependencies (installed separately, not bundled as source or binaries): Niantic SPZ (MIT, Copyright 2024 Niantic Labs; fixed commit 467602e5fb483717f1b83a7cc3b63a11d1f1b6ab), libzstd (BSD/GPL dual licensing, use BSD option), FastAPI (MIT), Uvicorn (BSD-3-Clause), python-multipart (Apache-2.0), cryptography (Apache-2.0 or BSD), NumPy (BSD-3-Clause), Pillow (HPND), HTTPX (BSD-3-Clause). Review resolved transitive licenses and Docker base licenses before distributing images. Links: https://github.com/nianticlabs/spz , https://github.com/facebook/zstd , https://github.com/takago/GaussianSplat-DotNet . No model weights or external datasets included.

## Optional Idol generator

No model code or weights are redistributed here. Downloaded upstream code/weights remain subject to their own notices and license terms: [Idol custom blocks (Apache-2.0)](https://huggingface.co/OzzyGT/idol_custom_blocks/tree/9bf98bdee814787ad25b805fdfdfc9e145d95e1b), [Idol Diffusers weights and third-party components](https://huggingface.co/OzzyGT/idol_diffusers/tree/356fa10b889cb238c6536c6f0fc92548c3171081). The latter includes the separate DINOv3 License and Apache-2.0 FLUX.2 VAE. Review the upstream LICENSE, LICENSE_DINOv3 and NOTICE before use. Optional rembg / ONNX Runtime and downloaded segmentation weights have their own license terms; check the selected background model. See docs/IDOL.md for exact model provenance. The optional worker uses the same official MIT SPZ encoder as the CPU server.

Optional experimental UniSHARP worker: upstream source and checkpoint are CC BY-NC 4.0, Copyright (c) 2026 Insta360 Research Team; https://github.com/Insta360-Research-Team/UniSHARP and https://huggingface.co/Insta360-Research/Unisharp/blob/main/LICENSE . UniK3D source also declares CC BY-NC 4.0; https://github.com/lpiccinelli-eth/UniK3D . Neither upstream code nor weights are bundled. Review all dependency licenses. The separately built optional worker is for non-commercial use unless appropriate permission is obtained. The server's own license is unchanged.

## Browser Viewer

Three.js 0.188.0 (MIT, https://github.com/mrdoob/three.js) is installed with npm, not bundled in this source release. The local build copies the upstream LICENSE and source notices, including its Zstandard decoder; the wrapper is adapted to decode embedded WASM without a data URL fetch. Preserve these notices in binary/static distributions. GaussianArt v0.1.0 is an independent MIT project; its source, fonts and model weights are not redistributed here.

### Optional MCP adapter

MCP Python SDK (`mcp==2.4.1`, MIT, https://github.com/modelcontextprotocol/python-sdk) is installed with its dependencies from PyPI in the CPU Hub Docker image (and optional client-side stdio environment), not vendored in the source distribution or installed in GPU images. The REST C++ example links to system libcurl; other examples use standard runtime libraries. Review dependency notices for any distributed container.
