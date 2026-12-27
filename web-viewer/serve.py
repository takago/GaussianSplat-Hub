#!/usr/bin/env python3
"""Loopback-only isolated dev1 preview; never serves catalogue or credentials."""
import argparse
import base64
import hashlib
import re
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

DIST = Path(__file__).resolve().parent / 'dist'


def make_handler(dist):
    dist = dist.resolve()
    html = (dist / 'index.html').read_text(encoding='utf-8')
    maps = re.findall(r'<script type="importmap">(.*?)</script>', html, flags=re.S)
    if len(maps) != 1:
        raise ValueError('Expected one import map')
    digest = base64.b64encode(hashlib.sha256(maps[0].encode()).digest()).decode()
    csp = ("default-src 'none'; script-src 'self' 'sha256-" + digest + "' 'wasm-unsafe-eval'; "
           "style-src 'self'; connect-src 'none'; img-src 'none'; worker-src 'none'; "
           "base-uri 'none'; form-action 'none'; frame-ancestors 'none'; object-src 'none'")

    class Handler(SimpleHTTPRequestHandler):
        extensions_map = {**SimpleHTTPRequestHandler.extensions_map, '.js': 'text/javascript', '.mjs': 'text/javascript', '.wasm': 'application/wasm'}

        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(dist), **kwargs)

        def end_headers(self):
            self.send_header('Content-Security-Policy', csp)
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Cache-Control', 'no-store')
            super().end_headers()

        def send_head(self):
            # Reject DNS rebinding and requests outside the static preview tree.
            if self.headers.get('Host') not in {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}:
                self.send_error(403, 'Loopback Host required')
                return None
            path = unquote(urlsplit(self.path).path)
            if path == '/':
                path = '/index.html'
            rel = path.lstrip('/')
            if '\\' in rel or any(p in ('', '.', '..') for p in rel.split('/')):
                self.send_error(404)
                return None
            target = (dist / rel).resolve()
            if not target.is_relative_to(dist) or not target.is_file():
                self.send_error(404)
                return None
            return super().send_head()

        def list_directory(self, path):
            self.send_error(404)
            return None

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    if not (DIST / 'index.html').is_file():
        raise SystemExit('Run python3 web-viewer/build.py first.')
    with ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(DIST)) as httpd:
        print(f'Local Web Viewer: http://127.0.0.1:{httpd.server_port}/', flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
