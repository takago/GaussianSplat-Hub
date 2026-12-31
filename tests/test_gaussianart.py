"""CPU integration with the real HTTP client; no LLM, GPU, or GaussianArt code."""
import hashlib
import io
from urllib.parse import parse_qs
import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from server.config import Config
from server.main import create_app
from server.generator_client import GeneratorClient
from server.generator_protocol import MODELS, model_info
from test_server import KEY, AUTH, spz_data, glb_data, verify

TOKEN='art-test-'+('g'*32)
PROMPT='青く輝く魔法陣を作る'

def image():
    p=io.BytesIO();Image.new('RGB',(40,20),'blue').save(p,format='PNG');return p.getvalue()

class Remote:
    def __init__(self,model,body,count,*,status='completed',bad=None):
        self.model=model;self.body=body;self.count=count;self.phase=status;self.bad=bad
        self.id=None;self.posts=[];self.deleted=False;self.cancelled=False
    def __call__(self,r):
        assert r.headers['authorization']=='Bearer '+TOKEN
        assert KEY not in str(r.url) and KEY.encode() not in r.content
        p=r.url.path
        if p=='/v1/info':
            info=model_info(self.model)
            if self.bad=='capability':info['format']='spz' if info['format']=='glb' else 'glb'
            if self.bad=='spz_version':info['spz_version']=4
            return httpx.Response(200,json={'api':'gaussiansplat.generator.v1','models':[info]})
        if r.method=='POST' and p=='/v1/jobs':
            self.posts.append((r.headers['content-type'],r.content))
            if model_info(self.model)['input']=='text':
                data=parse_qs(r.content.decode());self.id=data['job_id'][0]
                assert data['model']==[self.model] and data['prompt']==[PROMPT]
                assert set(data)<= {'job_id','model','prompt','quality','seed'}
            else:
                import re
                self.id=re.search(rb'name="job_id"\r\n\r\n([a-f0-9-]+)',r.content).group(1).decode()
                assert b'name="image"' in r.content and b'name="prompt"' not in r.content
            return httpx.Response(202,json=self.state())
        assert self.id and p.startswith('/v1/jobs/'+self.id),p
        if r.method=='DELETE':self.deleted=True;return httpx.Response(200,json={'deleted':self.id})
        if p.endswith('/cancel'):self.phase='cancelled';self.cancelled=True;return httpx.Response(200,json=self.state())
        if p.endswith('/result'):
            return httpx.Response(200,content=self.body,headers={'Content-Length':str(len(self.body))})
        return httpx.Response(200,json=self.state())
    def state(self):
        fmt=model_info(self.model)['format'];kind=model_info(self.model)['kind']
        result={'kind':kind,'format':fmt,'gaussian_count':self.count,'files':{'content':{'bytes':len(self.body),'sha256':hashlib.sha256(self.body).hexdigest()}}}
        if self.bad=='hash':result['files']['content']['sha256']='0'*64
        if self.bad=='count':result['gaussian_count']+=1
        if self.bad=='format':result['format']='spz' if fmt=='glb' else 'glb'
        if self.bad=='kind':result['kind']='scene' if kind=='object' else 'object'
        if self.bad=='camera':result['files']['camera']={'bytes':1,'sha256':'0'*64}
        if self.bad=='size':result['files']['content']['bytes']=16*1024**2+1
        return {'id':self.id,'model':self.model,'status':self.phase,'phase':'generating' if self.phase=='running' else self.phase,'result':result if self.phase=='completed' else None}

def setup(tmp_path,monkeypatch,remote):
    app=create_app(Config(tmp_path,KEY,enable_mock=True));c=TestClient(app)
    monkeypatch.setattr('server.jobs.GeneratorClient',lambda *args,**kw:GeneratorClient(*args,**kw,transport=httpx.MockTransport(remote)))
    r=c.post('/v1/services',headers=AUTH,json={'name':'Test service','url':'http://127.0.0.1:8103','model':remote.model,'api_key':TOKEN,'accept_noncommercial':True})
    assert r.status_code==201,r.text;sid=r.json()['id']
    assert TOKEN not in r.text and r.json()['input']==model_info(remote.model)['input']
    return app,c,sid

def submit(c,sid,**extra):
    return c.post('/v1/jobs',headers=AUTH,data={'name':'Art','service_id':sid,'prompt':PROMPT,**extra})

def job(c,id):return c.get('/v1/jobs/'+id,headers=AUTH).json()

