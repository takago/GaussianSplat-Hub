"""Pull worker for dev2. Mock uses a local existing SPZ, never executes Idol."""
import argparse
import json
import logging
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
from urllib.parse import urlsplit

import httpx
from .prepare import load_image, prepare, BackgroundRemover, MAX_IMAGE_BYTES
from .export_spz import encode
from server.formats import inspect_spz

LOG=logging.getLogger('gs-worker')

class LeaseLost(RuntimeError): pass

class WorkerClient:
    def __init__(self,base,token,allow_insecure_http=False,transport=None):
        u=urlsplit(base)
        if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or u.query or u.fragment or u.path not in ('','/'):
            raise ValueError('Worker server must be an HTTP(S) origin without credentials or path')
        if u.scheme=='http' and u.hostname not in ('localhost','127.0.0.1','::1') and not allow_insecure_http:
            raise ValueError('Use HTTPS or explicitly allow private development HTTP')
        if len(token)<24:raise ValueError('Set GS_WORKER_TOKEN (at least 24 characters)')
        self.client=httpx.Client(base_url=base.rstrip('/'),headers={'Authorization':'Bearer '+token},timeout=httpx.Timeout(60,connect=10),follow_redirects=False,trust_env=False,transport=transport)
    def close(self):self.client.close()
    def claim(self,generator):
        r=self.client.post('/internal/worker/claim',json={'generator':generator});r.raise_for_status();return r.json()
    def request(self,method,id,action,lease,**kwargs):
        r=self.client.request(method,f'/internal/worker/{id}/{action}',headers={'X-GS-Lease':lease},**kwargs)
        if r.status_code in (404,409,410):raise LeaseLost('Job no longer active')
        r.raise_for_status();return r
    def input(self,id,lease,dest):
        with self.client.stream('GET',f'/internal/worker/{id}/input',headers={'X-GS-Lease':lease}) as r:
            if r.status_code in (404,409,410):raise LeaseLost('Job no longer active')
            r.raise_for_status();n=0
            with dest.open('xb') as f:
                for b in r.iter_bytes():
                    n+=len(b)
                    if n>MAX_IMAGE_BYTES:raise ValueError('Input exceeds size limit')
                    f.write(b)
            if n==0:raise ValueError('Empty input')
    def heartbeat(self,id,lease,phase):return self.request('POST',id,'heartbeat',lease,json={'phase':phase})
    def failure(self,id,lease,code):return self.request('POST',id,'fail',lease,json={'code':code})
    def result(self,id,lease,model,thumb,camera=None):
        # Open files afresh for each retry (HTTP 503 means import lock busy).
        from contextlib import ExitStack
        with ExitStack() as stack:
            m=stack.enter_context(model.open('rb'));t=stack.enter_context(thumb.open('rb'))
            files={'model':('model.spz',m,'application/octet-stream'),'thumbnail':('thumbnail.png',t,'image/png')}
            if camera is not None:files['camera']=('model.cameras.json',stack.enter_context(camera.open('rb')),'application/json')
            return self.request('POST',id,'result',lease,files=files).json()

class Heartbeat:
    def __init__(self,client,id,lease,seconds):
        self.client=client;self.id=id;self.lease=lease;self.interval=max(1,min(5,seconds/3))
        self.phase='preparing';self.done=threading.Event();self.lost=threading.Event();self.lock=threading.Lock()
        self.thread=threading.Thread(target=self._loop,daemon=True)
    def __enter__(self):self.thread.start();return self
    def __exit__(self,*args):self.done.set();self.thread.join(timeout=65)
    def _beat(self):
        with self.lock:self.client.heartbeat(self.id,self.lease,self.phase)
    def _loop(self):
        while not self.done.wait(self.interval):
            try:self._beat()
            except LeaseLost:self.lost.set();return
            except httpx.HTTPError:LOG.warning('Heartbeat failed; will retry while lease is valid')
    def check(self):
        if self.lost.is_set():raise LeaseLost('Job cancelled or expired')
    def stage(self,phase):
        self.check()
        with self.lock:
            self.phase=phase
            self.client.heartbeat(self.id,self.lease,self.phase)

