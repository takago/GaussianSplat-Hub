#!/usr/bin/env python3
"""Actual SDK tool discovery and invocation; run in the optional MCP environment."""
import asyncio
import argparse
import os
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
        if request.url.path=='/v1/jobs':return httpx.Response(202,json={'status':'queued'})
        raise AssertionError('Unexpected endpoint')
    for enabled in (False,True):
        server=build_server(Settings('http://localhost','x'*32,enable_generation=enabled),httpx.MockTransport(response))
        async with Client(server) as c:
            tools=await c.list_tools(); names={t.name for t in tools.tools}
            assert 'hub_info' in names and 'search_contents' in names
            assert ('submit_text_job' in names)==enabled and ('cancel_job' in names)==enabled
            r=await c.call_tool('hub_info',{});assert not r.is_error
            if enabled:
                r=await c.call_tool('submit_text_job',{'service_id':'00000000-0000-4000-8000-000000000001','model':'gaussianart-static','name':'smoke','prompt':'light'});assert not r.is_error
    assert calls==['/v1/info','/v1/info','/v1/jobs'];print('MCP SDK tool discovery/invocation: PASS')

async def remote(url):
    import httpx2
    from mcp.client.streamable_http import streamable_http_client
    from hub_mcp.client import key
    secret=key(os.environ.get('GS_MCP_HTTP_KEY',''))
    from urllib.parse import urlsplit
    u=urlsplit(url)
    if u.scheme!='http' or u.hostname not in ('127.0.0.1','localhost','::1') or u.path!='/mcp' or u.username is not None or u.password is not None or u.query or u.fragment:raise SystemExit('Use a localhost /mcp URL or SSH tunnel')
    async with httpx2.AsyncClient(headers={'Authorization':'Bearer '+secret},follow_redirects=False,trust_env=False,timeout=60) as http:
        async with Client(streamable_http_client(url,http_client=http),read_timeout_seconds=60) as c:
            names={t.name for t in (await c.list_tools()).tools}
            assert {'hub_info','search_contents','get_content'}<=names
            r=await c.call_tool('hub_info',{});assert not r.is_error
            r=await c.call_tool('search_contents',{'collection':'objects','limit':1});assert not r.is_error
            print('MCP Streamable HTTP read-only calls: PASS; tools:',', '.join(sorted(names)))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--url');a=p.parse_args()
    asyncio.run(remote(a.url) if a.url else main())
