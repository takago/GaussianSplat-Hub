"""v0.7.2 registry persistence, failure recovery and wire compatibility (CPU)."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import threading
import time
import httpx
from fastapi.testclient import TestClient
from server.config import Config
from server.main import create_app
from server.generator_client import GeneratorClient
from test_server import KEY, AUTH
from test_jobs import submit, cancel, new_service
from test_content_edit import upload
from test_gaussianart_v015 import Remote, CIRCLE, FREE, TOKEN, register, submit as art_submit


def setup(tmp_path, monkeypatch):
    remote=Remote()
    state={'failure':None,'calls':0,'gate':None}
    def transport(req):
        if req.url.path=='/v1/info':
            state['calls']+=1
            if state['gate'] is not None:state['gate']()
            if state['failure']=='offline':raise httpx.ConnectError('private upstream detail',request=req)
            if state['failure']=='auth':return httpx.Response(401,json={'secret':TOKEN})
            if state['failure']=='invalid':return httpx.Response(200,json={'api':'gaussiansplat.generator.v1','models':[{'id':FREE}]})
        if req.headers.get("authorization")=="Bearer new-key-"+"x"*32:
            req.headers["authorization"]="Bearer "+TOKEN
        return remote(req)
    monkeypatch.setattr('server.jobs.GeneratorClient',lambda *a,**kw:GeneratorClient(*a,**kw,transport=httpx.MockTransport(transport)))
    cfg=Config(tmp_path,KEY)
    app=create_app(cfg);c=TestClient(app);r=register(c);assert r.status_code==201,r.text
    return cfg,app,c,remote,state,r.json()['id']


def list_models(c):
    data=c.get('/v1/generators',headers=AUTH).json()
    assert data['enabled']==bool(data['items'])
    return {m['model']:m for m in data['items']}


def diagnostic(c,sid):return c.post('/v1/services/'+sid+'/test',headers=AUTH,json={}).json()


def age(root, seconds=65):
    with sqlite3.connect(root/'catalog.sqlite3') as db:
        db.execute('UPDATE generation_service_registry SET checked_at=checked_at-?,discovered_at=discovered_at-?',(seconds,seconds))


def test_expiry_restart_offline_recovery_and_valid_deletion(tmp_path,monkeypatch):
    cfg,app,c,remote,state,sid=setup(tmp_path,monkeypatch)
    key=c.get('/v1/signing-key',headers=AUTH).json()
    before=list_models(c);assert CIRCLE in before and state['calls']==1
    age(cfg.root)
    assert all(m['available'] and m['connection']=='unknown' for m in list_models(c).values())
    assert state['calls']==1
    state['failure']='offline';app=create_app(cfg);c=TestClient(app)
    assert set(list_models(c))==set(before)
    assert c.get('/v1/signing-key',headers=AUTH).json()==key
    app.state.refresh_registry_once();after=list_models(c)
    assert set(after)==set(before) and all(m['connection']=='offline' and m['available'] for m in after.values())
    assert after[CIRCLE]['last_error']=='generator_connection_failed'
    assert after[CIRCLE]['last_discovered_at']==before[CIRCLE]['last_discovered_at']-65
    calls=state['calls'];r=art_submit(c,sid,text='ABC');assert r.status_code==502 and 'generator_connection_failed' in r.text
    assert state['calls']==calls and not remote.posts
    for failure,error in [('auth','generator_http_401'),('invalid','incompatible_generator_api')]:
        state['failure']=failure;d=diagnostic(c,sid);assert d['last_error']==error and TOKEN not in str(d)
        assert set(list_models(c))==set(before)
    state['failure']=None;remote.models=[CIRCLE];remote.llm=False;age(cfg.root)
    r=art_submit(c,sid,text='ABC');assert r.status_code==202,r.text
    models=list_models(c);assert set(models)=={CIRCLE} and 'prompt' not in models[CIRCLE]['parameters']
    app.state.dispatch_once();assert len(remote.posts)==1
    remote.models=[];assert diagnostic(c,sid)['models']==[];assert list_models(c)=={}


def test_concurrent_probe_and_setting_revision(tmp_path,monkeypatch):
    cfg,app,c,remote,state,sid=setup(tmp_path,monkeypatch)
    entered=threading.Event();release=threading.Event()
    def gate():entered.set();assert release.wait(5)
    state['gate']=gate
    with ThreadPoolExecutor(2) as pool:
        a=pool.submit(diagnostic,c,sid);assert entered.wait(5)
        b=pool.submit(diagnostic,c,sid);time.sleep(.1);release.set();assert a.result()['online'] and b.result()['online']
    assert state['calls']==2
    state['gate']=None
    old=list_models(c);s=c.get('/v1/services',headers=AUTH).json()['items'][0]
    path='/v1/services/'+sid+'/settings';draft={'name':'new name','url':s['url'],'allow_http':s['allow_http'],'accept_noncommercial':s['accept_noncommercial']}
    assert c.post(path,headers=AUTH,json=draft).status_code==200
    assert set(list_models(c))==set(old)
    entered.clear();release.clear();state['gate']=gate
    with ThreadPoolExecutor(1) as pool:
        pending=pool.submit(diagnostic,c,sid);assert entered.wait(5)
        r=c.post(path,headers=AUTH,json={**draft,'api_key':'new-key-'+'x'*32});assert r.status_code==200,r.text
        release.set();assert pending.result()['models']==[]
    assert not list_models(c)
    state['gate']=None;app.state.refresh_registry_once();assert set(list_models(c))==set(old)


def test_v071_schema_migration_and_no_manual_probe(tmp_path,monkeypatch):
    cfg,app,c,remote,state,sid=setup(tmp_path,monkeypatch)
    # Simulate the exact missing v0.7.1 registry columns/tables. Keep data,
    # credentials, IDs and signing key intact.
    key=(cfg.root/'signing-key.pem').read_bytes()
    with sqlite3.connect(cfg.root/'catalog.sqlite3') as db:
        db.execute('DROP TABLE generation_service_registry')
        db.execute('ALTER TABLE generation_services DROP COLUMN verify_tls');db.execute('ALTER TABLE generation_services DROP COLUMN config_revision')
    app=create_app(cfg);c=TestClient(app)
    assert (cfg.root/'signing-key.pem').read_bytes()==key
    assert list_models(c)=={}
    app.state.refresh_registry_once();assert CIRCLE in list_models(c)
    r=art_submit(c,sid,text='ABC');assert r.status_code==202,r.text
    app.state.dispatch_once();assert len(remote.posts)==1
    assert TOKEN not in c.get('/v1/services',headers=AUTH).text


def test_atomic_name_reservation(tmp_path):
    app=create_app(Config(tmp_path,KEY,enable_mock=True));c=TestClient(app)
    sid=new_service(c).json()['id']
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda name:submit(c,sid,name=name),[' Café ','CAFE\u0301']))
    assert sorted(r.status_code for r in results)==[202,409]
    assert upload(c,'[MOCK] Café').status_code==409
    winner=next(r.json()['id'] for r in results if r.status_code==202)
    assert cancel(c,winner).status_code==200
    assert upload(c,'[MOCK] Café').status_code==201
    assert submit(c,sid,name='café').status_code==409


def test_update_fingerprint_normalizes_only_registry_observations(tmp_path,monkeypatch):
    from server.ai_schema import normalized_db_hash
    cfg,app,c,remote,state,sid=setup(tmp_path,monkeypatch)
    with sqlite3.connect(cfg.root/'catalog.sqlite3') as db:
        before=normalized_db_hash(db,ignore_generator_registry=True)
        backup_before=normalized_db_hash(db)
        db.execute('DROP TABLE generation_service_registry')
        db.execute('ALTER TABLE generation_services DROP COLUMN verify_tls');db.execute('ALTER TABLE generation_services DROP COLUMN config_revision');db.commit()
        assert before==normalized_db_hash(db,ignore_generator_registry=True)
    app=create_app(cfg);app.state.refresh_registry_once()
    with sqlite3.connect(cfg.root/'catalog.sqlite3') as db:
        assert before==normalized_db_hash(db,ignore_generator_registry=True)
        db.execute('UPDATE generation_service_registry SET checked_at=checked_at+1');db.commit()
        assert before==normalized_db_hash(db,ignore_generator_registry=True)
        assert backup_before!=normalized_db_hash(db)
        db.execute("UPDATE generation_services SET name='different'");db.commit()
        assert before!=normalized_db_hash(db,ignore_generator_registry=True)
