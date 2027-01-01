#!/usr/bin/env python3
"""Opt-in live loopback smoke test; disposable catalogue/mock generator only."""
from pathlib import Path
import base64
import json
import os
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
os.chdir(ROOT)
from test_jobs import live_process,new_service,png,job,wait_for
from test_server import AUTH,KEY,spz_data,upload
from hub_mcp.client import HubClient,Settings


def main():
    with tempfile.TemporaryDirectory(prefix='hub-examples-') as td:
        root=Path(td);fixture=root/'fixture.spz';fixture.write_bytes(spz_data(n=262144));image=root/'image.png';image.write_bytes(png())
        with live_process(root/'generator','fixture-idol',fixture) as (url,_),live_process(root/'hub','core-no-mock') as (base,c):
            env={**os.environ,'GS_HUB_URL':base,'GS_API_KEY':KEY};sid=new_service(c,url,model='idol').json()['id']
            e=upload(c,fixture.read_bytes()).json();id=e['manifest']['id']
            prefixes={
                'Python':[sys.executable,'examples/python/hub.py'],
                'curl':['bash','examples/curl/hub.sh'],
                'Node':['node','examples/javascript/hub.mjs'],
                'C++':['examples/cpp/hub-example'],
            }
            if '--csharp' in sys.argv:prefixes['C#']=['dotnet','run','--project','examples/csharp','--']
            for language,prefix in prefixes.items():
                def run(*a):
                    return subprocess.check_output([*prefix,*map(str,a)],env=env,timeout=60,text=True)
                assert json.loads(run('list','objects','Train'))['total']==1
                assert json.loads(run('get','objects',id))==e
                assert json.loads(run('refresh',sid))['available']
                assert json.loads(run('generators'))['enabled']
                if language!='C++':
                    dest=root/(language+'.spz');run('download','objects',id,dest);assert dest.read_bytes()==fixture.read_bytes()
                j=json.loads(run('image',sid,'idol',language+' image',image));jid=j['id']
                assert json.loads(run('job',jid))['id']==jid
                done=wait_for(lambda: j if (j:=job(c,jid))['status'] in ('completed','failed','cancelled') else None)
                assert done['status']=='completed',done
                print(language+': list/get/refresh/generators/image/job'+('/download' if language!='C++' else '')+' PASS',flush=True)
            client=HubClient(Settings(base,KEY,enable_generation=True))
            assert client.content('objects',id)['envelope']==e
            client.refresh(sid);j=client.submit_image(sid,'idol','MCP adapter',base64.b64encode(image.read_bytes()).decode());jid=j['id']
            done=wait_for(lambda: j if (j:=client.job(jid))['status'] in ('completed','failed','cancelled') else None)
            assert done['status']=='completed',done
            print('MCP REST adapter real HTTP + test-only Idol fixture generator: PASS',flush=True)

if __name__=='__main__':main()
