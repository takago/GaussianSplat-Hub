"""Generator API v1 and content-server integration (no GPU)."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib, io, os, socket, sqlite3, subprocess, sys, time, uuid
import httpx
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from server.config import Config
from server.main import create_app
from server.generator_client import GeneratorClient, validate_origin, ProtocolError
from generators.api import create_app as generator_app
from generators.idol.service import Engine
from test_server import KEY, AUTH, spz_data, verify, upload

TOKEN='generator-test-'+('w'*32)
GEN={'Authorization':'Bearer '+TOKEN}

def png(size=(40,30)):
    p=io.BytesIO();Image.new('RGB',size,'blue').save(p,format='PNG');return p.getvalue()

def new_service(c,url='http://127.0.0.1:8101',model='mock',**kwargs):
    return c.post('/v1/services',headers=AUTH,json={'name':'Test '+model,'url':url,'model':model,'api_key':TOKEN,**kwargs})

def submit(c,service_id,**params):
    image=params.pop('image',png());return c.post('/v1/jobs',headers=AUTH,data={'name':'Test content','service_id':service_id,**params},files={'image':('input.png',image,'image/png')})

def job(c,id):
    r=c.get('/v1/jobs/'+id,headers=AUTH);assert r.status_code==200,r.text;return r.json()

def cancel(c,id):return c.post('/v1/jobs/'+id+'/cancel',headers=AUTH,json={})

def wait_for(fn,timeout=15):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        v=fn()
        if v:return v
        time.sleep(.1)
    pytest.fail('Condition timed out')

@pytest.fixture
def fixture(tmp_path):
    p=tmp_path/'fixture.spz';p.write_bytes(spz_data(n=25));return p

@pytest.fixture
def core(tmp_path):
    app=create_app(Config(tmp_path/'data',KEY,enable_mock=True));c=TestClient(app);return app,c


def test_disabled_and_separate_credentials(tmp_path):
    c=TestClient(create_app(Config(tmp_path/'data',KEY,public_read=True)))
    assert c.get('/v1/generators',headers=AUTH).json()=={'enabled':False,'items':[]}
    assert c.get('/v1/services').status_code==401
    assert c.get('/v1/jobs',headers=GEN).status_code==401
    assert new_service(c).status_code==422
    assert new_service(c,model='idol',api_key=KEY).status_code==422
    assert new_service(c,model='unisharp').status_code==422
    assert c.post('/internal/worker/claim',headers=AUTH,json={'generator':'idol'}).status_code==404
    assert upload(c,spz_data()).status_code==201

def test_production_mock_disabled_even_with_old_environment(tmp_path,monkeypatch):
    monkeypatch.setenv('GS_API_KEY',KEY)
    monkeypatch.setenv('GS_DATA_DIR',str(tmp_path/'data'))
    monkeypatch.setenv('GS_ENABLE_MOCK','1')
    monkeypatch.delenv('GS_SIGNING',raising=False)
    assert not Config.env().enable_mock and Config.env().signing is False
    c=TestClient(create_app())
    assert c.get('/v1/info',headers=AUTH).json()['signing'] is False
    for model in ('mock','mock-scene'):
        assert new_service(c,model=model).status_code==422
    assert c.get('/v1/generators',headers=AUTH).json()=={'enabled':False,'items':[]}
    from argparse import ArgumentParser
    from generators.api import add_args
    parser=ArgumentParser();add_args(parser)
    for model in ('mock','mock-scene'):
        with pytest.raises(SystemExit):parser.parse_args(['--generator',model])


@pytest.mark.parametrize('url',['http://example.com','https://user:pass@example.com','https://example.com/path','file:///tmp/test','https://example.com?secret=x','https://example.com/#x','https://example.com:99999','https://example.com\\@localhost'])
def test_url_policy(url):
    with pytest.raises(ValueError):validate_origin(url)

def test_registration_and_no_key_exposure(core):
    app,c=core;r=new_service(c);assert r.status_code==201,r.text;s=r.json();assert s['connection']=='unknown'
    assert TOKEN not in c.get('/v1/services',headers=AUTH).text
    assert TOKEN not in c.get('/v1/generators',headers=AUTH).text
    assert new_service(c).status_code==409
    assert new_service(c,url='http://gpu.local:8102',model='unisharp',accept_noncommercial=True,allow_http=True).status_code==201
    assert c.get('/v1/services',headers=AUTH).json()['items'][0]['model']=='mock'
    assert c.delete('/v1/services/'+s['id'],headers=AUTH).status_code==200

@pytest.mark.parametrize('params',[{'gaussians':32},{'gaussians':32769},{'gaussians':1048608},{'seed':-1},{'margin':'nan'},{'margin':.5},{'background':'bad'},{'name':'   '},{'image':b'bad'}])
def test_bad_parameters(core,params):
    app,c=core;sid=new_service(c).json()['id'];assert submit(c,sid,**params).status_code==422


def test_queue_cancel_capacity(core):
    app,c=core;sid=new_service(c).json()['id'];ids=[submit(c,sid,name=f"Test {i}").json()['id'] for i in range(16)]
    assert submit(c,sid).status_code==429
    assert c.delete('/v1/services/'+sid,headers=AUTH).status_code==409
    assert cancel(c,ids[0]).json()['status']=='cancelled'
    assert submit(c,sid).status_code==202
    assert c.delete('/v1/jobs/'+ids[0],headers=AUTH).status_code==200


def test_service_api_idempotence_auth_and_assets(fixture,tmp_path):
    engine=Engine('mock',tmp_path,fixture,mock_delay=.1)
    with TestClient(generator_app(engine,TOKEN)) as c:
        assert c.get('/health').status_code==200
        assert c.get('/v1/info').status_code==401
        info=c.get('/v1/info',headers=GEN).json();assert info['api']=='gaussiansplat.generator.v1';assert info['models'][0]['mock']
        id=str(uuid.uuid4());data={'job_id':id,'model':'mock'};files={'image':('x.png',png())}
        assert c.post('/v1/jobs',headers=AUTH,data=data,files=files).status_code==401
        assert c.post('/v1/jobs',headers=GEN,data={**data,'model':'idol'},files=files).status_code==422
        assert c.post('/v1/jobs',headers=GEN,data=data,files=files).status_code==202
        assert c.post('/v1/jobs',headers=GEN,data=data,files=files).status_code==202
        assert c.post('/v1/jobs',headers=GEN,data={**data,'seed':9},files=files).status_code==409
        d=wait_for(lambda: j if (j:=c.get('/v1/jobs/'+id,headers=GEN).json())['status']=='completed' else None)
        r=c.get('/v1/jobs/'+id+'/result',headers=GEN);assert r.content==fixture.read_bytes();assert hashlib.sha256(r.content).hexdigest()==d['result']['files']['content']['sha256']
        assert c.get('/v1/jobs/'+id+'/camera',headers=GEN).status_code==404
        assert c.delete('/v1/jobs/'+id,headers=GEN).status_code==200
        assert c.get('/v1/jobs/'+id,headers=GEN).status_code==404


def test_generator_cancel(fixture,tmp_path):
    with TestClient(generator_app(Engine('mock',tmp_path,fixture,mock_delay=2),TOKEN)) as c:
        id=str(uuid.uuid4());r=c.post('/v1/jobs',headers=GEN,data={'job_id':id,'model':'mock'},files={'image':('x.png',png())});assert r.status_code==202
        wait_for(lambda:c.get('/v1/jobs/'+id,headers=GEN).json()['phase']=='generating')
        assert c.post('/v1/jobs/'+id+'/cancel',headers=GEN,json={}).status_code==200
        wait_for(lambda:c.get('/v1/jobs/'+id,headers=GEN).json()['status']=='cancelled')
        assert c.get('/v1/jobs/'+id+'/result',headers=GEN).status_code==409


@contextmanager
def live_process(tmp_path,kind,fixture=None,delay=0):
    tmp_path.mkdir(parents=True,exist_ok=True)
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    base=f'http://127.0.0.1:{port}';env={**os.environ,'GS_API_KEY':KEY,'GS_GENERATOR_KEY':TOKEN,'GS_DATA_DIR':str(tmp_path/'data'),'GS_SIGNING':'1','GS_PUBLIC_READ':'0'}
    if kind in ('core','core-no-mock'):
        code="from dataclasses import replace; from server.config import Config; from server.main import create_app; import uvicorn; uvicorn.run(create_app(replace(Config.env(),enable_mock=__import__('sys').argv[2]=='core')),host='127.0.0.1',port=int(__import__('sys').argv[1]))"
        cmd=[sys.executable,'-c',code,str(port),kind]
    elif kind=='fixture-idol':
        # Advertise the real wire model but use a fixture engine only in this test subprocess.
        code="import os,sys,uvicorn; from pathlib import Path; from generators.api import create_app; from generators.idol.service import Engine; from types import SimpleNamespace; p=Path(sys.argv[1]); e=Engine('mock',p.parent,p); adapter=SimpleNamespace(generator='idol',generate=e.generate,idle=e.idle,close=e.close); uvicorn.run(create_app(adapter,os.environ['GS_GENERATOR_KEY']),host='127.0.0.1',port=int(sys.argv[2]))"
        cmd=[sys.executable,'-c',code,str(fixture),str(port)]
    else:
        code="import os,sys,uvicorn; from pathlib import Path; from generators.api import create_app; from generators.idol.service import Engine; uvicorn.run(create_app(Engine(sys.argv[1],Path(sys.argv[2]).parent,Path(sys.argv[2]),mock_delay=float(sys.argv[4])),os.environ['GS_GENERATOR_KEY']),host='127.0.0.1',port=int(sys.argv[3]))"
        cmd=[sys.executable,'-c',code,kind,str(fixture),str(port),str(delay)]
    with (tmp_path/'process.log').open('w') as log:
        p=subprocess.Popen(cmd,env=env,stdout=log,stderr=log)
        try:
            with httpx.Client(base_url=base,trust_env=False,timeout=10) as c:
                def ready():
                    if p.poll() is not None:pytest.fail('Process exited: '+(tmp_path/'process.log').read_text())
                    try:return c.get('/health').status_code==200
                    except httpx.HTTPError:return False
                wait_for(ready);yield base,c
        finally:
            p.terminate()
            try:p.wait(timeout=12)
            except subprocess.TimeoutExpired:p.kill();p.wait(timeout=5)


@pytest.mark.parametrize('model,kind,params',[('mock','object',{}),('mock-scene','scene',{'projection':'panorama','image':png((80,40))})])
def test_real_http_end_to_end(tmp_path,fixture,model,kind,params):
    with live_process(tmp_path/'gpu',model,fixture) as (url,g),live_process(tmp_path/'cpu','core') as (_,c):
        sid=new_service(c,url,model).json()['id'];r=c.post('/v1/services/'+sid+'/test',headers=AUTH,json={});assert r.json()['connection']=='online',r.text
        j=submit(c,sid,**params);assert j.status_code==202,j.text;id=j.json()['id']
        def finished():
            j=job(c,id)
            assert j['status']!='failed',j
            return j if j['status']=='completed' else None
        done=wait_for(finished);assert done['result']['kind']==kind
        e=c.get('/v1/'+kind+'s/'+id,headers=AUTH).json();m=verify(e,c.get('/v1/signing-key',headers=AUTH).json()['public_key_pem']);assert m['name']=='[MOCK] Test content';assert m['gaussian_count']==25
        assert c.get('/v1/'+kind+'s/'+id+'/content',headers=AUTH).content==fixture.read_bytes()
        assert c.get('/v1/'+('scenes' if kind=='object' else 'objects')+'/'+id,headers=AUTH).status_code==404
        wait_for(lambda:g.get('/v1/jobs/'+id,headers=GEN).status_code==404)
        assert c.delete('/v1/jobs/'+id,headers=AUTH).status_code==200
        assert c.get('/v1/'+kind+'s/'+id,headers=AUTH).status_code==200


def test_http_cancel(tmp_path,fixture):
    with live_process(tmp_path/'gpu','mock',fixture,delay=5) as (url,g),live_process(tmp_path/'cpu','core') as (_,c):
        sid=new_service(c,url).json()['id'];id=submit(c,sid).json()['id'];wait_for(lambda:job(c,id)['phase']=='generating')
        assert cancel(c,id).json()['status']=='cancelled';wait_for(lambda:g.get('/v1/jobs/'+id,headers=GEN).status_code==404)
        assert c.get('/v1/objects',headers=AUTH).json()['total']==0


def test_restart_preserves_existing_content_services_and_queued(tmp_path):
    cfg=Config(tmp_path/'data',KEY,enable_mock=True);app=create_app(cfg);c=TestClient(app)
    old=upload(c,spz_data()).json();sid=new_service(c).json()['id'];id=submit(c,sid).json()['id'];kid=c.get('/v1/info',headers=AUTH).json()['kid']
    c=TestClient(create_app(cfg));assert job(c,id)['status']=='queued';assert c.get('/v1/services',headers=AUTH).json()['items'][0]['id']==sid
    assert c.get('/v1/info',headers=AUTH).json()['kid']==kid
    assert c.get('/v1/objects/'+old['manifest']['id'],headers=AUTH).json()==old


def test_legacy_pending_jobs_migration(tmp_path):
    root=tmp_path/'data';root.mkdir();db=root/'catalog.sqlite3';id=str(uuid.uuid4())
    with sqlite3.connect(db) as c:
        c.execute('CREATE TABLE jobs (id TEXT PRIMARY KEY,generator TEXT,name TEXT,params TEXT,status TEXT,phase TEXT,created REAL,updated REAL,lease TEXT,lease_until REAL,deadline REAL,error TEXT,result_count INTEGER)')
        c.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(id,'idol','legacy','{}','running','generating',time.time(),time.time(),'old',1,1,None,None))
    c=TestClient(create_app(Config(root,KEY)));assert job(c,id)['error']=='legacy_pull_job';assert job(c,id)['status']=='failed'


def test_invalid_hash_and_redirect(tmp_path):
    def handler(req):
        assert req.headers['authorization']=='Bearer '+TOKEN
        if req.url.path.endswith('/result'):return httpx.Response(200,content=b'abc',headers={'Content-Length':'3'})
        return httpx.Response(302,headers={'Location':'https://other.example/'})
    with GeneratorClient('https://gpu.example',TOKEN,transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(ProtocolError):c.download(str(uuid.uuid4()),'content',{'bytes':3,'sha256':'0'*64},tmp_path/'out')
        with pytest.raises(httpx.HTTPStatusError):c.probe('idol')


def test_scene_parameters(core):
    app,c=core;sid=new_service(c,model='mock-scene').json()['id']
    assert submit(c,sid,projection='panorama',image=png((80,41))).status_code==422
    assert submit(c,sid,projection='fisheye').status_code==422
    assert submit(c,sid,projection='panorama',image=png((80,40))).status_code==202


class FakeRemote:
    """Deterministic third-party API client test double; HTTP tested separately."""
    def __init__(self,model,assets,n=25,phase='completed',cancel_on_download=None):
        self.model=model;self.assets=assets;self.n=n;self.phase=phase;self.cancel_on_download=cancel_on_download;self.id=None;self.submits=0
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def probe(self,model):assert model==self.model
    def submit(self,id,model,params,image):self.id=id;self.submits+=1;return self.status(id)
    def status(self,id):
        assert id==self.id
        return {'id':id,'model':self.model,'status':self.phase,'phase':'generating' if self.phase=='running' else self.phase,
                'result':{'kind':'scene' if self.model in ('unisharp','mock-scene') else 'object','format':'spz','gaussian_count':self.n,
                          'files':{k:{'bytes':len(v),'sha256':hashlib.sha256(v).hexdigest()} for k,v in self.assets.items()}} if self.phase=='completed' else None}
    def download(self,id,role,desc,dest):
        dest.write_bytes(self.assets[role])
        if self.cancel_on_download:self.cancel_on_download()
    def cancel(self,id):self.phase='cancelled'
    def delete(self,id):pass


@pytest.mark.parametrize('model,assets,n',[('idol',{'content':spz_data(n=25)},25),('idol',{'content':spz_data(n=32768,degree=1)},32768),('mock',{'content':b'invalid'},25),('mock',{'content':spz_data(n=25)},24),('mock',{'content':spz_data(n=25),'camera':b'[]'},25),('unisharp',{'content':spz_data(n=25),'camera':b'[{}]'},25)])
def test_reject_remote_model_or_camera(core,monkeypatch,model,assets,n):
    app,c=core;remote=FakeRemote(model,assets,n);monkeypatch.setattr('server.jobs.GeneratorClient',lambda *a,**kw:remote)
    sid=new_service(c,model=model,accept_noncommercial=True).json()['id'];id=submit(c,sid,gaussians=32768).json()['id'];app.state.dispatch_once()
    assert job(c,id)['status']=='failed';assert c.get('/v1/objects',headers=AUTH).json()['total']==0;assert c.get('/v1/scenes',headers=AUTH).json()['total']==0


def test_signed_scene_camera(core,monkeypatch,tmp_path):
    from generators.unisharp.runner import reference_camera
    camera=tmp_path/'camera.json';reference_camera(camera);data=camera.read_bytes()
    app,c=core;remote=FakeRemote('unisharp',{'content':spz_data(n=25),'camera':data});monkeypatch.setattr('server.jobs.GeneratorClient',lambda *a,**kw:remote)
    sid=new_service(c,model='unisharp',accept_noncommercial=True).json()['id'];id=submit(c,sid).json()['id'];app.state.dispatch_once();assert job(c,id)['status']=='completed'
    m=verify(c.get('/v1/scenes/'+id,headers=AUTH).json(),c.get('/v1/signing-key',headers=AUTH).json()['public_key_pem']);assert m['camera_count']==1 and m['files']['camera']['sha256']==hashlib.sha256(data).hexdigest()
    assert c.get('/v1/scenes/'+id+'/camera',headers=AUTH).content==data


def test_cancel_during_result_import(core,monkeypatch):
    app,c=core;sid=new_service(c).json()['id'];id=submit(c,sid).json()['id'];remote=FakeRemote('mock',{'content':spz_data(n=25)},cancel_on_download=lambda:cancel(c,id));monkeypatch.setattr('server.jobs.GeneratorClient',lambda *a,**kw:remote)
    app.state.dispatch_once();assert job(c,id)['status']=='cancelled';assert c.get('/v1/objects',headers=AUTH).json()['total']==0


def test_resume_remote_after_catalogue_restart(tmp_path,monkeypatch):
    cfg=Config(tmp_path/'data',KEY,enable_mock=True);app=create_app(cfg);c=TestClient(app);sid=new_service(c).json()['id'];id=submit(c,sid).json()['id']
    remote=FakeRemote('mock',{'content':spz_data(n=25)},phase='running');monkeypatch.setattr('server.jobs.GeneratorClient',lambda *a,**kw:remote);app.state.dispatch_once();assert remote.submits==1 and job(c,id)['status']=='running'
    app=create_app(cfg);c=TestClient(app);remote.phase='completed';app.state.dispatch_once();assert remote.submits==1 and job(c,id)['status']=='completed'
    app.state.dispatch_once();assert c.get('/v1/objects',headers=AUTH).json()['total']==1


def test_request_validation_does_not_echo_secret(core):
    app,c=core;secret='secret123';r=new_service(c,api_key=secret);assert r.status_code==422 and secret not in r.text


def test_preview_version_and_fresh_schema(tmp_path):
    from server import __version__
    root = tmp_path / 'catalogue'
    c = TestClient(create_app(Config(root, KEY)))
    assert c.get('/health').json()['version'] == __version__
    assert c.get('/v1/info', headers=AUTH).json()['version'] == __version__
    html = c.get('/').text
    assert f'v{__version__}' in html and '@@SERVER_VERSION@@' not in html
    assert 'id="tab-services"' in html and 'id="generate-submit" disabled' in html
    with sqlite3.connect(root / 'catalog.sqlite3') as db:
        columns = {r[1] for r in db.execute('PRAGMA table_info(jobs)')}
    assert not {'lease', 'lease_until'} & columns
    assert {'service_id', 'remote_accepted', 'cleanup'} <= columns
    assert c.get('/v1/generators', headers=AUTH).json() == {'enabled': False, 'items': []}


def test_edit_registered_generator(core):
    _,c=core;s=new_service(c).json();sid=s['id'];path='/v1/services/'+sid
    draft={'name':'updated','url':s['url'],'allow_http':s['allow_http']}
    assert c.post(path+'/settings',json=draft).status_code==401
    r=c.post(path+'/settings',headers=AUTH,json=draft);assert r.status_code==200,r.text
    assert r.json()['id']==sid and r.json()['name']=='updated' and TOKEN not in r.text
    assert c.post(path+'/settings',headers=AUTH,json=draft|{'url':'http://127.0.0.1:9999'}).status_code==422
    jid=submit(c,sid).json()['id'];assert c.post(path+'/settings',headers=AUTH,json=draft).status_code==409
    cancel(c,jid);assert c.post(path+'/settings',headers=AUTH,json=draft).status_code==200
    assert job(c,jid)['service_id']==sid
