from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sqlite3
import ssl
import threading

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient

from server.ai_services import AIClient, AIError
from server.config import Config
from server.generator_client import GeneratorClient
from server.main import create_app
from server.transport import trusted_context
from test_server import KEY, AUTH, spz_data, glb_data, upload, verify
from test_gaussianart_v015 import TOKEN
from test_jobs import new_service
from test_generator_registry import setup, list_models


@pytest.fixture
def certificates(tmp_path):
    now = datetime.now(timezone.utc)
    def issue(name, key, issuer, signer, ca=False):
        subject=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,name)])
        builder=(x509.CertificateBuilder().subject_name(subject).issuer_name(issuer or subject)
                 .public_key(key.public_key()).serial_number(x509.random_serial_number())
                 .not_valid_before(now-timedelta(days=1)).not_valid_after(now+timedelta(days=1))
                 .add_extension(x509.BasicConstraints(ca=ca,path_length=None),critical=True)
                 .add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,key_encipherment=False,
                    data_encipherment=False,key_agreement=False,key_cert_sign=ca,crl_sign=ca,encipher_only=None,decipher_only=None),critical=True)
                 .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),critical=False)
                 .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()),critical=False))
        if not ca:
            builder=builder.add_extension(x509.SubjectAlternativeName([x509.DNSName('localhost')]),critical=False)
        return builder.sign(signer,hashes.SHA256())
    ca_key=ec.generate_private_key(ec.SECP256R1());ca=issue('Test Lab CA',ca_key,None,ca_key,True)
    leaf_key=ec.generate_private_key(ec.SECP256R1());leaf=issue('localhost',leaf_key,ca.subject,ca_key)
    ca_path=tmp_path/'ca.pem';cert=tmp_path/'server.pem';key=tmp_path/'server.key'
    ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    cert.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    key.write_bytes(leaf_key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()));key.chmod(0o600)
    return ca_path,cert,key


@contextmanager
def https_server(cert,key):
    calls=[]
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            body=b'{"ok":true}';self.send_response(200);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        def log_message(self,*a):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key)
    server.socket=ctx.wrap_socket(server.socket,server_side=True)
    worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
    try:yield server.server_port,calls
    finally:server.shutdown();server.server_close();worker.join(3)


def test_outbound_real_tls_and_service_isolation(certificates,monkeypatch):
    ca,cert,key=certificates;monkeypatch.delenv('SSL_CERT_FILE',raising=False)
    with https_server(cert,key) as (port,calls):
        origin=f'https://localhost:{port}'
        with GeneratorClient(origin,TOKEN) as c:
            with pytest.raises(httpx.ConnectError):c.json('GET','/v1/info')
        assert not calls
        with GeneratorClient(origin,TOKEN,verify_tls=False) as c:assert c.json('GET','/v1/info')['ok']
        with GeneratorClient(origin,TOKEN) as c:
            with pytest.raises(httpx.ConnectError):c.json('GET','/v1/info')
        monkeypatch.setenv('SSL_CERT_FILE',str(ca))
        with GeneratorClient(origin,TOKEN) as c:assert c.json('GET','/v1/info')['ok']
        with GeneratorClient(f'https://127.0.0.1:{port}',TOKEN) as c:
            with pytest.raises(httpx.ConnectError):c.json('GET','/v1/info')
        row={'base_url':origin+'/v1','api_key':TOKEN,'allow_http':False,'timeout_seconds':5,'verify_tls':True}
        with AIClient(row) as c:assert json.loads(c.fetch('GET',origin+'/v1/models',4096))['ok']
        monkeypatch.setenv('SSL_CERT_FILE',str(ca.parent/'missing.pem'))
        with pytest.raises(OSError):GeneratorClient(origin,TOKEN)
        with pytest.raises(AIError,match='external_tls_trust_failed'):AIClient(row)


