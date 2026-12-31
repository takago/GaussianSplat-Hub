"""New server-issued IDs, one-origin registration, lifecycle and migration."""
import hashlib
import sqlite3
import uuid
from urllib.parse import parse_qs
import httpx
import pytest
from fastapi.testclient import TestClient
from server.config import Config
from server.main import create_app
from server.generator_client import GeneratorClient
from server.generator_protocol import art_schema, model_info, TEXT_MODELS
from test_gaussianart import TOKEN, job
from test_server import KEY, AUTH, glb_data, spz_data

CIRCLE='gaussianart-circle-animated'
FREE='gaussianart-animated'
ORIGIN='http://127.0.0.1:8103'
class Remote:
    def __init__(self):
        self.models=list(TEXT_MODELS);self.jobs={};self.keys={};self.posts=[];self.paths=[];self.policy='server';self.phase='completed';self.lost=False;self.bad_id=None;self.llm=True
    def __call__(self,r):
        assert r.headers['authorization']=='Bearer '+TOKEN
        p=r.url.path;self.paths.append((r.method,p))
        if p=='/v1/info':
            return httpx.Response(200,json={'api':'gaussiansplat.generator.v1','job_id_policy':self.policy,'result_ttl_seconds':3600,'models':[dict(model_info(m),parameters=art_schema(m,llm=self.llm)) for m in self.models]})
        if r.method=='POST' and p=='/v1/jobs':
            form={k:v[0] for k,v in parse_qs(r.content.decode()).items()};assert 'job_id' not in form
            key=r.headers['idempotency-key'];assert str(uuid.UUID(key))==key
            self.posts.append((key,form));model=form['model']
            if key in self.keys:
                rid=self.keys[key];assert self.jobs[rid]['form']==form
            else:
                rid=str(uuid.uuid4());self.keys[key]=rid;self.jobs[rid]={'form':form,'model':model,'phase':self.phase}
            if self.lost:self.lost=False;raise httpx.ReadError('lost response',request=r)
            result=self.state(rid)
            if self.bad_id is not None:result['id']=self.bad_id
            return httpx.Response(202,json=result)
        rid=p.split('/')[3];j=self.jobs.get(rid)
        if j is None:return httpx.Response(404)
        if r.method=='DELETE':del self.jobs[rid];return httpx.Response(200,json={'deleted':rid})
        if p.endswith('/cancel'):j['phase']='cancelled';return httpx.Response(200,json=self.state(rid))
        if p.endswith('/result'):body=self.body(j['model']);return httpx.Response(200,content=body,headers={'Content-Length':str(len(body))})
        return httpx.Response(200,json=self.state(rid))
    def body(self,model):return glb_data() if model_info(model)['format']=='glb' else spz_data()
    def state(self,rid):
        j=self.jobs[rid];m=j['model'];fmt=model_info(m)['format'];body=self.body(m);phase=j['phase']
        return {'id':rid,'model':m,'status':phase,'phase':'generating' if phase=='running' else phase,'result':{'kind':'object','format':fmt,'gaussian_count':2 if fmt=='glb' else 3,'files':{'content':{'bytes':len(body),'sha256':hashlib.sha256(body).hexdigest()}}} if phase=='completed' else None}

def setup(tmp_path,monkeypatch):
    remote=Remote();monkeypatch.setattr('server.jobs.GeneratorClient',lambda *a,**kw:GeneratorClient(*a,**kw,transport=httpx.MockTransport(remote)))
    app=create_app(Config(tmp_path,KEY));return app,TestClient(app),remote

def register(c,**extra):return c.post('/v1/services',headers=AUTH,json={'name':'GaussianArt','url':ORIGIN,'api_key':TOKEN,**extra})
def submit(c,sid,model=CIRCLE,name='Circle',**params):return c.post('/v1/jobs',headers=AUTH,data={'name':name,'service_id':sid,'model':model,**params})
def state_db(tmp_path,id):
    with sqlite3.connect(tmp_path/'catalog.sqlite3') as con:return con.execute('SELECT remote_id,remote_policy,remote_accepted,cleanup FROM jobs WHERE id=?',(id,)).fetchone()

def test_one_registration_multiple_models(tmp_path,monkeypatch):
    app,c,remote=setup(tmp_path,monkeypatch);r=register(c);assert r.status_code==201,r.text;sid=r.json()['id']
    assert {m['id'] for m in r.json()['models']}==set(TEXT_MODELS)
    assert len(c.get('/v1/services',headers=AUTH).json()['items'])==1
    assert register(c).status_code==409
    assert register(c,model=FREE).status_code==409
    assert submit(c,sid,'idol',text='hello').status_code==422
    ids=[]
    for m in TEXT_MODELS:
        r=submit(c,sid,m,name=m,**({'text':'鷹合研究室'} if 'circle' in m else {'prompt':'star'}));assert r.status_code==202,r.text;ids.append(r.json()['id'])
    for id in ids:
        app.state.dispatch_once();assert job(c,id)['status']=='completed',job(c,id)
        rid,policy,accepted,_=state_db(tmp_path,id);assert rid!=id and policy=='server' and accepted
        assert c.get('/v1/objects/'+id,headers=AUTH).status_code==200
        assert c.get('/v1/objects/'+rid,headers=AUTH).status_code==404
    app.state.dispatch_once();assert not remote.jobs
    assert [k for k,_ in remote.posts]==ids

