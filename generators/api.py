"""Independent, optional Generator API v1 server (one model, one process).

No catalogue credentials or signing key. Bounded ephemeral jobs, one GPU job
at a time; the content server is responsible for durable registration.
"""
import argparse
from contextlib import asynccontextmanager
import hashlib
import hmac
import logging
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import uuid
from fastapi import FastAPI, Depends, Header, HTTPException, UploadFile, File, Form
from PIL import Image
from server.http_util import BodyLimit, copy_upload
from server.formats import inspect_spz, inspect_camera
from server.generator_protocol import (API_VERSION, ASSETS, MAX_INPUT, MAX_PENDING, MAX_JOBS, TERMINAL,
    MODELS, MOCKS, model_info, parameters, validate_image)
from generators.idol.service import Engine

LOG=logging.getLogger('gs-generator-api')


class Cancelled(RuntimeError):pass


class Progress:
    def __init__(self,job,lock,timeout):
        self.job=job;self.lock=lock;self.deadline=time.monotonic()+timeout
    def check(self):
        if self.job['cancel'].is_set():raise Cancelled('cancelled')
        if time.monotonic()>=self.deadline:raise TimeoutError('generation timeout')
    def stage(self,phase):
        self.check()
        with self.lock:self.job.update(phase=phase,updated_at=time.time())


def create_app(engine,token,*,timeout=1800,ttl=3600,root=None):
    if not 24<=len(token)<=512 or not token.isascii() or any(ord(c)<33 or ord(c)>126 for c in token):raise ValueError('Set GS_GENERATOR_KEY (24–512 printable ASCII characters, no spaces)')
    if not 1<=timeout<=7200 or not 1<=ttl<=86400:raise ValueError('Invalid timeout or result TTL')
    model=engine.generator
    if model not in MODELS:raise ValueError('Unknown generator')
    lock=threading.RLock();wake=threading.Event();stop=threading.Event();jobs={}
    spool=tempfile.TemporaryDirectory(prefix='gs-generator-',dir=root);base=Path(spool.name)

    def public(j):
        return {k:j[k] for k in ('id','model','status','phase','created_at','updated_at','error','result')}
    def get(id):
        j=jobs.get(str(id))
        if j is None:raise HTTPException(404,'Job not found or expired')
        return j
    def set_terminal(j,status,error=None,result=None):
        j.update(status=status,phase=status,error=error,result=result,updated_at=time.time())
    def expire():
        # Never delete a running job's files. Cancellation of an executing
        # inference remains running until its safe interruption point.
        for id,j in list(jobs.items()):
            if j['status'] in TERMINAL and time.time()-j['updated_at']>ttl:
                shutil.rmtree(base/id,ignore_errors=True);del jobs[id]
    def run():
        try:
            while not stop.is_set():
                with lock:
                    expire();j=next((j for j in jobs.values() if j['status']=='queued'),None)
                    if j:j.update(status='running',phase='preparing',updated_at=time.time())
                if j is None:
                    engine.idle();wake.wait(.25);wake.clear();continue
                work=base/j['id'];progress=Progress(j,lock,timeout)
                try:
                    progress.check();engine.generate(work/'input.image',j['params'],work,progress);progress.check()
                    meta=inspect_spz(work/'model.spz')
                    if model=='idol' and (meta['gaussian_count']!=j['params']['gaussians'] or meta['sh_degree']!=0):raise ValueError('Wrong Idol output')
                    if model=='unisharp' and meta['sh_degree']!=0:raise ValueError('Wrong UniSHARP SH degree')
                    files={}
                    for role,(name,limit,_) in ASSETS.items():
                        p=work/name
                        if not p.is_file():continue
                        if not 0<p.stat().st_size<=limit:raise ValueError('Invalid output length')
                        if role=='camera':
                            if MODELS[model]!='scene':raise ValueError('Camera requires Scene')
                            inspect_camera(p)
                        with p.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
                        files[role]={'bytes':p.stat().st_size,'sha256':digest}
                    with lock:
                        progress.check();set_terminal(j,'completed',result={'kind':MODELS[model],'format':'spz','gaussian_count':meta['gaussian_count'],'files':files})
                except Cancelled:
                    with lock:set_terminal(j,'cancelled')
                except Exception:
                    LOG.exception('Generator job %s failed',j['id'])
                    with lock:set_terminal(j,'cancelled' if j['cancel'].is_set() else 'failed','generation_failed' if not j['cancel'].is_set() else None)
                finally:
                    # Retain only successful assets; no original image or large
                    # upstream previews after inference ends.
                    with lock:
                        if jobs.get(j['id']) is j and work.is_dir():
                            keep={v[0] for v in ASSETS.values()} if j['status']=='completed' else set()
                            for p in work.iterdir():
                                if p.name not in keep:
                                    if p.is_dir():shutil.rmtree(p,ignore_errors=True)
                                    else:p.unlink(missing_ok=True)
        finally:engine.close()

    @asynccontextmanager
    async def lifespan(app):
        thread=threading.Thread(target=run,name='generator-engine',daemon=True);thread.start()
        try:yield
        finally:
            stop.set();wake.set()
            with lock:
                for j in jobs.values():j['cancel'].set()
            thread.join(timeout=10)
            if not thread.is_alive():spool.cleanup()
            else:LOG.warning('Inference still stopping; terminate the service process to release CUDA')

    app=FastAPI(title='GaussianSplat Generator API',version='1',lifespan=lifespan,redoc_url=None)
    app.add_middleware(BodyLimit,limit=MAX_INPUT+1024**2,api_key=token)
    def auth(authorization:str=Header('')):
        if not hmac.compare_digest(authorization.encode(),('Bearer '+token).encode()):raise HTTPException(401,'Generator API key required',headers={'WWW-Authenticate':'Bearer'})
    @app.get('/health')
    def health():return {'status':'ok'}
    @app.get('/v1/info',dependencies=[Depends(auth)])
    def info():return {'api':API_VERSION,'result_ttl_seconds':ttl,'max_pending':MAX_PENDING,'models':[model_info(model)]}
    @app.get('/v1/models',dependencies=[Depends(auth)])
    def models():return {'items':[model_info(model)]}
    @app.post('/v1/jobs',status_code=202,dependencies=[Depends(auth)])
    def submit(job_id:uuid.UUID=Form(...),model_id:str=Form(...,alias='model'),image:UploadFile=File(...),
               gaussians:int=Form(262144),seed:int=Form(42),background:str=Form('auto'),margin:float=Form(.10),projection:str=Form('perspective')):
        if model_id!=model:raise HTTPException(422,'Model unavailable')
        try:params=parameters(model,gaussians,seed,background,margin,projection)
        except ValueError as e:raise HTTPException(422,str(e)) from None
        id=str(job_id)
        with tempfile.TemporaryDirectory(dir=base,prefix='input-') as tmp:
            work=Path(tmp);p=work/'input.image';copy_upload(image,p,MAX_INPUT)
            try:validate_image(p,params)
            except (OSError,ValueError,SyntaxError,Image.DecompressionBombError,Image.DecompressionBombWarning):raise HTTPException(422,'Invalid input image') from None
            with p.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
            with lock:
                expire()
                if id in jobs:
                    j=jobs[id]
                    if j['digest']!=digest or j['params']!=params:raise HTTPException(409,'Job ID already used with different input')
                    return public(j)
                if len(jobs)>=MAX_JOBS or sum(j['status'] not in TERMINAL for j in jobs.values())>=MAX_PENDING:raise HTTPException(429,'Generator capacity reached')
                now=time.time();work.rename(base/id)
                j=dict(id=id,model=model,params=params,digest=digest,status='queued',phase='queued',created_at=now,updated_at=now,error=None,result=None,cancel=threading.Event())
                jobs[id]=j;wake.set();return public(j)
    @app.get('/v1/jobs/{id}',dependencies=[Depends(auth)])
    def details(id:uuid.UUID):
        with lock:expire();return public(get(id))
    @app.post('/v1/jobs/{id}/cancel',dependencies=[Depends(auth)])
    def cancel(id:uuid.UUID):
        with lock:
            j=get(id)
            if j['status'] not in TERMINAL:
                j['cancel'].set()
                if j['status']=='queued':
                    set_terminal(j,'cancelled');(base/str(id)/'input.image').unlink(missing_ok=True)
            return public(j)
    @app.get('/v1/jobs/{id}/{asset}',dependencies=[Depends(auth)])
    def download(id:uuid.UUID,asset:str):
        role='content' if asset=='result' else asset
        with lock:
            j=get(id)
            if j['status']!='completed':raise HTTPException(409,'Result not ready')
            if role not in j['result']['files']:raise HTTPException(404,'Asset not found')
            name,_,media=ASSETS[role];p=base/str(id)/name
            # Open while holding the lock; deletion cannot invalidate the open
            # descriptor on Linux (the supported deployment platform).
            from fastapi.responses import StreamingResponse
            f=p.open('rb');length=p.stat().st_size
        def stream():
            with f:
                while b:=f.read(1024**2):yield b
        return StreamingResponse(stream(),media_type=media,headers={'Content-Length':str(length),'ETag':'"'+j['result']['files'][role]['sha256']+'"','Cache-Control':'no-store, no-transform'})
    @app.delete('/v1/jobs/{id}',dependencies=[Depends(auth)])
    def delete(id:uuid.UUID):
        with lock:
            j=get(id)
            if j['status'] not in TERMINAL:raise HTTPException(409,'Job still active')
            shutil.rmtree(base/str(id),ignore_errors=True);del jobs[str(id)]
        return {'deleted':str(id)}
    return app


