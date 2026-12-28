#!/usr/bin/env python3
"""Optional real loopback acceptance test with GaussianArt v0.1.4/v0.1.5 (no LLM).

Starts two temporary processes, tests native circle generation, signed delivery,
cleanup, and the seven release sample imports. No production .env or data used.
"""
import argparse
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

import httpx

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from server.formats import inspect_glb


def load_tool(name,filename):
    spec=importlib.util.spec_from_file_location(name,ROOT/'tools'/filename)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod

samples_tool=load_tool('sample_import','import-gaussianart-samples.py')
verify_tool=load_tool('verify_download','verify-download.py')


def check(response,code=200):
    if response.status_code!=code:raise RuntimeError(f'Unexpected HTTP {response.status_code}, expected {code}: {response.request.url.path}')
    return response.json()


def poll(fn,seconds=20):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        result=fn()
        if result:return result
        time.sleep(.15)
    raise RuntimeError('Acceptance test timed out')


@contextmanager
def process(command,cwd,env,log):
    with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    base=f'http://127.0.0.1:{port}'
    with log.open('w') as out:
        proc=subprocess.Popen([*command,'--host','127.0.0.1','--port',str(port)],cwd=cwd,env=env,stdout=out,stderr=out)
        try:
            with httpx.Client(base_url=base,trust_env=False,timeout=8) as client:
                def ready():
                    if proc.poll() is not None:raise RuntimeError('Test process failed to start: '+str(log))
                    try:return client.get('/health').status_code==200
                    except httpx.HTTPError:return False
                poll(ready);yield base,client
        finally:
            proc.terminate()
            try:proc.wait(timeout=6)
            except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=3)


def run(args,work):
    # Do not inherit any catalogue or art configuration, including LLM settings.
    clean={k:v for k,v in os.environ.items() if not k.startswith(('GS_','OPENAI_')) and k!='PYTHONPATH'}
    akey=secrets.token_urlsafe(32);ckey=secrets.token_urlsafe(32)
    art_env={**clean,'GS_GENERATOR_KEY':akey,'PYTHONPATH':str(args.art_root),'GS_ART_LLM_BASE_URL':'','GS_ART_LLM_MODEL':''}
    core_env={**clean,'GS_API_KEY':ckey,'GS_DATA_DIR':str(work/'data'),'GS_SIGNING':'1','GS_PUBLIC_READ':'0'}
    with process([args.art_python,'-m','gaussianart.service','--no-env-file'],args.art_root,art_env,work/'art.log') as (url,art), \
         process([sys.executable,'-m','uvicorn','server.main:create_app','--factory','--workers','1'],ROOT,core_env,work/'server.log') as (_,core):
        art.headers['Authorization']='Bearer '+akey;core.headers['Authorization']='Bearer '+ckey
        info=check(art.get('/v1/info'));models={m['id']:m for m in info['models']}
        assert 'gaussianart-circle-animated' in models and 'gaussianart-animated' not in models
        assert all('prompt' not in m['parameters'] for m in models.values())
        discovered=check(core.post('/v1/services/discover',json={'url':url,'api_key':akey}))
        assert {m['id'] for m in discovered['items']}==set(models)
        assert info['job_id_policy']=='server'
        service=check(core.post('/v1/services',json={'name':'GaussianArt','url':url,'api_key':akey}),201)
        sid=service['id'];state=check(core.post('/v1/services/'+sid+'/test',json={}))
        assert state['available'] and {m['id'] for m in state['models']}==set(models)
        assert len(check(core.get('/v1/services'))['items'])==1
        for model in models:
            assert core.post('/v1/jobs',data={'name':'Reject','service_id':sid,'model':model,'text':'南無阿弥陀仏','prompt':'LLM unavailable'}).status_code==422
            result=check(core.post('/v1/jobs',data={'name':'Live '+model,'service_id':sid,'model':model,'style':'celestial','text':'南無阿弥陀仏','center_text':'鷹合研究室','quality':'standard'}),202);id=result['id']
            def done():
                j=check(core.get('/v1/jobs/'+id))
                if j['status'] in ('failed','cancelled'):raise RuntimeError('Real generation failed: '+str(j['error']))
                return j if j['status']=='completed' else None
            result=poll(done,60)['result'];envelope=check(core.get('/v1/objects/'+id));manifest=envelope['manifest'];folder=work/id;folder.mkdir()
            body=core.get('/v1/objects/'+id+'/content');body.raise_for_status();(folder/manifest['files']['content']['filename']).write_bytes(body.content)
            key=work/'public.pem';key.write_text(check(core.get('/v1/signing-key'))['public_key_pem'])
            verify_tool.verify(envelope,folder,key)
            assert manifest['gaussian_count']==result['gaussian_count'] and manifest['animated']==(result['format']=='glb')
            if result['format']=='glb':assert inspect_glb(folder/'model.glb')['animated']
            import sqlite3
            with sqlite3.connect(work/'data'/'catalog.sqlite3') as db:
                rid,policy=db.execute('SELECT remote_id,remote_policy FROM jobs WHERE id=?',(id,)).fetchone()
            assert rid!=id and policy=='server'
            poll(lambda:art.get('/v1/jobs/'+rid).status_code==404)
            check(core.delete('/v1/jobs/'+id));assert core.get('/v1/objects/'+id).status_code==200
            print(f'PASS actual Generation API: {model}, {manifest["gaussian_count"]} Gaussian, {result["format"]}, signed, cleaned up')
        if 'gaussianart-circle-static' not in models:print('SKIP native SPZ: official encoder unavailable')
        version,samples=samples_tool.read_samples(args.art_root/'samples');samples_tool.import_samples(core,samples,version);samples_tool.import_samples(core,samples,version)
        assert check(core.get('/v1/objects'))['total']==len(models)+7
        for name,body,desc,meta in samples:
            existing=samples_tool.matching_object(core,f'GaussianArt v{version} / '+name);id=existing['id'];envelope=check(core.get('/v1/objects/'+id));folder=work/id;folder.mkdir()
            response=core.get('/v1/objects/'+id+'/content');response.raise_for_status();(folder/'model.glb').write_bytes(response.content)
            verify_tool.verify(envelope,folder,key);assert hashlib.sha256(response.content).hexdigest()==desc['sha256']
        print('PASS all seven real samples: registered, identical rerun skipped, signatures and downloads verified')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--art-root',type=Path,required=True);p.add_argument('--art-python',default=sys.executable,help='absolute path to the independent Art venv python');args=p.parse_args();args.art_root=args.art_root.resolve()
    with tempfile.TemporaryDirectory(prefix='gs-art-acceptance-') as td:
        run(args,Path(td))

if __name__=='__main__':main()