def test_default_unsigned_spz_glb_hash_and_legacy_signed(tmp_path,monkeypatch):
    monkeypatch.setenv('GS_API_KEY',KEY);monkeypatch.setenv('GS_DATA_DIR',str(tmp_path/'fresh'));monkeypatch.delenv('GS_SIGNING',raising=False)
    c=TestClient(create_app());assert c.get('/v1/info',headers=AUTH).json()['signing'] is False
    assert c.get('/v1/signing-key',headers=AUTH).status_code==404
    for data,filename in [(spz_data(),'a.spz'),(glb_data(),'a.glb')]:
        kind='objects'
        r=c.post('/v1/objects',headers=AUTH,data={'name':filename},files={'model':(filename,data)})
        assert r.status_code==201,r.text;e=r.json();assert e['signature'] is None
        path='/v1/'+kind+'/'+e['manifest']['id']+'/content'
        assert c.get(path,headers=AUTH).content==data
        assert e['manifest']['files']['content']['sha256']==hashlib.sha256(data).hexdigest()
        assert c.get(path).status_code==401
    assert not (tmp_path/'fresh'/'signing-key.pem').exists()
    assert c.post('/v1/objects',headers=AUTH,data={'name':'bad'},files={'model':('bad.spz',b'bad')}).status_code==422
    monkeypatch.setenv('GS_DATA_DIR',str(tmp_path/'old'));monkeypatch.setenv('GS_SIGNING','1')
    c=TestClient(create_app());e=upload(c,spz_data()).json();key=c.get('/v1/signing-key',headers=AUTH).json();verify(e,key['public_key_pem'])
    monkeypatch.delenv('GS_SIGNING');c=TestClient(create_app());assert c.get('/v1/info',headers=AUTH).json()['signing'] is False
    monkeypatch.setenv('GS_SIGNING','auto');c=TestClient(create_app());assert c.get('/v1/info',headers=AUTH).json()['signing'] is True
    assert c.get('/v1/signing-key',headers=AUTH).json()==key
    monkeypatch.setenv('GS_SIGNING','0');c=TestClient(create_app());assert not c.get('/v1/info',headers=AUTH).json()['signing']
    assert c.get('/v1/signing-key',headers=AUTH).json()==key
    assert c.get('/v1/objects/'+e['manifest']['id'],headers=AUTH).json()==e
    monkeypatch.setenv('GS_SIGNING','invalid')
    with pytest.raises(RuntimeError):create_app()


def test_generator_tls_edit_and_migration(tmp_path,monkeypatch):
    cfg,app,c,remote,state,sid=setup(tmp_path,monkeypatch)
    path='/v1/services/'+sid+'/settings';s=c.get('/v1/services',headers=AUTH).json()['items'][0]
    assert s['verify_tls'] is True and list_models(c)
    edit={'name':s['name'],'url':s['url'],'allow_http':s['allow_http'],'accept_noncommercial':s['accept_noncommercial'],'verify_tls':False}
    assert c.post(path,headers=AUTH,json=edit).status_code==422
    r=c.post(path,headers=AUTH,json={**edit,'api_key':TOKEN});assert r.status_code==200,r.text
    assert not r.json()['verify_tls'] and not list_models(c)
    del edit['verify_tls'];assert c.post(path,headers=AUTH,json=edit).json()['verify_tls'] is False
    with sqlite3.connect(cfg.root/'catalog.sqlite3') as db:
        db.execute('ALTER TABLE generation_services DROP COLUMN verify_tls')
    c=TestClient(create_app(cfg));assert c.get('/v1/services',headers=AUTH).json()['items'][0]['verify_tls'] is True


def test_unsigned_generated_spz(tmp_path,monkeypatch):
    from test_jobs import FakeRemote, submit, job
    app=create_app(Config(tmp_path,KEY,signing=False,enable_mock=True));c=TestClient(app)
    raw=spz_data(n=25);remote=FakeRemote('mock',{'content':raw})
    monkeypatch.setattr('server.jobs.GeneratorClient',lambda *a,**kw:remote)
    sid=new_service(c).json()['id'];r=submit(c,sid);assert r.status_code==202,r.text
    jid=r.json()['id'];app.state.dispatch_once();assert job(c,jid)['status']=='completed'
    e=c.get('/v1/objects/'+jid,headers=AUTH).json();assert e['signature'] is None
    assert e['manifest']['files']['content']['sha256']==hashlib.sha256(raw).hexdigest()
    assert c.get('/v1/objects/'+jid+'/content',headers=AUTH).content==raw
    assert not (tmp_path/'signing-key.pem').exists()


