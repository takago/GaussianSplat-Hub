"""External AI contract, durable pipelines, private data and safe migration."""
import base64,json,sqlite3,threading,tarfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest,httpx
from fastapi.testclient import TestClient
from server.main import create_app
from server.config import Config
from server.ai_services import AIClient, AIError, IDOL_REFINEMENT
from server.ai_schema import upgrade, normalized_db_hash
from test_server import KEY, AUTH, spz_data, verify
from test_jobs import new_service, png, job, wait_for, live_process, cancel, GEN
from hub_mcp.client import HubClient, HubError, Settings
SECRET='external-private-key'
ID='00000000-0000-4000-8000-000000000001'

def register(c,kind='image',url='http://127.0.0.1:9000/v1',size='40x30',**kw):
    return c.post('/v1/ai-services',headers=AUTH,json={'name':'test '+kind,'kind':kind,'base_url':url,'model':'example-model','api_key':SECRET,'allow_http':True,'size':size,**kw})

def assign(c,role,id):return c.post('/v1/ai-roles/'+role,headers=AUTH,json={'service_id':id})
def submit(c,sid,**kw):return c.post('/v1/jobs',headers=AUTH,data={'name':'Ramen','service_id':sid,'source_prompt':'ラーメン',**kw})
@pytest.fixture
def core(tmp_path):
    cfg=Config(tmp_path/'data',KEY,enable_mock=True);app=create_app(cfg);return cfg,app,TestClient(app)

def test_registry_auth_and_assignments(core):
    _,_,c=core;assert c.get('/v1/ai-services').status_code==401
    r=register(c);assert r.status_code==201,r.text;s=r.json();assert s['has_api_key'] and SECRET not in r.text
    assert assign(c,'scene_image',s['id']).status_code==422
    assert assign(c,'object_image',s['id']).status_code==200
    assert c.get('/v1/ai-services',headers=AUTH).json()['roles']['object_image']==s['id']
    assert SECRET not in c.get('/v1/ai-services',headers=AUTH).text
    assert c.delete('/v1/ai-services/'+s['id'],headers=AUTH).status_code==409
    assert assign(c,'object_image',None).status_code==200
    assert c.delete('/v1/ai-services/'+s['id'],headers=AUTH).status_code==200

@pytest.mark.parametrize('kwargs',[{'url':'https://u:p@x/v1'},{'url':'https://x/v1?secret=x'},{'url':'http://x/v1','allow_http':False},{'api_key':KEY},{'size':'10000x10000'},{'kind':'panorama','size':'40x30'}])
def test_invalid_registration(core,kwargs):
    _,_,c=core;assert register(c,**kwargs).status_code==422

def test_missing_configuration_and_exclusive_input(core):
    _,_,c=core;sid=new_service(c).json()['id'];assert submit(c,sid).status_code==503
    assert c.post('/v1/jobs',headers=AUTH,data={'name':'x','service_id':sid,'source_prompt':'x'},files={'image':('input.png',png(),'image/png')}).status_code==422
    assign(c,'object_image',register(c).json()['id']);assert submit(c,sid,refine_prompt='true').status_code==503
    assert submit(c,sid,source_prompt=' ').status_code==422

def mock_client(monkeypatch,handler):monkeypatch.setattr('server.jobs.AIClient',lambda row:AIClient(row,httpx.MockTransport(handler)))
def img_response(size=(40,30)):return httpx.Response(200,json={'data':[{'b64_json':base64.b64encode(png(size)).decode()}]})

def test_image_stage_durable_no_dispatch_until_ready(core,monkeypatch):
    cfg,app,c=core;sid=new_service(c).json()['id'];ai=register(c).json()['id'];assign(c,'object_image',ai);jid=submit(c,sid).json()['id'];calls=[]
    def handler(req):
        calls.append(req.url.path);assert req.headers['authorization']=='Bearer '+SECRET
        assert json.loads(req.content)=={'model':'example-model','prompt':'ラーメン','size':'40x30','n':1};return img_response()
    mock_client(monkeypatch,handler);monkeypatch.setattr('server.jobs.GeneratorClient',lambda *a,**kw:pytest.fail('remote called before image'))
    app.state.dispatch_once();assert job(c,jid)['status']=='queued';app.state.prepare_image_once();app.state.prepare_image_once();assert calls==['/v1/images/generations']
    assert (cfg.root/'jobs'/jid/'input.image').read_bytes()==png();assert c.get('/v1/jobs/'+jid+'/input-image',headers=AUTH).content==png()
    assert c.get('/v1/jobs/'+jid+'/input-image').status_code==401;assert job(c,jid)['source']['image_ready']
    assert assign(c,'object_image',None).status_code==200;assert c.delete('/v1/ai-services/'+ai,headers=AUTH).status_code==409

