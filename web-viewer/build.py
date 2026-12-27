#!/usr/bin/env python3
"""Prepare a local, CDN-free static preview from the exact npm package."""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PACKAGE = ROOT / 'node_modules' / 'three'
DIST = ROOT / 'dist'
TEMP = ROOT / 'dist.tmp'
VERSION = '0.188.0'
OLD = 'if (typeof fetch !== "undefined") init = fetch(`data:application/wasm;base64,${wasm}`).then((response) => response.arrayBuffer()).then((arrayBuffer) => WebAssembly.instantiate(arrayBuffer, IMPORT_OBJECT)).then(this._init);'
NEW = 'if (typeof atob === "function") init = WebAssembly.instantiate(Uint8Array.from(atob(wasm), c => c.charCodeAt(0)), IMPORT_OBJECT).then(this._init);'


def build():
    if not (PACKAGE / 'package.json').is_file():
        raise SystemExit('Run npm install --ignore-scripts --no-audit --no-fund in web-viewer first.')
    if json.loads((PACKAGE / 'package.json').read_text())['version'] != VERSION:
        raise SystemExit(f'Expected exactly three {VERSION}')
    decoder = PACKAGE / 'examples/jsm/libs/zstddec.module.js'
    source = decoder.read_text(encoding='utf-8')
    if source.count(OLD) != 1:
        raise SystemExit('ZSTD source differs from reviewed r188; refusing to patch')
    if TEMP.exists():
        shutil.rmtree(TEMP)
    try:
        shutil.copytree(ROOT / 'src', TEMP)
        vendor = TEMP / 'vendor/three'
        shutil.copytree(PACKAGE / 'build', vendor / 'build')
        shutil.copytree(PACKAGE / 'examples/jsm', vendor / 'examples/jsm')
        shutil.copy2(PACKAGE / 'LICENSE', vendor / 'LICENSE')
        (vendor / 'examples/jsm/libs/zstddec.module.js').write_text(source.replace(OLD, NEW), encoding='utf-8')
        (vendor / 'LOCAL-MODIFICATION.txt').write_text('three 0.188.0 / MIT. ZSTD wrapper: decode embedded WASM via atob instead of fetch(data:), for strict CSP. Upstream notices remain in the source.\n')
        if DIST.exists():
            shutil.rmtree(DIST)
        TEMP.rename(DIST)
    finally:
        if TEMP.exists():
            shutil.rmtree(TEMP)
    print(f'Prepared local static Viewer: {DIST}')


if __name__ == '__main__':
    build()
