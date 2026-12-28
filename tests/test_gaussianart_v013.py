"""Server-side v0.1.3 wire-contract and signed publication regressions."""
import copy
import hashlib
from urllib.parse import parse_qs

import httpx
import pytest
from server.generator_protocol import art_schema, CIRCLE_MODELS, TEXT_MODELS, model_info
from server.generator_client import GeneratorClient, ProtocolError
from test_gaussianart import Remote, setup, TOKEN, job
from test_server import AUTH, KEY, glb_data, spz_data, verify

CIRCLE='gaussianart-circle-animated'
TEXT='南無阿弥陀仏'

class Art013(Remote):
    def __init__(self,model=CIRCLE,llm=True,**kwargs):
        fmt=model_info(model)['format'];super().__init__(model,glb_data() if fmt=='glb' else spz_data(),2 if fmt=='glb' else 3,**kwargs)
        self.llm=llm;self.advertise=True;self.extra=None;self.descriptors=None;self.forms=[];self.error=None
    def __call__(self,r):
        assert r.headers['authorization']=='Bearer '+TOKEN
        if r.url.path=='/v1/info':
            info=model_info(self.model);info['parameters']=art_schema(self.model,llm=self.llm)
            if self.extra:self.extra(info)
            models=self.descriptors if self.descriptors is not None else [info] if self.advertise else []
            return httpx.Response(200,json={'api':'gaussiansplat.generator.v1','models':models,'api_key':'not-forwarded'})
        if r.url.path=='/v1/jobs' and r.method=='POST':
            data={k:v[0] for k,v in parse_qs(r.content.decode()).items()};self.id=data['job_id'];self.forms.append(data)
            assert data['model']==self.model and set(data)-{'job_id','model'}<=set(art_schema(self.model,llm=self.llm))
            return httpx.Response(202,json=self.state())
        return super().__call__(r)
    def state(self):
        state=super().state();state['error']=self.error;return state

def submit(c,sid,**data):return c.post('/v1/jobs',headers=AUTH,data={'name':'Circle test','service_id':sid,**data})
def probe(c,sid):return c.post('/v1/services/'+sid+'/test',headers=AUTH,json={}).json()

@pytest.mark.parametrize('model,llm',[(m,llm) for m in sorted(CIRCLE_MODELS) for llm in (True,False)])
def test_circle_signed_roundtrip(tmp_path,monkeypatch,model,llm):
    remote=Art013(model,llm);app,c,sid=setup(tmp_path,monkeypatch,remote)
    assert not c.get('/v1/generators',headers=AUTH).json()['items'][0]['available']
    schema=probe(c,sid);assert schema['available'] and schema['parameters']==art_schema(model,llm=llm)
    data={'text':TEXT,'style':'celestial','center_text':'鷹合研究室','repeat':'3'}
    if llm:data['prompt']='金色にする'
    r=submit(c,sid,**data);assert r.status_code==202,r.text;id=r.json()['id'];app.state.dispatch_once()
    assert job(c,id)['status']=='completed',job(c,id)
    form=remote.forms[0];assert form['quality']=='high' and form['seed']=='42' and form['repeat']=='3' and form['center_text']=='鷹合研究室'
    assert ('prompt' in form)==llm;assert not (tmp_path/'jobs'/id/'input.image').exists()
    detail=c.get('/v1/objects/'+id,headers=AUTH);key=c.get('/v1/signing-key',headers=AUTH).json()['public_key_pem'];m=verify(detail.json(),key)
    assert m['animated']==(m['format']=='glb') and m['files']['content']['sha256']==hashlib.sha256(remote.body).hexdigest()
    assert TEXT not in detail.text and TOKEN not in detail.text
    app.state.dispatch_once();assert remote.deleted

@pytest.mark.parametrize('data',[{}, {'text':' '},{'text':'字'*65},{'text':'a\nb'},{'text':'abc','style':'bad'},
    {'text':'abc','repeat':'0'},{'text':'abc','repeat':'65'},{'text':'abc','seed':'9223372036854775808'},
    {'text':'abc','quality':'bad'},{'text':'abc','prompt':'あ'*2731},{'text':'abc','reasoning_effort':'high'},
    {'text':'abc','api_key':'secret'},{'text':'abc','gaussians':'32768'}, {'text':'abc','model':'idol'}])
def test_reject_invalid_circle(tmp_path,monkeypatch,data):
    app,c,sid=setup(tmp_path,monkeypatch,Art013());r=submit(c,sid,**data);assert r.status_code==422,r.text
    assert c.get('/v1/jobs',headers=AUTH).json()['total']==0
    assert 'secret' not in r.text

def test_duplicate_form_rejected(tmp_path,monkeypatch):
    app,c,sid=setup(tmp_path,monkeypatch,Art013());data=f'name=Dup&service_id={sid}&text=A&text=B'
    r=c.post('/v1/jobs',headers={**AUTH,'Content-Type':'application/x-www-form-urlencoded'},content=data)
    assert r.status_code==422,r.text

