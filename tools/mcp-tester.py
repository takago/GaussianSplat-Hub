#!/usr/bin/env python3
"""Inspect/call a private embedded MCP endpoint through a local SSH tunnel."""
import argparse
import asyncio
import base64
import getpass
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hub_mcp.client import key, HubError

WRITES = {'submit_text_job', 'submit_image_job', 'cancel_job','generate_object_from_text','generate_scene_from_text'}
MAX_IMAGE = 2 * 1024**2


def local_url(value):
    u = urlsplit(value)
    if (u.scheme != 'http' or u.hostname not in ('127.0.0.1', 'localhost', '::1')
            or u.path != '/mcp' or u.username is not None or u.password is not None
            or u.query or u.fragment):
        raise argparse.ArgumentTypeError('Use http://127.0.0.1:PORT/mcp (SSH tunnel for remote Hub)')
    return value


def arguments(a):
    args = json.loads(a.args)
    if not isinstance(args, dict):
        raise ValueError('--args must be a JSON object')
    if a.tool in WRITES and not a.apply:
        raise ValueError('This operation changes server state; specify --apply explicitly')
    if a.image is not None:
        if a.tool != 'submit_image_job' or 'image_base64' in args:
            raise ValueError('--image is only for submit_image_job, without image_base64')
        with a.image.open('rb') as f:
            data = f.read(MAX_IMAGE+1)
        if not data or len(data) > MAX_IMAGE:
            raise ValueError('Image must be nonempty and <=2 MiB; use REST for larger inputs')
        args['image_base64'] = base64.b64encode(data).decode('ascii')
    return args


async def run(a, args, secret):
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client
    async with httpx2.AsyncClient(headers={'Authorization':'Bearer '+secret},
                                  trust_env=False, follow_redirects=False, timeout=60) as http:
        async with Client(streamable_http_client(a.url, http_client=http),read_timeout_seconds=60) as client:
            tools = (await client.list_tools()).tools
            if a.tool is None:
                print(json.dumps([t.model_dump(mode='json',exclude_none=True) for t in tools],ensure_ascii=False,indent=2))
                return 0
            if a.tool not in {t.name for t in tools}:
                print('Tool not advertised; check MCP mode or tool name.',file=sys.stderr)
                return 1
            result = await client.call_tool(a.tool,args)
            print(json.dumps(result.model_dump(mode='json',exclude_none=True),ensure_ascii=False,indent=2))
            return 1 if result.is_error else 0


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--url',type=local_url,default='http://127.0.0.1:27750/mcp')
    p.add_argument('--args',default='{}',help='JSON tool arguments')
    p.add_argument('--image',type=Path,help='Explicit local image for submit_image_job')
    p.add_argument('--apply',action='store_true',help='Confirm one submission or cancellation (no automatic retry)')
    p.add_argument('tool',nargs='?',help='Tool name; omit to list schemas')
    a=p.parse_args()
    try:
        args=arguments(a)
        secret=key(os.environ.get('GS_MCP_HTTP_KEY') or getpass.getpass('MCP key: '))
    except (ValueError, OSError, HubError) as e:
        p.error(str(e))
    try:
        return asyncio.run(run(a,args,secret))
    except Exception as e:
        # SDK exceptions can include HTTP headers or private input data.
        print(f'MCP request failed ({type(e).__name__}); inspect endpoint/authentication. Check jobs before retrying any submission.',file=sys.stderr)
        return 1


if __name__=='__main__':
    sys.exit(main())
