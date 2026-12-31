"""Regression for archive permissions and real maintenance HTTP probes."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace
import importlib.util

import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from server.config import Config
from server.main import create_app
from tools import deploy, deploy_update


def test_archive_permissions_under_private_umask(tmp_path):
    root=tmp_path/'context';root.mkdir(mode=0o700)
    blob=io.BytesIO()
    with tarfile.open(fileobj=blob,mode='w') as t:
        m=tarfile.TarInfo('server');m.type=tarfile.DIRTYPE;m.mode=0o700;t.addfile(m)
        # No directory entries for web and nested: implicit parents matter.
        for name,mode in [('server/web/index.html',0o644),('tools/nested/run.sh',0o755)]:
            m=tarfile.TarInfo(name);m.mode=mode;m.size=1;t.addfile(m,io.BytesIO(b'x'))
    old=os.umask(0o077)
    try:deploy_update.safe_archive(blob.getvalue(),root)
    finally:os.umask(old)
    assert root.stat().st_mode&0o777==0o700
    for path in root.rglob('*'):
        assert path.stat().st_mode&0o777==(0o755 if path.is_dir() or path.suffix=='.sh' else 0o644)


@pytest.mark.parametrize('broken',[None,'/','/viewer/','/viewer/main.js','/viewer/available','/openapi.json'])
def test_probe_checks_actual_http(broken):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path==broken:
                self.send_error(500);return
            status=200;media='application/json';data={}
            if self.path=='/health':data={'status':'ok'}
            elif self.path=='/v1/info':
                assert self.headers['Authorization']=='Bearer '+'a'*64
                data={'version':'test'}
            elif self.path=='/viewer/available':data={'available':True}
            elif self.path=='/openapi.json':data={'paths':{'/v1/info':{}}}
            elif self.path.endswith('.js'):media='text/javascript';data='js'
            elif self.path.endswith('.css'):media='text/css';data='css'
            else:media='text/html';data='<html>'
            body=json.dumps(data).encode() if isinstance(data,dict) else data.encode()
            self.send_response(status);self.send_header('Content-Type',media);self.end_headers();self.wfile.write(body)
        def log_message(self,*a):pass
    with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            # Dynamic port but exercise the unmodified Hub branch of PROBE.
            script=deploy.PROBE.replace('server=port==8000','server=True')
            r=subprocess.run([sys.executable,'-c',script,str(server.server_port)],input='a'*64,text=True,capture_output=True,env={**os.environ,'GS_API_KEY':'a'*64},timeout=15)
            assert (r.returncode==0)==(broken is None),r.stderr
        finally:server.shutdown();thread.join(5)


@pytest.mark.parametrize('enabled,generation,label',[(False,False,'無効'),(True,False,'読み取り'),(True,True,'生成可能')])
def test_web_mcp_status_without_secrets(tmp_path,monkeypatch,enabled,generation,label):
    from server import mcp_integration
    monkeypatch.setattr(mcp_integration,'build_sdk_app',lambda *a:Starlette())
    hub='a'*64;mcp='b'*64
    app=create_app(Config(tmp_path,hub,mcp_enabled=enabled,mcp_http_key=mcp,mcp_enable_generation=generation))
    with TestClient(app) as c:
        r=c.get('/');assert r.status_code==200
        assert f'id="mcp-mode">{label}</strong>' in r.text
        assert hub not in r.text and mcp not in r.text and '@@MCP_MODE@@' not in r.text


def test_mcp_tester_guards(tmp_path):
    spec=importlib.util.spec_from_file_location('tester',Path(__file__).resolve().parents[1]/'tools/mcp-tester.py')
    tester=importlib.util.module_from_spec(spec);spec.loader.exec_module(tester)
    a=SimpleNamespace(tool='submit_image_job',args='{}',apply=False,image=None)
    with pytest.raises(ValueError,match='--apply'):tester.arguments(a)
    a.apply=True;a.image=tmp_path/'image.png';a.image.write_bytes(b'x')
    assert tester.arguments(a)=={'image_base64':'eA=='}
    a.image.write_bytes(b'x'*(2*1024**2+1))
    with pytest.raises(ValueError,match='2 MiB'):tester.arguments(a)
    assert tester.local_url('http://127.0.0.1:27750/mcp')
    assert tester.local_url('https://michael:37750/mcp')
    with pytest.raises(Exception):tester.local_url('http://example.invalid/mcp')