@pytest.mark.parametrize('model,quality,seed', [('gaussianart-static','draft',None),('gaussianart-animated','ultra','123')])
def test_text_roundtrip(tmp_path,monkeypatch,model,quality,seed):
    fmt=model_info(model)['format'];body=glb_data() if fmt=='glb' else spz_data();count=2 if fmt=='glb' else 3
    remote=Remote(model,body,count);app,c,sid=setup(tmp_path,monkeypatch,remote)
    assert c.post('/v1/services/'+sid+'/test',headers=AUTH,json={}).json()['connection']=='online'
    r=submit(c,sid,quality=quality,**({'seed':seed} if seed else {}));assert r.status_code==202,r.text;id=r.json()['id']
    assert not (tmp_path/'jobs'/id/'input.image').exists()
    app.state.dispatch_once();j=job(c,id);assert j['status']=='completed',j
    typ,data=remote.posts[0];assert typ=='application/x-www-form-urlencoded';form=parse_qs(data.decode());assert form['quality']==[quality]
    assert form.get('seed')==([seed] if seed else None)
    result=c.get('/v1/objects/'+id,headers=AUTH);m=verify(result.json(),c.get('/v1/signing-key',headers=AUTH).json()['public_key_pem'])
    assert j['result']['format']==fmt==m['format'];assert m['animated']==(fmt=='glb');assert m['gaussian_count']==count
    assert m['files']['content']['filename']=='model.'+fmt and m['files']['content']['sha256']==hashlib.sha256(body).hexdigest()
    assert PROMPT not in result.text and c.get('/v1/objects/'+id+'/content',headers=AUTH).content==body
    assert c.get('/v1/jobs/'+id).status_code==401
    app.state.dispatch_once();assert remote.deleted
    assert c.delete('/v1/jobs/'+id,headers=AUTH).status_code==200
    assert c.get('/v1/objects/'+id,headers=AUTH).status_code==200

@pytest.mark.parametrize('bad',['hash','count','format','kind','camera','size','capability','spz_version','static_glb','invalid_glb'])
def test_reject_result(tmp_path,monkeypatch,bad):
    body=glb_data(animated=False) if bad=='static_glb' else b'not GLB' if bad=='invalid_glb' else glb_data()
    remote=Remote('gaussianart-animated',body,2,bad=bad);app,c,sid=setup(tmp_path,monkeypatch,remote)
    r=submit(c,sid)
    if bad in ('capability','spz_version'):
        assert r.status_code==502 and not remote.posts
        assert c.get('/v1/jobs',headers=AUTH).json()['total']==0
    else:
        assert r.status_code==202,r.text;id=r.json()['id'];app.state.dispatch_once()
        assert job(c,id)['status']=='failed',job(c,id)
    assert c.get('/v1/objects',headers=AUTH).json()['total']==0

@pytest.mark.parametrize('data',[{'prompt':''},{'prompt':'  '},{'prompt':'あ'*2731},{'quality':'invalid'},{'seed':'-1'},{'seed':str(2**63)}])
def test_invalid_text(tmp_path,monkeypatch,data):
    app,c,sid=setup(tmp_path,monkeypatch,Remote('gaussianart-static',spz_data(),3))
    assert submit(c,sid,**data).status_code==422
    assert c.get('/v1/jobs',headers=AUTH).json()['total']==0

@pytest.mark.parametrize('model',['idol','unisharp','mock','mock-scene'])
def test_legacy_image_models(tmp_path,monkeypatch,model):
    count=32768 if model=='idol' else 3;body=spz_data(n=count)
    remote=Remote(model,body,count);app,c,sid=setup(tmp_path,monkeypatch,remote)
    d={'name':'Old','service_id':sid,'gaussians':32768};assert c.post('/v1/jobs',headers=AUTH,data=d).status_code==422
    r=c.post('/v1/jobs',headers=AUTH,data=d,files={'image':('x.png',image(),'image/png')});assert r.status_code==202,r.text
    id=r.json()['id'];app.state.dispatch_once();assert job(c,id)['status']=='completed',job(c,id)
    assert remote.posts[0][0].startswith('multipart/form-data;');assert job(c,id)['result']['format']=='spz'
    assert c.get('/v1/'+model_info(model)['kind']+'s/'+id+'/content',headers=AUTH).content==body
    assert set(MODELS)=={'idol','unisharp','mock','mock-scene'}


def test_cancel_and_restart(tmp_path,monkeypatch):
    remote=Remote('gaussianart-animated',glb_data(),2,status='running');app,c,sid=setup(tmp_path,monkeypatch,remote)
    r=submit(c,sid);id=r.json()['id'];app.state.dispatch_once();assert job(c,id)['status']=='running'
    app=create_app(Config(tmp_path,KEY));c=TestClient(app);app.state.dispatch_once();assert len(remote.posts)==1
    assert c.post('/v1/jobs/'+id+'/cancel',headers=AUTH,json={}).status_code==200
    app.state.dispatch_once();assert remote.cancelled
    app.state.dispatch_once();assert remote.deleted and c.get('/v1/objects',headers=AUTH).json()['total']==0


def test_text_image_exclusive(tmp_path,monkeypatch):
    app,c,sid=setup(tmp_path,monkeypatch,Remote('gaussianart-static',spz_data(),3))
    r=c.post('/v1/jobs',headers=AUTH,data={'name':'x','service_id':sid,'prompt':PROMPT},files={'image':('x.png',image())})
    assert r.status_code==422