@pytest.mark.parametrize('model',['gaussianart-static','gaussianart-animated'])
def test_free_models_with_metadata(tmp_path,monkeypatch,model):
    remote=Art013(model);app,c,sid=setup(tmp_path,monkeypatch,remote)
    assert probe(c,sid)['parameters']==art_schema(model)
    assert submit(c,sid,prompt='a',style='lotus').status_code==422
    r=submit(c,sid,prompt='a');assert r.status_code==202,r.text;app.state.dispatch_once()
    assert job(c,r.json()['id'])['status']=='completed';assert remote.forms[0]['quality']=='standard' and 'seed' not in remote.forms[0]

def test_no_llm_rejection_and_defaults(tmp_path,monkeypatch):
    remote=Art013(llm=False);app,c,sid=setup(tmp_path,monkeypatch,remote);assert 'prompt' not in probe(c,sid)['parameters']
    assert submit(c,sid,text=TEXT,prompt='theme').status_code==422
    r=submit(c,sid,text=TEXT,prompt='',center_text='');assert r.status_code==202,r.text;app.state.dispatch_once()
    assert job(c,r.json()['id'])['status']=='completed';form=remote.forms[0]
    assert form['style']=='lotus' and not {'prompt','center_text','repeat'} & form.keys()

def test_capability_change_before_dispatch(tmp_path,monkeypatch):
    remote=Art013();app,c,sid=setup(tmp_path,monkeypatch,remote);assert probe(c,sid)['available']
    r=submit(c,sid,text=TEXT,prompt='theme');assert r.status_code==202
    remote.llm=False;app.state.dispatch_once()
    assert job(c,r.json()['id'])['error']=='generator_parameters_unavailable';assert not remote.forms
    assert c.get('/v1/objects',headers=AUTH).json()['total']==0

def test_unadvertised_model(tmp_path,monkeypatch):
    remote=Art013();remote.advertise=False;app,c,sid=setup(tmp_path,monkeypatch,remote)
    assert probe(c,sid)['available'] is False
    r=submit(c,sid,text=TEXT);app.state.dispatch_once();assert job(c,r.json()['id'])['status']=='failed';assert not remote.forms

@pytest.mark.parametrize('mutator',[lambda m:m['parameters'].update(reasoning_effort={'type':'string'}),
    lambda m:m['parameters']['quality'].update(default='x'),lambda m:m['parameters']['seed'].update(maximum=True),
    lambda m:m['parameters'].pop('text'),lambda m:m.pop('parameters'),lambda m:m.update(mock=0)])
def test_untrusted_metadata_rejected(tmp_path,monkeypatch,mutator):
    remote=Art013();remote.extra=mutator;app,c,sid=setup(tmp_path,monkeypatch,remote)
    state=probe(c,sid);assert not state['available'] and state['parameters'] is None

def test_discover_filters_and_redacts(tmp_path,monkeypatch):
    remote=Art013();remote.descriptors=[dict(model_info(m),parameters=art_schema(m)) for m in TEXT_MODELS]
    remote.descriptors.append({'id':'custom','api_key':'hidden'})
    app,c,sid=setup(tmp_path,monkeypatch,remote)
    req={'url':'http://127.0.0.1:8103','api_key':TOKEN}
    assert c.post('/v1/services/discover',json=req).status_code==401
    r=c.post('/v1/services/discover',headers=AUTH,json=req);assert r.status_code==200,r.text
    assert {m['id'] for m in r.json()['items']}==set(TEXT_MODELS);assert TOKEN not in r.text and 'not-forwarded' not in r.text
    assert c.post('/v1/services/discover',headers=AUTH,json={**req,'api_key':KEY}).status_code==422
    assert c.post('/v1/services/discover',headers=AUTH,json={**req,'url':'https://example.com/a'}).status_code==422
    remote.descriptors.append(copy.deepcopy(remote.descriptors[0]));assert c.post('/v1/services/discover',headers=AUTH,json=req).status_code==422

def test_circle_restart_and_cancel(tmp_path,monkeypatch):
    from server.config import Config
    from server.main import create_app
    from fastapi.testclient import TestClient
    remote=Art013(status='running');app,c,sid=setup(tmp_path,monkeypatch,remote)
    r=submit(c,sid,text=TEXT);id=r.json()['id'];app.state.dispatch_once();assert job(c,id)['status']=='running'
    app=create_app(Config(tmp_path,KEY));c=TestClient(app);app.state.dispatch_once();assert len(remote.forms)==1
    assert c.post('/v1/jobs/'+id+'/cancel',headers=AUTH,json={}).status_code==200
    app.state.dispatch_once();assert remote.cancelled
    app.state.dispatch_once();assert remote.deleted and c.get('/v1/objects',headers=AUTH).json()['total']==0

@pytest.mark.parametrize('reason,expected',[('llm_failed','remote_llm_failed'),('arbitrary secret from provider','remote_failed')])
def test_error_codes_redacted(tmp_path,monkeypatch,reason,expected):
    remote=Art013(status='failed');remote.error=reason;app,c,sid=setup(tmp_path,monkeypatch,remote)
    r=submit(c,sid,text=TEXT);app.state.dispatch_once();j=job(c,r.json()['id']);assert j['error']==expected
    assert 'secret' not in str(j)
