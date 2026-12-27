#!/usr/bin/env python3
"""Chromium integration smoke: real catalogue JS + HTTP routes, mock renderer only."""
import argparse
import hashlib
import json
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, Response
from playwright.sync_api import sync_playwright
import uvicorn
from server.web_viewer import install_web_viewer

ID = '12345678-1234-1234-1234-123456789abc'
KEY = 'test-only-not-real-key'
DATA = b'fixture bytes, not a real model'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--chromium', default=None)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        dist = Path(tmp)
        vendor = dist / 'vendor/three/build'
        vendor.mkdir(parents=True)
        (vendor / 'three.webgpu.js').write_text('export {};')
        (dist / 'index.html').write_text('<script type="importmap">{"imports":{}}</script><script type="module" src="./main.js"></script><p id="received"></p>')
        (dist / 'main.js').write_text("""parent.postMessage({type:'gs-viewer-ready'},location.origin);window.addEventListener('message',e=>{if(e.source===parent&&e.origin===location.origin&&e.data.type==='gs-viewer-model'){document.querySelector('#received').textContent=JSON.stringify({bytes:e.data.content.byteLength,keys:Object.keys(e.data),trust:e.data.trust});}});""")
        app = FastAPI(); install_web_viewer(app, dist)
        manifest = {'schema':'gaussiansplat.manifest.v1','id':ID,'kind':'object','name':'test','format':'glb','files':{'content':{'bytes':len(DATA),'sha256':hashlib.sha256(DATA).hexdigest()}}}
        entry = {'manifest':manifest,'signature':None}; bad = False
        @app.get('/')
        def home():
            script = f"const entry={json.dumps(entry)}; const key={json.dumps(KEY)}; document.querySelector('button').onclick=async()=>{{const v=await import('/viewer/catalog.js');await v.openCatalogViewer(entry,(p,o)=>fetch(p,{{...o,headers:{{Authorization:'Bearer '+key}},cache:'no-store',redirect:'error'}}));}};"
            return HTMLResponse('<button>閲覧</button><script>'+script+'</script>', headers={'Content-Security-Policy':"default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; frame-src 'self'; connect-src 'self'; frame-ancestors 'none'"})
        def auth(r):
            if r.headers.get('Authorization') != 'Bearer '+KEY: raise HTTPException(401)
        @app.get('/v1/objects/'+ID)
        def details(r:Request): auth(r); return entry
        @app.get('/v1/objects/'+ID+'/content')
        def content(r:Request): auth(r); return Response(b'X'+DATA[1:] if bad else DATA,media_type='application/octet-stream')
        sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.listen(32)
        server=uvicorn.Server(uvicorn.Config(app,log_level='error',access_log=False));thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True);thread.start()
        try:
            for _ in range(100):
                if server.started: break
                time.sleep(.05)
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=args.chromium,headless=True,args=['--no-sandbox'])
                page=browser.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(f'http://127.0.0.1:{port}/');page.get_by_text('閲覧').click()
                received=page.frame_locator('iframe').locator('#received');received.wait_for();page.wait_for_function('document.querySelector("iframe")?.contentDocument?.querySelector("#received")?.textContent?.length>0')
                info=json.loads(received.inner_text());assert info['bytes']==len(DATA) and 'key' not in info['keys'] and 'SHA-256検証' in info['trust'],info
                page.get_by_role('button',name='閉じる').click();assert page.locator('iframe').count()==0
                bad=True;page.get_by_text('閲覧').click();page.get_by_text('閲覧できません：SHA-256不一致').wait_for();assert page.locator('iframe').count()==0
                page.get_by_role('button',name='閉じる').click();assert not errors,errors
                browser.close();print('Chromium mock PASS: same-origin iframe, authenticated bounded transfer, SHA-256, close, tamper rejection (no GPU)')
        finally:
            server.should_exit=True;thread.join(timeout=5);sock.close()

if __name__=='__main__':main()