@pytest.mark.parametrize('prompt', [
    'デフォルメされた猫耳キャラクター', '長身のアニメキャラクター',
    '女性の胸像', 'リアルな全身の立ち姿', '木製の椅子',
])
def test_idol_refinement_contract_preserves_user_input(prompt):
    # This tests instructions and transport, not a real model's compliance.
    calls=[]
    row={'base_url':'https://example.test/v1','allow_http':False,'timeout_seconds':5,
         'api_key':SECRET,'model':'x','reasoning_effort':'low'}
    def handler(req):
        body=json.loads(req.content);calls.append(body)
        return httpx.Response(200,json={'choices':[{'message':{'content':'Refined object prompt'}}]})
    with AIClient(row,httpx.MockTransport(handler)) as client:
        assert client.refine(prompt,False)=='Refined object prompt'
    assert len(calls)==1 and calls[0]['reasoning_effort']=='low'
    assert calls[0]['messages']==[{'role':'system','content':IDOL_REFINEMENT}, {'role':'user','content':prompt}]
    for term in ('1024x1024','2-3-head-tall','compact seated','upper-chest bust',
                 'PVC figure','Explicit user choices','three-quarter view','no unintended cropping'):
        assert term in IDOL_REFINEMENT


def test_panorama_refinement_contract_unchanged():
    calls=[]
    row={'base_url':'https://example.test/v1','allow_http':False,'timeout_seconds':5,'api_key':SECRET,'model':'x'}
    def handler(req):
        calls.append(json.loads(req.content))
        return httpx.Response(200,json={'choices':[{'message':{'content':'Refined panorama'}}]})
    with AIClient(row,httpx.MockTransport(handler)) as client:
        assert client.refine('海辺の風景',True)=='Refined panorama'
    assert calls[0]['messages']==[
        {'role':'system','content':'Rewrite the user description into one concise image generation prompt. Preserve the subject and style. Specify a seamless 360x180 degree equirectangular panorama, including zenith and nadir. Return only the prompt, no commentary.'},
        {'role':'user','content':'海辺の風景'}]


def test_object_refinement_pipeline_persists_prompt_and_uses_it_once(core,monkeypatch):
    cfg,app,c=core;sid=new_service(c).json()['id']
    assert assign(c,'object_image',register(c).json()['id']).status_code==200
    assert assign(c,'hub_llm',register(c,'llm').json()['id']).status_code==200
    source='全身の座ったアニメキャラクター'
    response=c.post('/v1/jobs',headers=AUTH,data={'name':'Refined figure','service_id':sid,'source_prompt':source,'refine_prompt':'true'})
    assert response.status_code==202,response.text
    jid=response.json()['id'];calls=[];refined='A single compact seated anime PVC figure.'
    def handler(req):
        calls.append(req.url.path);body=json.loads(req.content)
        if req.url.path=='/v1/chat/completions':
            assert body['messages']==[{'role':'system','content':IDOL_REFINEMENT},{'role':'user','content':source}]
            return httpx.Response(200,json={'choices':[{'message':{'content':refined}}]})
        assert req.url.path=='/v1/images/generations' and body['prompt']==refined
        return img_response()
    mock_client(monkeypatch,handler)
    app.state.prepare_image_once();app.state.prepare_image_once()
    assert calls==['/v1/chat/completions','/v1/images/generations']
    j=job(c,jid);assert j['source']['prompt']==source and j['source']['image_prompt']==refined
    assert j['source']['image_ready'] and (cfg.root/'jobs'/jid/'input.image').read_bytes()==png()


