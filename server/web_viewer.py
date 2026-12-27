"""Optional static viewer. No model access or credentials on these routes."""
import base64
import hashlib
import re
from pathlib import Path
from fastapi import HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

DIST = Path(__file__).parent / 'web' / 'viewer-dist'
CATALOG = Path(__file__).parent / 'web' / 'viewer-catalog.js'
HEADERS = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer'}

def install_web_viewer(app, dist=None):
    dist = Path(dist or DIST).resolve()
    def available():
        return (dist / 'index.html').is_file() and (dist / 'main.js').is_file() and (dist / 'vendor/three/build/three.webgpu.js').is_file()

    @app.get('/viewer/available', include_in_schema=False)
    def viewer_available():
        return JSONResponse({'available': available()}, headers=HEADERS)

    @app.get('/viewer/catalog.js', include_in_schema=False)
    def viewer_catalog():
        return FileResponse(CATALOG, media_type='text/javascript', headers=HEADERS)

    @app.get('/viewer/content-editor.js', include_in_schema=False)
    def content_editor():
        return FileResponse(CATALOG.with_name('content-editor.js'), media_type='text/javascript', headers=HEADERS)

    @app.get('/viewer/', include_in_schema=False)
    def viewer_home():
        if not available():
            raise HTTPException(503, 'Web Viewer not built')
        html = (dist / 'index.html').read_text(encoding='utf-8')
        maps = re.findall(r'<script type="importmap">(.*?)</script>', html, flags=re.S)
        if len(maps) != 1:
            raise HTTPException(503, 'Invalid Web Viewer build')
        digest = base64.b64encode(hashlib.sha256(maps[0].encode()).digest()).decode()
        csp = ("default-src 'none'; script-src 'self' 'sha256-" + digest + "' 'wasm-unsafe-eval'; "
               "style-src 'self'; connect-src 'none'; img-src 'none'; worker-src 'none'; "
               "base-uri 'none'; form-action 'none'; frame-ancestors 'self'; object-src 'none'")
        return HTMLResponse(html, headers={**HEADERS, 'Content-Security-Policy': csp})

    @app.get('/viewer/{asset:path}', include_in_schema=False)
    def viewer_asset(asset: str):
        if not available():
            raise HTTPException(404, 'Web Viewer not built')
        if '\\' in asset or any(p in ('', '.', '..') for p in asset.split('/')):
            raise HTTPException(404)
        target = (dist / asset).resolve()
        types = {'.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.wasm': 'application/wasm'}
        if not target.is_relative_to(dist) or not target.is_file() or target.suffix not in types:
            raise HTTPException(404)
        return FileResponse(target, media_type=types[target.suffix], headers=HEADERS)