class Service:
    def __init__(self,client,generator,cache,fixture=None,idle_seconds=300,mock_delay=0,unisharp=None):
        self.client=client;self.generator=generator;self.cache=cache;self.fixture=fixture;self.idle_seconds=idle_seconds;self.mock_delay=mock_delay
        self.runner=None;self.remover=None;self.unisharp=unisharp;self.last_used=time.monotonic()
        if generator in ('mock','mock-scene'):
            if fixture is None:raise ValueError('Mock worker requires --fixture (existing SPZ v4)')
            inspect_spz(fixture)
        elif generator not in ('idol','unisharp') or fixture is not None:raise ValueError('Unsupported generator or fixture')
        if generator=='unisharp' and unisharp is None:raise ValueError('UniSHARP adapter required')
    def unload(self):
        if self.runner is not None:
            self.runner.close();self.runner=None;LOG.info('Idol model unloaded')
    def close(self):self.unload();self.remover=None
    def idle(self):
        if self.runner is not None and time.monotonic()-self.last_used>=self.idle_seconds:self.unload()
    def run_once(self):
        self.idle();claim=self.client.claim(self.generator)
        job=claim['job']
        if job is None:return False
        id=job['id'];lease=claim['lease'];params=job['parameters'];phase='input_failed'
        if job['generator']!=self.generator:raise RuntimeError('Unexpected job generator')
        LOG.info('Job %s (%s)',id,self.generator)
        try:
            with Heartbeat(self.client,id,lease,claim['lease_seconds']) as hb, tempfile.TemporaryDirectory(prefix='gs-worker-') as tmp:
                work=Path(tmp);source=work/'input.image';self.client.input(id,lease,source)
                start=time.perf_counter();image=load_image(source);model=work/'model.spz';thumb=work/'thumbnail.png';camera=None
                phase='generation_failed'
                if self.generator in ('mock','mock-scene'):
                    # Test-only: copy a known valid file, never suggest the image was reconstructed.
                    if self.generator=='mock-scene':
                        from generators.unisharp.runner import prepare_scene
                        prepared=prepare_scene(image,params['projection'])
                    else:prepared=prepare(image,background='keep',margin=params['margin'])
                    hb.stage('generating')
                    end=time.monotonic()+self.mock_delay
                    while time.monotonic()<end:
                        hb.check();time.sleep(min(.2,max(0,end-time.monotonic())))
                    hb.stage('encoding');shutil.copyfile(self.fixture,model)
                elif self.generator=='unisharp':
                    prepared=self.unisharp.generate(image,params['projection'],work,hb)
                    camera=work/'model.cameras.json'
                else:
                    if self.remover is None:self.remover=BackgroundRemover('u2net')
                    prepared=prepare(image,background=params['background'],margin=params['margin'],remove=self.remover)
                    hb.stage('loading')
                    os.environ['HF_HUB_OFFLINE']='1'
                    from .models import check_spz_revision
                    from .pipeline import IdolPipeline
                    check_spz_revision()
                    if self.runner is None:self.runner=IdolPipeline(self.cache)
                    load_s=self.runner.load();torch=self.runner.torch;torch.cuda.reset_peak_memory_stats()
                    hb.stage('generating');a,infer_s,transfer_s=self.runner.generate(prepared,params['gaussians'],params['seed'])
                    hb.stage('encoding');phase='encoding_failed';t=time.perf_counter();encode(a,model);del a
                    LOG.info('Idol metrics %s',json.dumps(dict(load_s=load_s,inference_s=infer_s,transfer_s=transfer_s,encode_s=time.perf_counter()-t,peak_cuda_allocated_bytes=torch.cuda.max_memory_allocated(),peak_cuda_reserved_bytes=torch.cuda.max_memory_reserved())))
                prepared.thumbnail((512,512));prepared.save(thumb)
                hb.stage('registering');phase='upload_failed'
                # Bounded retries for explicit busy responses only. No blind retry after
                # network ambiguity; server transaction guarantees no duplicate registration.
                for i in range(10):
                    hb.check()
                    try:result=self.client.result(id,lease,model,thumb,camera);break
                    except httpx.HTTPStatusError as e:
                        if e.response.status_code!=503 or i==9:raise
                        time.sleep(2)
                LOG.info('Registered %s, %d Gaussians, %.2fs',result['id'],result['gaussian_count'],time.perf_counter()-start)
        except LeaseLost:
            LOG.info('Job %s cancelled, expired or already finished; no result published by this attempt',id)
        except Exception:
            # Full traceback stays on the worker; API exposes only a bounded error code.
            LOG.exception('Job %s failed (%s)',id,phase)
            self.unload()
            try:self.client.failure(id,lease,phase)
            except (LeaseLost,httpx.HTTPError):LOG.warning('Could not report failure; check server job state')
        finally:
            self.last_used=time.monotonic()
            if self.idle_seconds==0:self.unload()
        return True
    def run(self,poll_seconds=2,once=False):
        try:
            while True:
                try:worked=self.run_once()
                except httpx.HTTPStatusError as e:
                    if e.response.status_code in (401,403,422):raise RuntimeError('Worker authentication or generator configuration rejected') from e
                    LOG.warning('Worker poll failed: HTTP %s',e.response.status_code);worked=False
                except httpx.HTTPError:LOG.warning('Worker poll failed: connection error');worked=False
                if once:return worked
                if not worked:time.sleep(poll_seconds)
        finally:self.close()