@pytest.mark.parametrize('model,role,kind,size',[('mock','object_image','image',(40,30)),('mock-scene','scene_image','panorama',(80,40))])
@pytest.mark.parametrize('assigned_llm,refine,expected',[(False,None,False),(False,'false',False),(False,'true',None),(True,None,True),(True,'true',True),(True,'false',False)])
def test_refinement_default_and_explicit_override(core,monkeypatch,model,role,kind,size,assigned_llm,refine,expected):
    _,app,c=core;sid=new_service(c,model=model).json()['id']
    assign(c,role,register(c,kind,size=f'{size[0]}x{size[1]}').json()['id'])
    llm_id=register(c,'llm').json()['id'] if assigned_llm else None
    if llm_id:assert assign(c,'hub_llm',llm_id).status_code==200
    kwargs={} if refine is None else {'refine_prompt':refine}
    r=submit(c,sid,**kwargs)
    if expected is None:
        assert r.status_code==503;return
    assert r.status_code==202,r.text
    jid=r.json()['id'];calls=[]
    assert r.json()['source']['llm_service_id']==(llm_id if expected else None)
    def handler(req):
        body=json.loads(req.content);calls.append((req.url.path,body))
        if req.url.path.endswith('/chat/completions'):
            assert body['messages'][1]['content']=='ラーメン'
            instruction=body['messages'][0]['content']
            assert ('360x180' in instruction)==(kind=='panorama')
            return httpx.Response(200,json={'choices':[{'message':{'content':'Refined prompt'}}]})
        assert body['prompt']==('Refined prompt' if expected else 'ラーメン')
        return img_response(size)
    mock_client(monkeypatch,handler);app.state.prepare_image_once();app.state.prepare_image_once()
    assert [p for p,_ in calls]==(['/v1/chat/completions'] if expected else [])+['/v1/images/generations']
    assert job(c,jid)['source']['image_prompt']==('Refined prompt' if expected else 'ラーメン')

def test_default_refinement_llm_failure_never_falls_back(core,monkeypatch):
    _,app,c=core;sid=new_service(c).json()['id']
    assert assign(c,'object_image',register(c).json()['id']).status_code==200
    assert assign(c,'hub_llm',register(c,'llm').json()['id']).status_code==200
    jid=submit(c,sid).json()['id'];calls=[]
    def handler(req):
        calls.append(req.url.path);return httpx.Response(500,text=SECRET)
    mock_client(monkeypatch,handler);app.state.prepare_image_once();app.state.prepare_image_once()
    assert calls==['/v1/chat/completions']
    assert job(c,jid)['status']=='failed' and job(c,jid)['error']=='external_http_error'

@pytest.mark.parametrize('refine,field',[(None,None),(True,b'refine_prompt=true'),(False,b'refine_prompt=false')])
def test_mcp_refinement_preserves_optional_field(refine,field):
    def handler(req):
        assert (b'refine_prompt=' not in req.content) if field is None else (field in req.content)
        return httpx.Response(202,json={'id':ID})
    c=HubClient(Settings('http://localhost',KEY,enable_generation=True),httpx.MockTransport(handler))
    assert c.submit_pipeline(ID,'idol','x','x',refine)['id']==ID

def test_cancel_during_external_request_never_resurrects_job(core,monkeypatch):
    cfg,app,c=core;sid=new_service(c).json()['id'];assign(c,'object_image',register(c).json()['id']);jid=submit(c,sid).json()['id']
    def handler(req):
        assert cancel(c,jid).json()['status']=='cancelled';assert c.delete('/v1/jobs/'+jid,headers=AUTH).status_code==200;return img_response()
    mock_client(monkeypatch,handler);app.state.prepare_image_once();assert not (cfg.root/'jobs'/jid).exists()

def test_interrupted_request_not_retried(core):
    cfg,_,c=core;sid=new_service(c).json()['id'];assign(c,'object_image',register(c).json()['id']);jid=submit(c,sid).json()['id']
    with sqlite3.connect(cfg.root/'catalog.sqlite3') as db:db.execute("update jobs set ai_state='working',phase='image_generating' where id=?",(jid,))
    assert job(TestClient(create_app(cfg)),jid)['error']=='image_submission_uncertain'

def test_external_error_sanitized_and_no_retry(core,monkeypatch):
    _,app,c=core;sid=new_service(c).json()['id'];assign(c,'object_image',register(c).json()['id']);jid=submit(c,sid).json()['id'];calls=[]
    def handler(req):calls.append(req);return httpx.Response(500,text=SECRET)
    mock_client(monkeypatch,handler);app.state.prepare_image_once();app.state.prepare_image_once()
    j=job(c,jid);assert j['status']=='failed' and j['error']=='external_http_error' and len(calls)==1 and SECRET not in str(j)