def test_external_https_proxy_over_plain_http_backend(certificates,tmp_path,monkeypatch):
    # Test topology only: TLS terminates in a disposable test proxy, not Hub.
    # Production Caddy configuration must also be validated on the deployment host.
    import http.client,socket,subprocess,sys,time
    ca,cert,key=certificates
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    env={**os.environ,'GS_DATA_DIR':str(tmp_path/'backend'),'GS_API_KEY':KEY,'GS_SIGNING':'0'}
    proc=subprocess.Popen([sys.executable,'-m','uvicorn','server.main:create_app','--factory','--host','127.0.0.1','--port',str(port),'--no-proxy-headers'],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    proxy=None;worker=None
    try:
        with httpx.Client(base_url=f'http://127.0.0.1:{port}',trust_env=False,timeout=1) as c:
            for _ in range(100):
                if proc.poll() is not None:pytest.fail('HTTP backend exited')
                try:
                    r=c.get('/health');break
                except httpx.TransportError:time.sleep(.05)
            else:pytest.fail('HTTP backend did not start')
            assert r.status_code==200
        class Proxy(BaseHTTPRequestHandler):
            def forward(self):
                body=self.rfile.read(int(self.headers.get('Content-Length','0')))
                conn=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
                try:
                    conn.request(self.command,self.path,body=body,headers={k:v for k,v in self.headers.items() if k.lower() not in ('connection','transfer-encoding')})
                    response=conn.getresponse();payload=response.read()
                    self.send_response(response.status)
                    for k,v in response.getheaders():
                        if k.lower() not in ('connection','transfer-encoding','content-length','server','date'):self.send_header(k,v)
                    self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
                finally:conn.close()
            do_GET=do_POST=forward
            def log_message(self,*args):pass
        proxy=ThreadingHTTPServer(('127.0.0.1',0),Proxy)
        ssl_context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ssl_context.load_cert_chain(cert,key)
        proxy.socket=ssl_context.wrap_socket(proxy.socket,server_side=True)
        worker=threading.Thread(target=proxy.serve_forever,daemon=True);worker.start()
        monkeypatch.setenv('SSL_CERT_FILE',str(ca))
        with httpx.Client(base_url=f'https://localhost:{proxy.server_port}',verify=trusted_context(),trust_env=False,timeout=5) as c:
            assert c.get('/health').status_code==200
            assert c.get('/v1/info').status_code==401
            assert c.get('/v1/info',headers=AUTH).json()['signing'] is False
            assert c.get('/mcp').status_code==404 # MCP disabled, proxy does not block the route
            data=spz_data();r=c.post('/v1/objects',headers=AUTH,data={'name':'proxy-test'},files={'model':('test.spz',data)})
            assert r.status_code==201,r.text
            e=r.json();assert e['signature'] is None
            assert e['manifest']['files']['content']['sha256']==hashlib.sha256(data).hexdigest()
            assert c.get('/v1/objects/'+e['manifest']['id']+'/content',headers=AUTH).content==data
        assert not (tmp_path/'backend'/'signing-key.pem').exists()
    finally:
        if proxy is not None:
            if worker is not None:proxy.shutdown();worker.join(3)
            proxy.server_close()
        proc.terminate()
        try:proc.wait(5)
        except subprocess.TimeoutExpired:proc.kill();proc.wait()


def test_unsigned_generated_glb(tmp_path,monkeypatch):
    from test_gaussianart_v015 import Remote, CIRCLE, register, submit
    from test_jobs import job
    remote=Remote();monkeypatch.setattr('server.jobs.GeneratorClient',lambda *a,**kw:GeneratorClient(*a,**kw,transport=httpx.MockTransport(remote)))
    app=create_app(Config(tmp_path,KEY,signing=False));c=TestClient(app)
    sid=register(c).json()['id'];r=submit(c,sid,CIRCLE,text='ABC');assert r.status_code==202,r.text
    jid=r.json()['id'];app.state.dispatch_once();assert job(c,jid)['status']=='completed'
    raw=remote.body(CIRCLE);e=c.get('/v1/objects/'+jid,headers=AUTH).json()
    assert e['signature'] is None and e['manifest']['format']=='glb'
    assert e['manifest']['files']['content']['sha256']==hashlib.sha256(raw).hexdigest()
    assert c.get('/v1/objects/'+jid+'/content',headers=AUTH).content==raw
    assert not (tmp_path/'signing-key.pem').exists()


def test_signing_failure_never_downgrades(tmp_path,monkeypatch):
    from server.signing import Signer
    c=TestClient(create_app(Config(tmp_path,KEY,signing=True)),raise_server_exceptions=False)
    def fail(*a):raise RuntimeError('test signing failure')
    monkeypatch.setattr(Signer,'sign',fail)
    r=upload(c,spz_data());assert r.status_code>=400
    assert c.get('/v1/objects',headers=AUTH).json()['total']==0


def test_v072_fingerprint_normalizes_tls_column(tmp_path,monkeypatch):
    from server.ai_schema import normalized_db_hash
    cfg,app,c,remote,state,sid=setup(tmp_path,monkeypatch)
    with sqlite3.connect(cfg.root/'catalog.sqlite3') as db:
        before=normalized_db_hash(db,ignore_generator_registry=True)
        db.execute('ALTER TABLE generation_services DROP COLUMN verify_tls');db.commit()
        assert normalized_db_hash(db,ignore_generator_registry=True)==before
    create_app(cfg)
    with sqlite3.connect(cfg.root/'catalog.sqlite3') as db:
        assert normalized_db_hash(db,ignore_generator_registry=True)==before
        db.execute('UPDATE generation_services SET verify_tls=0');db.commit()
        assert normalized_db_hash(db,ignore_generator_registry=True)!=before


def test_managed_overlays_are_server_only_and_backup_config(tmp_path,monkeypatch):
    from tools import deploy as d, deploy_backup
    monkeypatch.setattr(d,'ROOT',tmp_path);monkeypatch.setattr(d,'STATE',tmp_path/'.hub');d.STATE.mkdir()
    ca=d.STATE/'ca-server.yaml';ca.write_text('services: {}\n')
    seen=[];monkeypatch.setattr(d,'docker',lambda *args,**kw:seen.append(args))
    d.compose('server','p','ps');d.compose('idol','i','ps')
    assert ca in seen[0] and ca not in seen[1]
    assert ca in deploy_backup.config_files(d)