def add_args(p):
    p.add_argument('--server',default=os.environ.get('GS_WORKER_URL','http://127.0.0.1:8000'))
    p.add_argument('--generator',choices=('idol','mock','unisharp','mock-scene'),default='idol')
    p.add_argument('--fixture',type=Path,help='Existing SPZ v4 for TEST ONLY mock worker')
    p.add_argument('--allow-insecure-http',action='store_true',help='Private development network only')
    p.add_argument('--idle-seconds',type=int,default=300)
    p.add_argument('--poll-seconds',type=float,default=2)
    p.add_argument('--mock-delay',type=float,default=0,help='Test cancellation with a mock delay')
    p.add_argument('--unisharp-root',type=Path)
    p.add_argument('--checkpoint',type=Path)
    p.add_argument('--accept-unisharp-noncommercial',action='store_true')
    p.add_argument('--once',action='store_true',help='Claim and process at most one job')

def run_args(args):
    if not 0<=args.idle_seconds<=86400 or not .2<=args.poll_seconds<=10 or not 0<=args.mock_delay<=300:
        raise ValueError('Invalid worker timings')
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    logging.getLogger('httpx').setLevel(logging.WARNING)
    # Never pass the admin token to the server or log worker credentials.
    token=os.environ.get('GS_WORKER_TOKEN','')
    client=WorkerClient(args.server,token,args.allow_insecure_http)
    try:
        adapter=None
        if args.generator=='unisharp':
            from generators.unisharp.runner import UniSharp
            adapter=UniSharp(args.unisharp_root,args.checkpoint,args.accept_unisharp_noncommercial)
        worker=Service(client,args.generator,args.cache,args.fixture,args.idle_seconds,args.mock_delay,adapter)
        worker.run(args.poll_seconds,args.once)
    except KeyboardInterrupt:LOG.info('Worker stopped; active job will expire if not reported')
    finally:client.close()

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cache',type=Path,default=Path(os.environ.get('GS_IDOL_CACHE','~/.cache/gaussiansplat-idol')).expanduser())
    add_args(p);run_args(p.parse_args(argv))

if __name__=='__main__':main()