@pytest.mark.parametrize('dest,success',[('https://example.test/files/input.png?token=opaque',True),('https://other.test/input.png',False),('http://example.test/input.png',False),('https://u@example.test/input.png',False)])
def test_url_response_same_origin_only_and_no_bearer(dest,success):
    row={'base_url':'https://example.test/v1','allow_http':False,'timeout_seconds':5,'api_key':SECRET,'model':'x','size':'40x30','response_format':'url'};calls=[]
    def handler(req):
        calls.append(req)
        if req.method=='POST':return httpx.Response(200,json={'data':[{'url':dest}]})
        assert 'authorization' not in req.headers;return httpx.Response(200,content=png())
    with AIClient(row,httpx.MockTransport(handler)) as client:
        if success:assert client.image('x')==png()
        else:
            with pytest.raises(AIError):client.image('x')
    assert len(calls)==(2 if success else 1)

def test_panorama_output_mismatch_fails(core,monkeypatch):
    _,app,c=core;sid=new_service(c,model='mock-scene').json()['id'];assign(c,'scene_image',register(c,'panorama',size='80x40').json()['id']);jid=submit(c,sid).json()['id']
    mock_client(monkeypatch,lambda req:img_response((40,40)));app.state.prepare_image_once();assert job(c,jid)['status']=='failed'

@contextmanager
def external_http(size):
    calls=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_GET(self):self.respond({'data':[{'id':'example-model'}]})
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));calls.append((self.path,body))
            if self.path=='/v1/chat/completions':self.respond({'choices':[{'message':{'content':'Refined test prompt'}}]})
            elif self.path=='/v1/images/generations':self.respond({'data':[{'b64_json':base64.b64encode(png(size)).decode()}]})
            else:self.send_error(404)
        def respond(self,data):
            raw=json.dumps(data).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    with ThreadingHTTPServer(('127.0.0.1',0),Handler) as http:
        thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
        try:yield f'http://127.0.0.1:{http.server_port}/v1',calls
        finally:http.shutdown();thread.join(5)

@pytest.mark.parametrize('model,role,kind,size,refine',[('mock','object_image','image',(40,30),False),('mock-scene','scene_image','panorama',(80,40),True)])
def test_real_http_pipeline(tmp_path,model,role,kind,size,refine):
    fixture=tmp_path/'fixture.spz';fixture.write_bytes(spz_data(n=25))
    with external_http(size) as (base,calls),live_process(tmp_path/'gpu',model,fixture) as (url,g),live_process(tmp_path/'hub','core') as (_,c):
        sid=new_service(c,url,model).json()['id'];s=register(c,kind,url=base,size=f'{size[0]}x{size[1]}');assert s.status_code==201,s.text;aid=s.json()['id']
        assert c.post('/v1/ai-services/'+aid+'/test',headers=AUTH,json={}).json()['model_listed'];assert assign(c,role,aid).status_code==200
        if refine:assert assign(c,'hub_llm',register(c,'llm',url=base).json()['id']).status_code==200
        r=submit(c,sid,refine_prompt=str(refine).lower());assert r.status_code==202,r.text;jid=r.json()['id']
        def finished():
            j=job(c,jid);assert j['status']!='failed',j;return j if j['status']=='completed' else None
        j=wait_for(finished,timeout=20);assert j['source']['image_ready'];assert j['result']['kind']==('scene' if role=='scene_image' else 'object')
        assert calls[-1][0]=='/v1/images/generations' and calls[-1][1]['prompt']==('Refined test prompt' if refine else 'ラーメン')
        if refine:assert calls[0][0]=='/v1/chat/completions'
        kind=j['result']['kind']+'s';e=c.get('/v1/'+kind+'/'+jid,headers=AUTH).json();verify(e)
        assert c.get('/v1/'+kind+'/'+jid+'/content',headers=AUTH).content==fixture.read_bytes();assert c.get('/v1/jobs/'+jid+'/input-image',headers=AUTH).content==png(size)
        wait_for(lambda:g.get('/v1/jobs/'+jid,headers=GEN).status_code==404)

def test_schema_upgrade_fingerprint_and_backup(tmp_path):
    from tools.deploy_backup import same_catalogue
    root=tmp_path/'data';root.mkdir();db=root/'catalog.sqlite3'
    with sqlite3.connect(db) as c:
        c.execute('CREATE TABLE jobs (id TEXT PRIMARY KEY)');c.execute("INSERT INTO jobs VALUES ('old')");c.execute('CREATE TABLE contents(id,manifest,jws)');c.commit();before=normalized_db_hash(c)
    def archive(name):
        dest=tmp_path/name
        with tarfile.open(dest,'w:gz') as t:t.add(root,arcname='.')
        return dest
    old=archive('old.tar.gz')
    with sqlite3.connect(db) as c:upgrade(c);assert before==normalized_db_hash(c)
    assert same_catalogue(old,archive('new.tar.gz'))
    with sqlite3.connect(db) as c:c.execute("INSERT INTO ai_roles VALUES ('hub_llm','x')")
    assert not same_catalogue(old,archive('changed.tar.gz'))

