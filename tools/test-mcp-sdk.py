#!/usr/bin/env python3
"""Actual SDK tool discovery and invocation; run in the optional MCP environment."""
import asyncio
import argparse
import os
import ssl
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import httpx
from mcp import Client
from hub_mcp.client import Settings
from hub_mcp.service import build_server

async def main():
    calls=[]
    def response(request):
        calls.append(request.url.path)
        if request.url.path=='/v1/info':return httpx.Response(200,json={'version':'fixture'})
        if request.url.path=='/v1/ai-services':return httpx.Response(200,json={'roles':{'object_image':'configured','scene_image':None,'hub_llm':None}})
        if request.url.path=='/v1/jobs':return httpx.Response(202,json={'status':'queued'})
        raise AssertionError('Unexpected endpoint')
    for enabled in (False,True):
        server=build_server(Settings('http://localhost','x'*32,enable_generation=enabled),httpx.MockTransport(response))
        async with Client(server) as c:
            tools=await c.list_tools(); names={t.name for t in tools.tools}
            assert 'hub_info' in names and 'search_contents' in names
            assert ('submit_text_job' in names)==enabled and ('cancel_job' in names)==enabled
            r=await c.call_tool('hub_info',{});assert not r.is_error
            assert 'pipeline_capabilities' in names and ('generate_object_from_text' in names)==enabled and ('generate_scene_from_text' in names)==enabled
            assert not (await c.call_tool('pipeline_capabilities',{})).is_error
            if enabled:
                assert not (await c.call_tool('generate_object_from_text',{'service_id':'00000000-0000-4000-8000-000000000001','name':'ramen','prompt':'ramen'})).is_error
                r=await c.call_tool('submit_text_job',{'service_id':'00000000-0000-4000-8000-000000000001','model':'gaussianart-static','name':'smoke','prompt':'light'});assert not r.is_error
    assert calls==['/v1/info','/v1/ai-services','/v1/info','/v1/ai-services','/v1/jobs','/v1/jobs'];print('MCP SDK tool discovery/invocation: PASS')

async def remote(url,expected_generation=None,secret=None,authority=None):
    import httpx2
    from mcp.client.streamable_http import streamable_http_client
    from hub_mcp.client import key
    secret=key(secret or os.environ.get('GS_MCP_HTTP_KEY',''))
    from hub_mcp.client import mcp_url
    url=mcp_url(url)
    headers={'Authorization':'Bearer '+secret}
    if authority is not None:headers['Host']=authority # embedded test only, simulate proxy-preserved Host
    async with httpx2.AsyncClient(headers=headers,follow_redirects=False,trust_env=False,verify=ssl.create_default_context(),timeout=60) as http:
        async with Client(streamable_http_client(url,http_client=http),read_timeout_seconds=60) as c:
            names={t.name for t in (await c.list_tools()).tools}
            assert {'hub_info','search_contents','get_content','pipeline_capabilities'}<=names
            assert not (await c.call_tool('pipeline_capabilities',{})).is_error
            if expected_generation is not None:
                assert ('submit_text_job' in names)==expected_generation
                assert ('submit_image_job' in names)==expected_generation
                assert ('cancel_job' in names)==expected_generation
            r=await c.call_tool('hub_info',{});assert not r.is_error
            r=await c.call_tool('search_contents',{'collection':'objects','limit':1});assert not r.is_error
            print('MCP Streamable HTTP read-only calls: PASS; tools:',', '.join(sorted(names)))

async def embedded():
    """Real SDK + Uvicorn + disposable Hub; no production settings/data."""
    import socket, tempfile, threading, secrets, time
    import uvicorn
    from server.main import create_app
    from server.config import Config
    hub_key=secrets.token_hex(32);mcp_key=secrets.token_hex(32)
    for enabled in (False,True):
        with tempfile.TemporaryDirectory(prefix='embedded-mcp-') as td, socket.socket() as sock:
            app=create_app(Config(Path(td),hub_key,mcp_enabled=True,mcp_http_key=mcp_key,mcp_enable_generation=enabled,mcp_allowed_hosts='michael:37750'))
            sock.bind(('127.0.0.1',0));sock.listen(128)
            port=sock.getsockname()[1]
            server=uvicorn.Server(uvicorn.Config(app,log_level='warning',access_log=False,limit_concurrency=16))
            thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True);thread.start()
            try:
                deadline=time.monotonic()+15
                while not server.started and thread.is_alive() and time.monotonic()<deadline:await asyncio.sleep(.05)
                assert server.started,'Embedded SDK startup failed'
                base=f'http://127.0.0.1:{port}'
                async with httpx.AsyncClient(base_url=base,trust_env=False,timeout=10) as h:
                    assert (await h.get('/health')).status_code==200
                    assert (await h.post('/mcp',json={})).status_code==401
                    assert (await h.post('/mcp',headers={'Authorization':'Bearer '+hub_key},json={})).status_code==401
                    assert (await h.post('/mcp',headers={'Authorization':'Bearer '+mcp_key,'Origin':'http://bad.invalid'},json={})).status_code==403
                    assert (await h.get('/v1/objects',headers={'Authorization':'Bearer '+mcp_key})).status_code==401
                    assert (await h.get('/v1/objects',headers={'Authorization':'Bearer '+hub_key})).status_code==200
                await remote(base+'/mcp',expected_generation=enabled,secret=mcp_key)
                await remote(base+'/mcp',expected_generation=enabled,secret=mcp_key,authority='michael:37750')
            finally:
                server.should_exit=True;thread.join(timeout=15)
                assert not thread.is_alive(),'Embedded SDK shutdown failed'
    print('Embedded SDK lifespan/auth/REST/HTTP: PASS')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group();g.add_argument('--url');g.add_argument('--embedded',action='store_true')
    a=p.parse_args()
    asyncio.run(remote(a.url) if a.url else embedded() if a.embedded else main())
