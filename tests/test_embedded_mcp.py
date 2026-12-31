"""Test the actual Hub ASGI integration without requiring the optional SDK."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import anyio
import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.responses import JSONResponse
from contextlib import asynccontextmanager
from server.main import create_app
from server.config import Config
from hub_mcp.client import HubClient,HubError
from server import mcp_integration as integration
from tools import deploy_mcp,deploy_backup,deploy

HUB='a'*32
MCP='b'*64
AUTH={'Authorization':'Bearer '+HUB}
MAUTH={'Authorization':'Bearer '+MCP}


def test_disabled_has_no_mcp(tmp_path):
    with TestClient(create_app(Config(tmp_path,HUB)),base_url='http://localhost') as c:
        assert c.post('/mcp',headers=AUTH,json={}).status_code==404
        assert c.get('/mcp').status_code==404
        assert c.get('/health').status_code==200


@pytest.mark.parametrize('key',['','invalid','a'*513,'a'*32+'\n'])
def test_bad_key_refuses_before_sdk_import(tmp_path,monkeypatch,key):
    monkeypatch.setattr(integration,'build_sdk_app',lambda *a:pytest.fail('SDK loaded'))
    with pytest.raises(HubError):create_app(Config(tmp_path,key,mcp_enabled=True))


def test_dispatch_lifespan_and_in_process_rest(tmp_path,monkeypatch):
    events=[]
    def fake_sdk(settings,transport):
        assert settings.hub_key==HUB and not settings.enable_generation
        assert settings.allowed_hosts==('michael:37750','hub.example.org')
        client=HubClient(settings,transport)
        @asynccontextmanager
        async def lifespan(app):
            events.append('start');yield;events.append('stop')
        async def call(request):
            assert events==['start']
            # Actual authenticated REST app is invoked from an AnyIO worker.
            info=await anyio.to_thread.run_sync(client.info)
            result=await anyio.to_thread.run_sync(client.search,'objects')
            return JSONResponse({'version':info['version'],'total':result['total']})
        return Starlette(routes=[Route('/mcp',call,methods=['POST'])],lifespan=lifespan)
    monkeypatch.setattr(integration,'build_sdk_app',fake_sdk)
    monkeypatch.setenv('GS_MCP_HTTP_KEY',MCP) # ignored legacy environment
    monkeypatch.setenv('GS_API_KEY',HUB)
    monkeypatch.setenv('GS_DATA_DIR',str(tmp_path))
    monkeypatch.setenv('GS_MCP_ENABLED','1')
    monkeypatch.setenv('GS_MCP_ENABLE_GENERATION','0')
    monkeypatch.setenv('GS_MCP_ALLOWED_HOSTS','michael:37750,hub.example.org')
    app=create_app(Config.env())
    with TestClient(app,base_url='http://localhost') as c:
        assert events==['start']
        assert c.post('/mcp',json={}).status_code==401
        assert c.post('/mcp',headers=MAUTH,json={}).status_code==401
        assert c.post('/mcp',headers={**AUTH,'Origin':'http://bad.invalid'},json={}).status_code==403
        assert c.post('/mcp',headers={**AUTH,'Host':'bad.invalid'},json={}).status_code==403
        for host in ('michael:37750','MICHAEL:37750','hub.example.org'):
            assert c.post('/mcp',headers={'Host':host},json={}).status_code==401
            assert c.post('/mcp',headers={**AUTH,'Host':host,'Origin':'https://'+host},json={}).status_code==403
            assert c.post('/mcp',headers={**AUTH,'Host':host},json={}).status_code==200
        for host in ('michael','michael:37751','hub.example.org.evil','localhost:0','localhost:99999','michael:37750,evil.invalid'):
            assert c.post('/mcp',headers={**AUTH,'Host':host,'X-Forwarded-Host':'michael:37750'},json={}).status_code==403
        assert c.post('/mcp',headers=[('Authorization','Bearer '+HUB),('Host','michael:37750'),('Host','evil.invalid')],json={}).status_code==403
        r=c.post('/mcp',headers=AUTH,json={});assert r.status_code==200 and r.json()['total']==0
        assert r.headers['cache-control']=='no-store'
        assert c.get('/v1/objects',headers=MAUTH).status_code==401
        assert c.post('/v1/jobs',headers=MAUTH,json={}).status_code==401
        assert c.get('/v1/objects',headers=AUTH).status_code==200
        assert c.get('/openapi.json').status_code==200
        assert c.post('/mcp/',headers=AUTH,json={},follow_redirects=False).status_code==404
    assert events==['start','stop']


def test_internal_rest_form_and_multipart():
    from starlette.requests import Request
    from starlette.responses import JSONResponse
    async def endpoint(request:Request):
        assert request.headers['authorization']=='Bearer '+HUB
        async with request.form() as f:
            data={'name':f['name']}
            if 'image' in f:data['image']=(await f['image'].read()).decode()
        return JSONResponse(data,status_code=202)
    app=Starlette(routes=[Route('/v1/jobs',endpoint,methods=['POST'])])
    from hub_mcp.client import Settings
    client=HubClient(Settings('http://localhost',HUB,enable_generation=True),integration.InternalRESTTransport(app))
    async def run():
        from functools import partial
        sid='00000000-0000-4000-8000-000000000001'
        assert await anyio.to_thread.run_sync(partial(client.submit_text,sid,'gaussianart-static','text',prompt='x'))=={'name':'text'}
        assert await anyio.to_thread.run_sync(partial(client.submit_image,sid,'idol','image','eA=='))=={'name':'image','image':'x'}
    asyncio.run(run())


def test_private_overlay_and_backup(tmp_path,monkeypatch):
    monkeypatch.setattr(deploy,'ROOT',tmp_path);monkeypatch.setattr(deploy,'STATE',tmp_path/'.hub');deploy.STATE.mkdir()
    assert deploy_mcp.overlay(deploy) is None
    p=deploy_mcp.path(deploy)
    from tools import deploy_state
    env={'GS_MCP_ENABLED':'1','GS_MCP_HTTP_KEY':MCP,'GS_MCP_ENABLE_GENERATION':'0'}
    deploy_state.write_json(p,{'services':{'server':{'environment':env}}})
    assert deploy_mcp.overlay(deploy)==p
    assert p in deploy_backup.config_files(deploy)
    calls=[]
    monkeypatch.setattr(deploy,'docker',lambda *a,**kw:calls.append(a))
    deploy.compose('server','project','ps');deploy.compose('idol','project','ps')
    assert p in calls[0] and p not in calls[1]
    env['GS_MCP_HTTP_KEY']='${INJECTION}'
    deploy_state.write_json(p,{'services':{'server':{'environment':env}}})
    with pytest.raises(deploy.DeployError):deploy_mcp.read(deploy)


def test_configure_requires_explicit_ack():
    with pytest.raises(deploy.DeployError):deploy_mcp.configure(deploy,'read',False)


@pytest.mark.parametrize('failure',[False,True])
@pytest.mark.parametrize('legacy',[False,True])
def test_configure_only_hub_and_revert_on_probe_failure(tmp_path,monkeypatch,failure,legacy):
    from tools import deploy_update as update,deploy_state
    monkeypatch.setattr(deploy,'ROOT',tmp_path);monkeypatch.setattr(deploy,'STATE',tmp_path/'.hub');deploy.STATE.mkdir()
    if legacy:
        old={'GS_MCP_ENABLED':'1','GS_MCP_HTTP_KEY':MCP,'GS_MCP_ENABLE_GENERATION':'0','GS_MCP_ALLOWED_HOSTS':'michael:37750,hub.example.org'}
        deploy_state.write_json(deploy_mcp.path(deploy),{'services':{'server':{'environment':old}}})
        original=deploy_mcp.path(deploy).read_bytes()
        assert deploy_mcp.read(deploy)==old
    image='sha256:'+'c'*64
    obj={'Image':image,'Config':{'Image':'hub:dev2'},'Mounts':[],'HostConfig':{},'NetworkSettings':{}}
    calls=[]
    monkeypatch.setattr(deploy,'preflight',lambda:None)
    monkeypatch.setattr(deploy,'project_for',lambda name:'project')
    monkeypatch.setattr(update,'owned',lambda d,n,p:('cid',obj))
    monkeypatch.setattr(update,'config_matches',lambda *a:None)
    monkeypatch.setattr(update,'image_id',lambda d,ref:image)
    monkeypatch.setattr(update,'hub_probe',lambda d:'fingerprint')
    monkeypatch.setattr(deploy_backup,'create',lambda *a,**kw:calls.append(('backup',kw)))
    monkeypatch.setattr(deploy,'config',lambda *a:({'environment':deploy_mcp.read(deploy) or {}},HUB))
    monkeypatch.setattr(deploy,'compose',lambda *a,**kw:calls.append(a))
    monkeypatch.setattr(deploy,'ready',lambda *a:None)
    def probe(*a):
        if failure:raise deploy.DeployError('fake probe failure')
    monkeypatch.setattr(deploy_mcp,'probe',probe)
    if failure:
        with pytest.raises(deploy.DeployError,match='fake probe'):deploy_mcp.configure(deploy,'read',True)
        if legacy:
            assert deploy_mcp.path(deploy).read_bytes()==original
        else:assert deploy_mcp.read(deploy) is None
    else:
        deploy_mcp.configure(deploy,'read',True,None if legacy else 'Michael:37750, hub.example.org')
        assert deploy_mcp.read(deploy)['GS_MCP_ALLOWED_HOSTS']=='michael:37750,hub.example.org'
        assert 'GS_MCP_HTTP_KEY' not in deploy_mcp.read(deploy)
        deploy_mcp.configure(deploy,'generate',True)
        assert deploy_mcp.read(deploy)['GS_MCP_ENABLE_GENERATION']=='1'
        assert deploy_mcp.read(deploy)['GS_MCP_ALLOWED_HOSTS']=='michael:37750,hub.example.org'
        deploy_mcp.configure(deploy,'generate',True,'')
        assert 'GS_MCP_ALLOWED_HOSTS' not in deploy_mcp.read(deploy)
        deploy_mcp.configure(deploy,'off',True)
        assert deploy_mcp.read(deploy) is None
    recreates=[a for a in calls if len(a)>2 and a[2]=='up']
    assert len(recreates)==(2 if failure else 4)
    assert all(a[0]=='server' and a[-1]=='server' and '--no-deps' in a and '--no-build' in a and '--pull' in a for a in recreates)