def test_mcp_pipeline_uses_rest_only_and_write_gate():
    def handler(req):
        if req.method=='GET':return httpx.Response(200,json={'roles':{'object_image':ID,'scene_image':None,'hub_llm':ID},'items':[{'api_key':SECRET}]})
        assert req.url.path=='/v1/jobs' and b'source_prompt=' in req.content and b'model=idol' in req.content;return httpx.Response(202,json={'id':ID})
    c=HubClient(Settings('http://localhost',KEY,enable_generation=False),httpx.MockTransport(handler));assert c.pipeline_capabilities()=={'text_to_object':True,'text_to_scene':False,'prompt_refinement':True}
    with pytest.raises(HubError):c.submit_pipeline(ID,'idol','x','x')
    assert HubClient(Settings('http://localhost',KEY,enable_generation=True),httpx.MockTransport(handler)).submit_pipeline(ID,'idol','x','x')['id']==ID

@pytest.mark.parametrize('effort',['auto','none','low','medium','high'])
def test_effort_and_connection_probe(core,monkeypatch,effort):
    _,_,c=core;calls=[]
    def handler(req):
        calls.append(req)
        assert req.headers['authorization']=='Bearer '+SECRET
        if req.method=='GET':return httpx.Response(200,json={'data':[{'id':'example-model'}]})
        body=json.loads(req.content)
        assert body['model']=='example-model' and body['stream'] is False
        assert ('reasoning_effort' not in body) if effort=='auto' else body['reasoning_effort']==effort
        return httpx.Response(200,json={'choices':[{'message':{'content':'OK'}}]})
    monkeypatch.setattr('server.ai_services.AIClient',lambda row:AIClient(row,httpx.MockTransport(handler)))
    draft={'name':'draft','kind':'llm','base_url':'https://example.test/v1','model':'example-model','api_key':SECRET,'reasoning_effort':effort}
    assert c.post('/v1/ai-services/test?mode=inference',json=draft).status_code==401
    r=c.post('/v1/ai-services/test?mode=inference',headers=AUTH,json=draft)
    assert r.status_code==200,r.text;assert r.json()['status']=='ok' and r.json()['elapsed_ms']>=0
    assert c.get('/v1/ai-services',headers=AUTH).json()['items']==[]
    s=register(c,'llm',reasoning_effort=effort).json();assert s['reasoning_effort']==effort
    path='/v1/ai-services/'+s['id']
    assert c.post(path+'/test',headers=AUTH,json={}).json()['model_listed']
    assert c.post(path+'/test?mode=inference',headers=AUTH,json={}).json()['status']=='ok'
    assert [r.method for r in calls]==['POST','GET','POST']
    assert c.post(path+'/effort',headers=AUTH,json={'reasoning_effort':'low'}).json()['reasoning_effort']=='low'
    assert c.post(path+'/effort',headers=AUTH,json={'reasoning_effort':'unsupported'}).status_code==422
    assert SECRET not in c.get('/v1/ai-services',headers=AUTH).text


def test_image_probe_and_sanitized_error(core,monkeypatch):
    _,_,c=core;aid=register(c).json()['id'];path='/v1/ai-services/'+aid
    assert register(c,reasoning_effort='high').status_code==422
    assert c.post(path+'/effort',headers=AUTH,json={'reasoning_effort':'high'}).status_code==422
    monkeypatch.setattr('server.ai_services.AIClient',lambda row:AIClient(row,httpx.MockTransport(lambda req:img_response())))
    assert c.post(path+'/test?mode=inference',headers=AUTH,json={}).json()['status']=='ok'
    monkeypatch.setattr('server.ai_services.AIClient',lambda row:AIClient(row,httpx.MockTransport(lambda req:img_response((80,40)))))
    assert c.post(path+'/test?mode=inference',headers=AUTH,json={}).status_code==502
    monkeypatch.setattr('server.ai_services.AIClient',lambda row:AIClient(row,httpx.MockTransport(lambda req:httpx.Response(401,text=SECRET))))
    r=c.post(path+'/test?mode=inference',headers=AUTH,json={});assert r.status_code==502 and 'upstream HTTP 401' in r.text and SECRET not in r.text


