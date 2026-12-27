"""Job/worker API and live CPU-only mock end-to-end coverage."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from contextlib import contextmanager
import hashlib, io, os, socket, sqlite3, subprocess, sys, time
import httpx
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from server.config import Config
from server.main import create_app
from test_server import KEY, AUTH, spz_data, verify, upload
from generators.idol.service import WorkerClient, Service

TOKEN='worker-test-'+('w'*32)
WORKER={'Authorization':'Bearer '+TOKEN}

def png():
    p=io.BytesIO();Image.new('RGB',(40,30),'blue').save(p,format='PNG');return p.getvalue()

@pytest.fixture
def jobs(tmp_path):
    return TestClient(create_app(Config(tmp_path,KEY,worker_token=TOKEN,enable_mock=True)))

def submit(c,g='mock',**params):
    return c.post('/v1/jobs',headers=AUTH,data={'name':'Test object','generator':g,**params},files={'image':('image.png',png(),'image/png')})

def claim(c,g='mock'):
    r=c.post('/internal/worker/claim',headers=WORKER,json={'generator':g});assert r.status_code==200,r.text;return r.json()

def job(c,id):
    r=c.get('/v1/jobs/'+id,headers=AUTH);assert r.status_code==200,r.text;return r.json()

def update(c,id,lease,phase):
    return c.post(f'/internal/worker/{id}/heartbeat',headers={**WORKER,'X-GS-Lease':lease},json={'phase':phase})

def result(c,id,lease,model=None):
    return c.post(f'/internal/worker/{id}/result',headers={**WORKER,'X-GS-Lease':lease},files={'model':('model.spz',spz_data() if model is None else model),'thumbnail':('thumbnail.png',png())})

def cancel(c,id):return c.post('/v1/jobs/'+id+'/cancel',headers=AUTH,json={})

def test_disabled_and_separate_tokens(tmp_path):
    c=TestClient(create_app(Config(tmp_path,KEY,public_read=True)))
    assert c.get('/v1/generators',headers=AUTH).json()=={'enabled':False,'items':[]}
    assert submit(c).status_code==503
    assert c.get('/v1/jobs').status_code==401
    assert c.get('/v1/objects').status_code==200
    assert c.post('/internal/worker/claim',headers=WORKER,json={'generator':'mock'}).status_code==401
    with pytest.raises(RuntimeError):create_app(Config(tmp_path/'bad',KEY,worker_token=KEY))
    c=TestClient(create_app(Config(tmp_path/'enabled',KEY,worker_token=TOKEN)))
    assert submit(c).status_code==422
    assert c.post('/internal/worker/claim',headers=AUTH,json={'generator':'idol'}).status_code==401
    assert c.get('/v1/jobs',headers=WORKER).status_code==401
    assert c.post('/v1/jobs',headers=WORKER,files={'image':('a.png',png())},data={'name':'x'}).status_code==401
    assert upload(c,spz_data()).status_code==201

@pytest.mark.parametrize('params',[{'gaussians':32},{'gaussians':32769},{'gaussians':1048608},{'seed':-1},{'margin':'nan'},{'margin':.5},{'background':'bad'},{'name':'   '}])
def test_bad_parameters(jobs,params):assert submit(jobs,**params).status_code==422

def test_invalid_image(jobs):
    assert jobs.post('/v1/jobs',headers=AUTH,files={'image':('a.png',b'bad')},data={'name':'x','generator':'mock'}).status_code==422
    assert jobs.get('/v1/jobs',headers=AUTH).json()['total']==0

def test_mock_success_sign_and_delete(jobs,tmp_path):
    r=submit(jobs);assert r.status_code==202,r.text;id=r.json()['id'];assert r.json()['status']=='queued'
    assert jobs.get('/v1/objects',headers=AUTH).json()['total']==0
    assert claim(jobs,'idol')['job'] is None
    c=claim(jobs);assert c['job']['id']==id;lease=c['lease'];assert c['job']['phase']=='preparing'
    assert claim(jobs)['job'] is None
    assert jobs.get('/internal/worker/'+id+'/input',headers={**WORKER,'X-GS-Lease':lease}).content==png()
    assert jobs.get('/internal/worker/'+id+'/input',headers={**WORKER,'X-GS-Lease':'invalid'}).status_code==409
    assert update(jobs,id,lease,'generating').status_code==200
    assert update(jobs,id,lease,'loading').status_code==200
    assert job(jobs,id)['phase']=='generating'
    assert result(jobs,id,lease,b'invalid').status_code==422
    assert result(jobs,id,lease).status_code==200
    assert result(jobs,id,lease).status_code==409
    j=job(jobs,id);assert j['status']=='completed' and j['result']['id']==id
    pub=jobs.get('/v1/signing-key',headers=AUTH).json()['public_key_pem']
    m=verify(jobs.get('/v1/objects/'+id,headers=AUTH).json(),pub);assert m['name']=='[MOCK] Test object' and 'mock' in m['tags']
    d=jobs.get('/v1/objects/'+id+'/content',headers=AUTH).content;assert d==spz_data();assert hashlib.sha256(d).hexdigest()==m['files']['content']['sha256']
    assert jobs.get('/v1/objects/'+id+'/thumbnail',headers=AUTH).status_code==200
    assert cancel(jobs,id).status_code==409
    assert jobs.delete('/v1/jobs/'+id,headers=AUTH).status_code==200
    assert not (tmp_path/'jobs'/id).exists()
    assert jobs.get('/v1/objects/'+id,headers=AUTH).status_code==200

def test_idol_count_and_degree(jobs):
    id=submit(jobs,'idol',gaussians=32768).json()['id'];lease=claim(jobs,'idol')['lease']
    assert result(jobs,id,lease).status_code==422
    assert result(jobs,id,lease,spz_data(degree=1,n=32768)).status_code==422
    assert result(jobs,id,lease,spz_data(n=32768)).status_code==200
    assert jobs.get('/v1/objects/'+id,headers=AUTH).json()['manifest']['name']=='Test object'

def test_cancel(jobs):
    q=submit(jobs).json()['id'];assert cancel(jobs,q).json()['status']=='cancelled';assert claim(jobs)['job'] is None
    id=submit(jobs).json()['id'];lease=claim(jobs)['lease']
    assert jobs.delete('/v1/jobs/'+id,headers=AUTH).status_code==409
    assert cancel(jobs,id).status_code==200
    assert update(jobs,id,lease,'encoding').status_code==409
    assert result(jobs,id,lease).status_code==409
    assert jobs.get('/v1/objects',headers=AUTH).json()['total']==0

def test_claim_concurrent(jobs):
    submit(jobs);submit(jobs)
    with ThreadPoolExecutor(max_workers=4) as pool:out=list(pool.map(lambda _:claim(jobs),range(4)))
    assert sum(x['job'] is not None for x in out)==1

def test_cancel_result_race(jobs):
    id=submit(jobs).json()['id'];lease=claim(jobs)['lease']
    with ThreadPoolExecutor(max_workers=2) as pool:
        a=pool.submit(cancel,jobs,id);b=pool.submit(result,jobs,id,lease);codes=sorted([a.result().status_code,b.result().status_code]);assert codes==[200,409]
    j=job(jobs,id);assert j['status'] in ('completed','cancelled');assert jobs.get('/v1/objects',headers=AUTH).json()['total']==(1 if j['status']=='completed' else 0)

def test_restart_and_expiry(tmp_path):
    cfg=Config(tmp_path,KEY,worker_token=TOKEN,enable_mock=True);c=TestClient(create_app(cfg));id=submit(c).json()['id'];lease=claim(c)['lease'];queued=submit(c).json()['id']
    c=TestClient(create_app(cfg));assert job(c,id)['error']=='server_restarted';assert job(c,queued)['status']=='queued';assert result(c,id,lease).status_code==409
    new=claim(c);assert new['job']['id']==queued
    with sqlite3.connect(tmp_path/'catalog.sqlite3') as db:db.execute('UPDATE jobs SET lease_until=? WHERE id=?',(time.time()-1,queued));db.commit()
    assert update(c,queued,new['lease'],'encoding').status_code==409
    assert job(c,queued)['error']=='worker_timeout'
    assert result(c,queued,new['lease']).status_code==409

def test_failure(jobs):
    id=submit(jobs).json()['id'];lease=claim(jobs)['lease']
    r=jobs.post(f'/internal/worker/{id}/fail',headers={**WORKER,'X-GS-Lease':lease},json={'code':'secret text'});assert r.status_code==200
    assert job(jobs,id)['error']=='generation_failed'
    assert jobs.get('/v1/objects',headers=AUTH).json()['total']==0

def test_queue_limit(jobs):
    for _ in range(16):assert submit(jobs).status_code==202
    assert submit(jobs).status_code==429

@contextmanager
def live_server(tmp_path):
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    base=f'http://127.0.0.1:{port}';env={**os.environ,'GS_API_KEY':KEY,'GS_WORKER_TOKEN':TOKEN,'GS_ENABLE_MOCK':'1','GS_DATA_DIR':str(tmp_path/'data'),'GS_SIGNING':'1','GS_PUBLIC_READ':'0'}
    with (tmp_path/'server.log').open('w') as log:
        p=subprocess.Popen([sys.executable,'-m','uvicorn','server.main:create_app','--factory','--host','127.0.0.1','--port',str(port),'--workers','1'],env=env,stdout=log,stderr=log)
        try:
            with httpx.Client(base_url=base,trust_env=False,timeout=2) as c:
                for _ in range(100):
                    try:
                        if c.get('/health').status_code==200:break
                    except httpx.HTTPError:pass
                    if p.poll() is not None:pytest.fail('Server exited: '+(tmp_path/'server.log').read_text())
                    time.sleep(.1)
                else:pytest.fail('Server startup timed out')
                yield base,c
        finally:p.terminate();p.wait(timeout=10)

def test_live_mock_worker(tmp_path):
    fixture=tmp_path/'fixture.spz';fixture.write_bytes(spz_data(n=25))
    with live_server(tmp_path) as (base,c):
        id=submit(c).json()['id']
        env={**os.environ,'GS_WORKER_TOKEN':TOKEN};env.pop('GS_API_KEY',None)
        p=subprocess.run([sys.executable,'-m','generators.idol.worker','serve','--generator','mock','--fixture',str(fixture),'--server',base,'--once'],env=env,capture_output=True,text=True,timeout=30)
        assert p.returncode==0,p.stderr
        j=job(c,id);assert j['status']=='completed',j
        e=c.get('/v1/objects/'+id,headers=AUTH).json();m=verify(e,c.get('/v1/signing-key',headers=AUTH).json()['public_key_pem']);assert m['gaussian_count']==25
        assert c.get('/v1/objects/'+id+'/content',headers=AUTH).content==fixture.read_bytes()
        assert c.get('/v1/generators',headers=AUTH).json()['items'][1]['online']

def test_worker_transport_policy():
    for url in ('http://example.com','https://name:password@example.com','https://example.com/path','file:///tmp/test'):
        with pytest.raises(ValueError):WorkerClient(url,TOKEN)
    with pytest.raises(ValueError):WorkerClient('http://127.0.0.1:8000','')

def test_live_mock_cancel(tmp_path):
    fixture=tmp_path/'fixture.spz';fixture.write_bytes(spz_data(n=25))
    with live_server(tmp_path) as (base,c):
        id=submit(c).json()['id'];env={**os.environ,'GS_WORKER_TOKEN':TOKEN};env.pop('GS_API_KEY',None)
        p=subprocess.Popen([sys.executable,'-m','generators.idol.worker','serve','--generator','mock','--fixture',str(fixture),'--server',base,'--mock-delay','12','--once'],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            for _ in range(100):
                if job(c,id)['phase']=='generating':break
                if p.poll() is not None:pytest.fail('Worker stopped before mock generation')
                time.sleep(.1)
            else:pytest.fail('Worker did not begin generation')
            assert cancel(c,id).status_code==200
            out,err=p.communicate(timeout=20);assert p.returncode==0,err
            assert job(c,id)['status']=='cancelled'
            assert c.get('/v1/objects',headers=AUTH).json()['total']==0
        finally:
            if p.poll() is None:p.kill();p.wait(timeout=5)


def test_published_job_persists(tmp_path):
    cfg=Config(tmp_path,KEY,worker_token=TOKEN,enable_mock=True);c=TestClient(create_app(cfg))
    old=upload(c,spz_data()).json();id=submit(c).json()['id'];lease=claim(c)['lease'];assert result(c,id,lease).status_code==200
    e=c.get('/v1/objects/'+id,headers=AUTH).json();kid=c.get('/v1/info',headers=AUTH).json()['kid']
    c=TestClient(create_app(cfg));assert job(c,id)['status']=='completed';assert c.get('/v1/info',headers=AUTH).json()['kid']==kid
    assert c.get('/v1/objects/'+id,headers=AUTH).json()==e
    assert c.get('/v1/objects/'+old['manifest']['id'],headers=AUTH).json()==old