def add_args(p):
    p.add_argument('--generator',choices=tuple(MODELS),default='idol');p.add_argument('--host',default='127.0.0.1');p.add_argument('--port',type=int,default=None)
    p.add_argument('--fixture',type=Path);p.add_argument('--idle-seconds',type=int,default=300);p.add_argument('--mock-delay',type=float,default=0)
    p.add_argument('--unisharp-root',type=Path);p.add_argument('--checkpoint',type=Path);p.add_argument('--accept-unisharp-noncommercial',action='store_true')


def run_args(args):
    if not 0<=args.idle_seconds<=86400 or not 0<=args.mock_delay<=300:raise ValueError('Invalid generator timings')
    logging.basicConfig(level=logging.INFO)
    adapter=None
    if args.generator=='unisharp':
        from generators.unisharp.runner import UniSharp
        adapter=UniSharp(args.unisharp_root,args.checkpoint,args.accept_unisharp_noncommercial)
    engine=Engine(args.generator,args.cache,args.fixture,args.idle_seconds,args.mock_delay,adapter)
    import uvicorn
    uvicorn.run(create_app(engine,os.environ.get('GS_GENERATOR_KEY','')),host=args.host,port=args.port or (8102 if args.generator in ('unisharp','mock-scene') else 8101),workers=1,limit_concurrency=16,proxy_headers=False)