def test_effort_migration_keeps_existing_registration_and_detects_edit(tmp_path):
    with sqlite3.connect(tmp_path/'db.sqlite3') as db:
        db.execute('CREATE TABLE jobs (id TEXT PRIMARY KEY)')
        db.execute('''CREATE TABLE ai_services (id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, base_url TEXT NOT NULL,
          model TEXT NOT NULL, api_key TEXT NOT NULL, allow_http INTEGER NOT NULL, timeout_seconds INTEGER NOT NULL, size TEXT NOT NULL, response_format TEXT NOT NULL)''')
        db.execute('INSERT INTO ai_services VALUES (?,?,?,?,?,?,?,?,?,?)',(ID,'LLM','llm','https://example.test/v1','model',SECRET,0,180,'1024x1024','auto'))
        db.commit();old=normalized_db_hash(db);upgrade(db)
        assert old==normalized_db_hash(db)
        assert db.execute('SELECT api_key,reasoning_effort FROM ai_services').fetchone()==(SECRET,'auto')
        db.execute("UPDATE ai_services SET reasoning_effort='high'");db.commit();assert old!=normalized_db_hash(db)


def test_effort_edit_blocked_for_queued_job(core):
    _,_,c=core;sid=new_service(c).json()['id'];aid=register(c,'llm').json()['id'];assign(c,'hub_llm',aid);assign(c,'object_image',register(c).json()['id']);assert submit(c,sid,refine_prompt='true').status_code==202
    assert c.post('/v1/ai-services/'+aid+'/effort',headers=AUTH,json={'reasoning_effort':'high'}).status_code==409


def test_edit_registry_retains_identity_key_and_role(core,monkeypatch):
    _,_,c=core
    s=register(c,'llm',url='https://example.test/v1').json();aid=s['id'];path='/v1/ai-services/'+aid
    assert s['verify_tls'] is True
    assert assign(c,'hub_llm',aid).status_code==200
    draft={'name':'edited','kind':'llm','base_url':s['base_url'],'model':'other-model','reasoning_effort':'high'}
    assert c.post(path+'/settings',json=draft).status_code==401
    def handler(req):
        assert req.headers['authorization']=='Bearer '+SECRET
        return httpx.Response(200,json={'data':[{'id':'other-model'}]})
    monkeypatch.setattr('server.ai_services.AIClient',lambda row:AIClient(row,httpx.MockTransport(handler)))
    assert c.post(path+'/settings/test',headers=AUTH,json=draft).json()['model_listed']
    assert c.get('/v1/ai-services',headers=AUTH).json()['items'][0]['name']==s['name']
    r=c.post(path+'/settings',headers=AUTH,json=draft);assert r.status_code==200,r.text
    assert r.json()['id']==aid and r.json()['name']=='edited' and r.json()['has_api_key'] and SECRET not in r.text
    assert c.get('/v1/ai-services',headers=AUTH).json()['roles']['hub_llm']==aid
    assert c.post(path+'/settings',headers=AUTH,json=draft|{'kind':'image'}).status_code==422
    assert c.post(path+'/settings',headers=AUTH,json=draft|{'base_url':'https://other.test/v1'}).status_code==422
    assert c.post(path+'/settings',headers=AUTH,json=draft|{'verify_tls':False}).status_code==422
    r=c.post(path+'/settings',headers=AUTH,json=draft|{'verify_tls':False,'api_key':SECRET});assert r.status_code==200 and r.json()['verify_tls'] is False
    r=c.post(path+'/settings',headers=AUTH,json=draft|{'api_key':''});assert r.status_code==200 and not r.json()['has_api_key']


def test_edit_ai_busy_and_tls_migration(core):
    cfg,_,c=core;sid=new_service(c).json()['id'];aid=register(c).json()['id'];assign(c,'object_image',aid);jid=submit(c,sid).json()['id']
    draft={'name':'edited','kind':'image','base_url':'http://127.0.0.1:9000/v1','model':'example-model','allow_http':True,'size':'40x30'}
    assert c.post('/v1/ai-services/'+aid+'/settings',headers=AUTH,json=draft).status_code==409
    cancel(c,jid)
    assert c.post('/v1/ai-services/'+aid+'/settings',headers=AUTH,json=draft).status_code==200
    with sqlite3.connect(cfg.root/'catalog.sqlite3') as db:
        db.execute('ALTER TABLE ai_services DROP COLUMN verify_tls');db.commit();before=normalized_db_hash(db)
        upgrade(db);assert before==normalized_db_hash(db)
        assert db.execute('SELECT verify_tls,api_key FROM ai_services').fetchone()==(1,SECRET)
        db.execute('UPDATE ai_services SET verify_tls=0');db.commit();assert before!=normalized_db_hash(db)