def test_lost_response_same_key_and_restart(tmp_path,monkeypatch):
    app,c,remote=setup(tmp_path,monkeypatch);sid=register(c).json()['id'];id=submit(c,sid,text='ABC').json()['id'];remote.lost=True
    app.state.dispatch_once();assert job(c,id)['status']=='running';assert state_db(tmp_path,id)[:3]==(None,'server',0);assert len(remote.jobs)==1
    app=create_app(Config(tmp_path,KEY));c=TestClient(app);app.state.dispatch_once();assert job(c,id)['status']=='completed'
    assert len(remote.posts)==2 and remote.posts[0]==remote.posts[1] and len(remote.jobs)==1
    app.state.dispatch_once();assert not remote.jobs

def test_accepted_restart_cancel_and_cleanup(tmp_path,monkeypatch):
    app,c,remote=setup(tmp_path,monkeypatch);sid=register(c).json()['id'];remote.phase='running';id=submit(c,sid,text='ABC').json()['id'];app.state.dispatch_once();rid=state_db(tmp_path,id)[0]
    app=create_app(Config(tmp_path,KEY));c=TestClient(app);app.state.dispatch_once();assert len(remote.posts)==1
    assert c.post('/v1/jobs/'+id+'/cancel',headers=AUTH).status_code==200
    app.state.dispatch_once();assert remote.jobs[rid]['phase']=='cancelled';app.state.dispatch_once();assert not remote.jobs
    assert ('POST','/v1/jobs/'+rid+'/cancel') in remote.paths and ('DELETE','/v1/jobs/'+rid) in remote.paths
    assert not any('/v1/jobs/'+id in p for _,p in remote.paths)

def test_lost_known_job_not_resubmitted(tmp_path,monkeypatch):
    app,c,remote=setup(tmp_path,monkeypatch);sid=register(c).json()['id'];remote.phase='running';id=submit(c,sid,text='ABC').json()['id'];app.state.dispatch_once();remote.jobs.clear();app.state.dispatch_once();assert job(c,id)['error']=='remote_job_lost';assert len(remote.posts)==1

@pytest.mark.parametrize('bad',['../objects','not-uuid',str(uuid.uuid1())])
def test_bad_remote_id_rejected(tmp_path,monkeypatch,bad):
    app,c,remote=setup(tmp_path,monkeypatch);sid=register(c).json()['id'];id=submit(c,sid,text='ABC').json()['id'];remote.bad_id=bad;app.state.dispatch_once();assert job(c,id)['status']=='failed';assert state_db(tmp_path,id)[0] is None;app.state.dispatch_once();assert c.get('/v1/objects',headers=AUTH).json()['total']==0

def test_auto_refresh_and_model_removal(tmp_path,monkeypatch):
    app,c,remote=setup(tmp_path,monkeypatch);sid=register(c).json()['id'];remote.models=[CIRCLE];remote.llm=False
    r=c.post('/v1/services/'+sid+'/test',headers=AUTH);assert r.status_code==200;assert [m['id'] for m in r.json()['models']]==[CIRCLE]
    assert submit(c,sid,FREE,prompt='x').status_code==422
    assert submit(c,sid,text='ABC',prompt='x').status_code==422
    assert submit(c,sid,text='ABC').status_code==202

def test_legacy_consolidation_preserves_catalogue(tmp_path,monkeypatch):
    app,c,remote=setup(tmp_path,monkeypatch);a=register(c,model=CIRCLE).json()['id'];b=register(c,model=FREE).json()['id']
    id=submit(c,a,text='ABC').json()['id'];assert register(c).status_code==409
    app.state.dispatch_once();app.state.dispatch_once();assert job(c,id)['status']=='completed'
    r=register(c);assert r.status_code==201,r.text;sid=r.json()['id'];assert sid in (a,b)
    assert job(c,id)['service_id']==sid;assert c.get('/v1/objects/'+id,headers=AUTH).status_code==200
    assert len(c.get('/v1/services',headers=AUTH).json()['items'])==1

def test_cancel_uncertain_submission_never_posts_again(tmp_path,monkeypatch):
    app,c,remote=setup(tmp_path,monkeypatch);sid=register(c).json()['id'];id=submit(c,sid,text='ABC').json()['id'];remote.lost=True;app.state.dispatch_once();assert c.post('/v1/jobs/'+id+'/cancel',headers=AUTH).status_code==200
    app.state.dispatch_once();assert len(remote.posts)==1;assert state_db(tmp_path,id)[3]==0