@pytest.mark.parametrize('error,code',[
    (__import__('ssl').SSLCertVerificationError(1,'private'), 'external_tls_certificate_failed'),
    (__import__('ssl').SSLError(1,'private'), 'external_tls_failed'),
    (__import__('socket').gaierror(-2,'private'), 'external_dns_failed'),
    (ConnectionRefusedError(111,'private'), 'external_connection_refused'),
])
def test_probe_diagnostic_chain(error,code):
    def handler(req):raise httpx.ConnectError('private',request=req) from error
    row={'base_url':'https://example.test/v1','allow_http':False,'timeout_seconds':5,'api_key':SECRET,'model':'x'}
    with AIClient(row,httpx.MockTransport(handler)) as client:
        with pytest.raises(AIError,match='^'+code+'$'):client.models()


def test_real_https_certificate_opt_in(tmp_path):
    import ssl,subprocess,shutil
    if not shutil.which('openssl'):pytest.skip('openssl executable missing')
    cert=tmp_path/'cert.pem';key=tmp_path/'key.pem'
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost','-keyout',str(key),'-out',str(cert)],check=True,capture_output=True)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_GET(self):
            assert self.headers['Authorization']=='Bearer '+SECRET
            data=b'{"data":[{"id":"x"}]}'
            self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    with ThreadingHTTPServer(('127.0.0.1',0),Handler) as srv:
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key);srv.socket=ctx.wrap_socket(srv.socket,server_side=True)
        thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
        row={'base_url':f'https://localhost:{srv.server_port}/v1','allow_http':False,'timeout_seconds':5,'api_key':SECRET,'model':'x'}
        try:
            with AIClient(row) as client:
                with pytest.raises(AIError,match='external_tls_certificate_failed'):client.models()
            with AIClient(row|{'verify_tls':False}) as client:assert client.models()
        finally:srv.shutdown();thread.join(5)


def test_playground_chat_no_persistence(core,monkeypatch):
    cfg,_,c=core;calls=[]
    def handler(req):
        calls.append(req);assert req.url.path=='/v1/chat/completions'
        assert req.headers['authorization']=='Bearer '+SECRET
        assert json.loads(req.content)=={'model':'example-model','messages':[{'role':'user','content':'こんにちは'}],'stream':False,'reasoning_effort':'medium'}
        return httpx.Response(200,json={'choices':[{'message':{'content':'<script>not HTML</script>'}}]})
    monkeypatch.setattr('server.ai_services.AIClient',lambda row:AIClient(row,httpx.MockTransport(handler)))
    sid=register(c,'llm',reasoning_effort='medium').json()['id'];path=f'/v1/ai-services/{sid}/playground/chat';data={'prompt':'こんにちは'}
    assert c.post(path,json=data).status_code==401
    for prompt in (' ','\x00','あ'*2731):assert c.post(path,headers=AUTH,json={'prompt':prompt}).status_code==422
    assert not calls
    r=c.post(path,headers=AUTH,json=data);assert r.status_code==200,r.text
    assert r.json()['text']=='<script>not HTML</script>' and r.json()['reasoning_effort']=='medium' and r.headers['cache-control']=='no-store';assert SECRET not in r.text
    assert len(calls)==1
    assert c.get('/v1/jobs',headers=AUTH).json()['total']==0
    assert c.get('/v1/objects',headers=AUTH).json()['total']==0


@pytest.mark.parametrize('kind,size,actual,code',[('image',(40,30),(40,30),200),('panorama',(80,40),(80,40),200),('image',(40,30),(41,30),502),('panorama',(80,40),(40,40),502)])
def test_playground_image_no_persistence(core,monkeypatch,kind,size,actual,code):
    _,_,c=core;calls=[]
    def handler(req):
        calls.append(req);assert req.url.path=='/v1/images/generations';assert json.loads(req.content)['prompt']=='red sphere';return img_response(actual)
    monkeypatch.setattr('server.ai_services.AIClient',lambda row:AIClient(row,httpx.MockTransport(handler)))
    sid=register(c,kind,size=f'{size[0]}x{size[1]}').json()['id'];path=f'/v1/ai-services/{sid}/playground/image'
    assert c.post(path,headers=AUTH,json={'prompt':' '}).status_code==422
    assert c.post(path.replace('/image','/chat'),headers=AUTH,json={'prompt':'red sphere'}).status_code==422
    r=c.post(path,headers=AUTH,json={'prompt':'red sphere'});assert r.status_code==code,r.text if code!=200 else ''
    if code==200:
        assert r.content==png(actual) and r.headers['content-type']=='image/png' and r.headers['cache-control']=='no-store' and int(r.headers['x-elapsed-ms'])>=0
    assert len(calls)==1
    assert c.get('/v1/jobs',headers=AUTH).json()['total']==0
    assert c.get('/v1/objects',headers=AUTH).json()['total']==0
    assert c.get('/v1/scenes',headers=AUTH).json()['total']==0


def test_playground_upstream_error_is_sanitized(core,monkeypatch):
    _,_,c=core;sid=register(c,'llm').json()['id']
    monkeypatch.setattr('server.ai_services.AIClient',lambda row:AIClient(row,httpx.MockTransport(lambda req:httpx.Response(401,text=SECRET))))
    r=c.post(f'/v1/ai-services/{sid}/playground/chat',headers=AUTH,json={'prompt':'hello'});assert r.status_code==502 and 'upstream HTTP 401' in r.text and SECRET not in r.text


def test_tls_trust_failure_is_sanitized_and_releases_probe_slot(core, monkeypatch):
    import ssl
    _, _, c = core
    sid = register(c, 'llm', url='https://example.test/v1').json()['id']
    path = '/v1/ai-services/' + sid
    def fail(*args,**kwargs):
        raise OSError('private CA path ' + SECRET)
    with monkeypatch.context() as m:
        m.setattr(ssl, 'create_default_context', fail)
        for suffix, body in [('/test', {}), ('/playground/chat', {'prompt': 'hello'})]:
            result = c.post(path + suffix, headers=AUTH, json=body)
            assert result.status_code == 502
            assert 'external_tls_trust_failed' in result.text and SECRET not in result.text
    monkeypatch.setattr('server.ai_services.AIClient', lambda row: AIClient(row, httpx.MockTransport(
        lambda req: httpx.Response(200, json={'data': [{'id': 'example-model'}]}))))
    assert c.post(path + '/test', headers=AUTH, json={}).json()['model_listed']


@pytest.mark.parametrize('kind,size,actual', [('image','40x30',(41,30)), ('panorama','80x40',(40,40))])
def test_probe_and_job_both_reject_invalid_provider_image(core, monkeypatch, kind, size, actual):
    _, app, c = core
    sid = new_service(c, model='mock-scene' if kind == 'panorama' else 'mock').json()['id']
    aid = register(c, kind, size=size).json()['id']
    assert assign(c, 'scene_image' if kind == 'panorama' else 'object_image', aid).status_code == 200
    mock_client(monkeypatch, lambda req: img_response(actual))
    monkeypatch.setattr('server.ai_services.AIClient', lambda row: AIClient(row, httpx.MockTransport(lambda req: img_response(actual))))
    assert c.post(f'/v1/ai-services/{aid}/playground/image', headers=AUTH, json={'prompt':'test'}).status_code == 502
    jid = submit(c, sid).json()['id']
    app.state.prepare_image_once()
    assert job(c, jid)['status'] == 'failed'


def test_signature_column_migration_fingerprint_and_rollback(tmp_path):
    from server.ai_schema import remove_legacy_signature_column
    from tools.deploy_backup import same_catalogue
    root=tmp_path/'data';root.mkdir();db=root/'catalog.sqlite3'
    with sqlite3.connect(db) as c:
        c.execute('CREATE TABLE jobs (id TEXT PRIMARY KEY)')
        c.execute('CREATE TABLE contents (id TEXT PRIMARY KEY, manifest TEXT NOT NULL, jws TEXT)')
        upgrade(c)
        before=normalized_db_hash(c,normalize_unsigned_legacy=True)
    def archive(name):
        dest=tmp_path/name
        with tarfile.open(dest,'w:gz') as t:t.add(root,arcname='.')
        return dest
    old=archive('old.tar.gz')
    with sqlite3.connect(db) as c:
        remove_legacy_signature_column(c)
        assert normalized_db_hash(c,normalize_unsigned_legacy=True)==before
        assert 'jws' not in {r[1] for r in c.execute('PRAGMA table_info(contents)')}
    assert not same_catalogue(old,archive('new.tar.gz'))
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO ai_roles VALUES ('hub_llm','x')")
        with pytest.raises(ValueError, match="active transaction"):
            normalized_db_hash(c,normalize_unsigned_legacy=True)
        c.commit()
        assert normalized_db_hash(c,normalize_unsigned_legacy=True)!=before
