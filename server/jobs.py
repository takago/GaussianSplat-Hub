"""Durable content-server jobs, dispatched to optional standalone generators.

Single content-server process; no worker-facing inbound API. Local and remote
UUIDs are independent for server-issued job IDs. Catalogue publication and local completion share a transaction.
"""
from contextlib import asynccontextmanager, closing
import hmac
import json
import logging
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path
import httpx
from fastapi import Depends, File, Form, HTTPException, UploadFile, Query, Request
from pydantic import BaseModel, Field
from PIL import Image
from .formats import inspect_spz, inspect_glb, inspect_camera, FormatError
from .generator_protocol import (ASSETS, MAX_INPUT, MAX_JOBS, MAX_PENDING, CATALOG_MODELS as MODELS, MOCKS,
                                 PHASES, TERMINAL, parameters, validate_image, model_info, art_job_parameters,
                                 TEXT_MODELS, CIRCLE_MODELS, QUALITY_BUDGETS, MAX_ART_RESULT)
from .generator_client import GeneratorClient, ProtocolError, validate_origin, validate_key, validate_remote_id

LOG=logging.getLogger('gs-dispatch')


class ServiceDiscovery(BaseModel):
    url:str=Field(max_length=512)
    api_key:str=Field(min_length=24,max_length=512)
    allow_http:bool=False


class ServiceRegistration(BaseModel):
    name:str=Field(min_length=1,max_length=100)
    url:str=Field(max_length=512)
    model:str|None=Field(default=None,max_length=32)
    api_key:str=Field(min_length=24,max_length=512)
    allow_http:bool=False
    accept_noncommercial:bool=False


def initialize_job_schema(c):
    """Create the current schema; upgrade older databases without losing history."""
    c.execute('''CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY, generator TEXT NOT NULL, name TEXT NOT NULL,
        params TEXT NOT NULL, status TEXT NOT NULL, phase TEXT NOT NULL,
        created REAL NOT NULL, updated REAL NOT NULL, deadline REAL,
        error TEXT, result_count INTEGER, service_id TEXT,
        remote_accepted INTEGER NOT NULL DEFAULT 0,
        cleanup INTEGER NOT NULL DEFAULT 0)''')
    cols = {r[1] for r in c.execute('PRAGMA table_info(jobs)')}
    for name, kind in [('service_id', 'TEXT'),
                       ('remote_accepted', 'INTEGER NOT NULL DEFAULT 0'),
                       ('cleanup', 'INTEGER NOT NULL DEFAULT 0'),
                       ('remote_id', 'TEXT'), ('remote_policy', 'TEXT'),
                       ('submit_until', 'REAL')]:
        if name not in cols:
            c.execute(f'ALTER TABLE jobs ADD COLUMN {name} {kind}')
    c.execute('''CREATE TABLE IF NOT EXISTS generation_services (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL,
        model TEXT NOT NULL, api_key TEXT NOT NULL, allow_http INTEGER NOT NULL,
        UNIQUE(url,model))''')
    c.execute("UPDATE jobs SET remote_id=id,remote_policy='client' WHERE remote_accepted=1 AND remote_id IS NULL AND remote_policy IS NULL")
    if 'remote_policy' not in cols:
        # A pre-upgrade running job may already have sent the legacy client ID.
        c.execute("UPDATE jobs SET remote_policy='client' WHERE status='running' AND remote_accepted=0")
    cols_service={r[1] for r in c.execute('PRAGMA table_info(generation_services)')}
    if 'accept_nc' not in cols_service:c.execute('ALTER TABLE generation_services ADD COLUMN accept_nc INTEGER NOT NULL DEFAULT 0')
    c.execute("UPDATE generation_services SET accept_nc=1 WHERE model='unisharp'")
    c.execute('CREATE INDEX IF NOT EXISTS jobs_dispatch ON jobs(service_id,status,created)')
    # Old leases have no meaning in Generator API v1. Keep old columns on
    # upgraded databases (no destructive schema rewrite); new DBs omit them.
    c.execute("UPDATE jobs SET status='failed',phase='failed',error='legacy_pull_job',updated=? "
              "WHERE service_id IS NULL AND status IN ('queued','running')", (time.time(),))
    if 'lease' in cols:
        c.execute('UPDATE jobs SET lease=NULL WHERE service_id IS NULL')
    c.commit()


def install_jobs(app,cfg,connect,authorize,import_lock,stage,copy_upload,thumbnail_upload,build_manifest,publish):
    root=cfg.root/'jobs';root.mkdir(exist_ok=True,mode=0o700)
    if not 10<=cfg.job_timeout_seconds<=86400:raise RuntimeError('Invalid job timeout')
    with closing(connect()) as c:
        initialize_job_schema(c)
    if (cfg.root/'catalog.sqlite3').exists():
        # The catalogue now also contains generator credentials. Parent volume
        # must be private; ensure DB and SQLite sidecars aren't world readable.
        for suffix in ('','-wal','-shm'):
            p=cfg.root/('catalog.sqlite3'+suffix)
            if p.exists():p.chmod(0o600)
    seen={};capabilities={};discovered={};seen_lock=threading.Lock();wake=threading.Event();stop=threading.Event();dispatch_lock=threading.Lock()

    def get(c,id):
        r=c.execute('SELECT * FROM jobs WHERE id=?',(str(id),)).fetchone()
        if r is None:raise HTTPException(404,'Job not found')
        return r
    def get_service(c,id):
        r=c.execute('SELECT * FROM generation_services WHERE id=?',(str(id),)).fetchone()
        if r is None:raise HTTPException(404,'Generation service not found')
        return r
    def public(r):
        result=None
        if r['status']=='completed':
            # Historical job identity is stable; report the current catalogue kind
            # after a Scene/Object move (fall back to the original if deleted).
            with closing(connect()) as c:
                content=c.execute('SELECT kind FROM contents WHERE id=?',(r['id'],)).fetchone()
            result={'id':r['id'],'kind':content['kind'][:-1] if content else MODELS[r['generator']],
                    'format':model_info(r['generator'])['format'],'gaussian_count':r['result_count']}
        return {'id':r['id'],'service_id':r['service_id'],'generator':r['generator'],'name':r['name'],'parameters':json.loads(r['params']),
                'status':r['status'],'phase':r['phase'],'created_at':r['created'],'updated_at':r['updated'],'error':r['error'],
                'result':result}
    def filter_models(models,accept_noncommercial):
        return {k:v for k,v in models.items() if (cfg.enable_mock or not v['mock']) and (accept_noncommercial or not v['noncommercial'])}
    def allowed_models(r,models):
        return filter_models(models,r['accept_nc'])
    def service_public(r):
        if r['model']=='*':
            with seen_lock:
                status,last=seen.get(r['id'],('unknown',0));models,checked=discovered.get(r['id'],({},0))
            if time.monotonic()-last>60:status='unknown'
            available=status=='online' and time.monotonic()-checked<=60
            return {'id':r['id'],'name':r['name'],'url':r['url'],'model':None,'models':list(models.values()) if available else [],
                    'allow_http':bool(r['allow_http']),'online':status=='online','connection':status,'available':bool(models) and available}
        with seen_lock:
            status,last=seen.get(r['id'],('unknown',0))
            schema,checked=capabilities.get(r['id'],(None,0))
        if time.monotonic()-last>60:status='unknown'
        if time.monotonic()-checked>60 or status!='online':schema=None
        capability=model_info(r['model'])
        return {'id':r['id'],'name':r['name'],'url':r['url'],'model':r['model'],'kind':capability['kind'],
                'input':capability['input'],'format':capability['format'],
                'mock':capability['mock'],'noncommercial':capability['noncommercial'],'allow_http':bool(r['allow_http']),
                'online':status=='online','connection':status,'parameters':schema,
                'available':capability['input']=='image' or schema is not None}
    def observe(id,status,*,schema=None,models=None):
        with seen_lock:
            seen[id]=(status,time.monotonic())
            if models is not None:discovered[id]=(models,time.monotonic())
            elif status!='online':discovered.pop(id,None)
            if schema is not None:capabilities[id]=(schema,time.monotonic())
            elif status!='online':capabilities.pop(id,None)
    def client(s):return GeneratorClient(s['url'],s['api_key'],bool(s['allow_http']))
    def finish_error(id,code):
        with closing(connect()) as c:
            c.execute("UPDATE jobs SET status='failed',phase='failed',error=?,updated=?,cleanup=CASE WHEN status='running' THEN 1 ELSE cleanup END WHERE id=? AND status IN ('queued','running')",(code,time.time(),id));c.commit()
    def check_active(c,id):
        r=get(c,id)
        if r['status']!='running' or r['deadline']<=time.time():raise HTTPException(409,'Job no longer active')
        return r
    def cleanup(r,remote):
        # A cancelled uncertain server-issued POST has no safe address to cancel.
        # Never submit a new job to discover it; remote retention handles it.
        rid=r['remote_id'] or (r['id'] if r['remote_policy'] in (None,'client') else None)
        try:
            if rid is None:
                with closing(connect()) as c:
                    c.execute('UPDATE jobs SET cleanup=0 WHERE id=?',(r['id'],));c.commit()
                return
            state=remote.status(rid)
            if state.get('id')!=rid or state.get('model')!=r['generator']:raise ProtocolError('Mismatched cleanup identity')
            if state.get('status') not in TERMINAL:
                remote.cancel(rid);return
            remote.delete(rid)
        except httpx.HTTPStatusError as e:
            if e.response.status_code!=404:raise
        with closing(connect()) as c:
            c.execute('UPDATE jobs SET cleanup=0 WHERE id=?',(r['id'],));c.commit()
    def register_result(r,state,remote):
        desc=state.get('result');g=r['generator'];capability=model_info(g);fmt=capability['format']
        if not isinstance(desc,dict) or desc.get('kind')!=capability['kind'] or desc.get('format')!=fmt:raise ProtocolError('Wrong result kind or format')
        files=desc.get('files')
        if not isinstance(files,dict) or 'content' not in files or set(files)-set(ASSETS):raise ProtocolError('Unexpected assets')
        if 'camera' in files and (capability['kind']!='scene' or fmt!='spz'):raise FormatError('Camera requires SPZ Scene')
        if capability['input']=='text':
            content=files['content']
            if not isinstance(content,dict) or type(content.get('bytes')) is not int or not 0<content['bytes']<=MAX_ART_RESULT:raise ProtocolError('Text result size outside limit')
        locked=False
        try:
            with tempfile.TemporaryDirectory(dir=stage,prefix='generated-') as tmp:
                work=Path(tmp)
                for role,descriptor in files.items():
                    if not isinstance(descriptor,dict):raise ProtocolError('Invalid asset descriptor')
                    filename='model.'+fmt if role=='content' else ASSETS[role][0]
                    remote.download(r['remote_id'] or r['id'],role,descriptor,work/filename)
                if not import_lock.acquire(blocking=False):return
                locked=True
                meta=(inspect_glb if fmt=='glb' else inspect_spz)(work/('model.'+fmt));count=meta['gaussian_count'];mock=g in MOCKS
                if capability['input']=='text' and (meta['sh_degree']!=0 or (fmt=='glb' and not meta['animated'])):raise FormatError('Expected SH0 and animated GLB for text result')
                if type(desc.get('gaussian_count')) is not int or count!=desc['gaussian_count']:raise FormatError('Count mismatch')
                if capability['input']=='text' and count>QUALITY_BUDGETS[json.loads(r['params'])['quality']]:raise FormatError('GaussianArt quality budget exceeded')
                if g=='idol' and (count!=json.loads(r['params'])['gaussians'] or meta['sh_degree']!=0):raise FormatError('Idol output count or SH degree mismatch')
                if g=='unisharp' and meta['sh_degree']!=0:raise FormatError('UniSHARP output must be SH0')
                if 'camera' in files:
                    if MODELS[g]!='scene':raise FormatError('Camera requires Scene')
                    meta['camera_count']=inspect_camera(work/'model.cameras.json')
                if 'thumbnail' in files:
                    # Normalize untrusted remote thumbnails exactly as regular imports.
                    source=work/'thumbnail.png';source.rename(work/'remote-thumbnail')
                    with (work/'remote-thumbnail').open('rb') as f:thumbnail_upload(UploadFile(f,filename='thumbnail.png'),work)
                    (work/'remote-thumbnail').unlink()
                name=('[MOCK] '+r['name'])[:200] if mock else r['name']
                description='TEST ONLY: pre-existing SPZ fixture, not generated from input.' if mock else ('Generated by Idol.' if g=='idol' else 'Generated by UniSHARP (Insta360 Research; CC BY-NC 4.0 model). Source-centered RDF; camera is a virtual reference, not calibration. https://github.com/Insta360-Research-Team/UniSHARP')
                if capability['input']=='text':description='Generated by GaussianArt.'
                if 'thumbnail' in files and not mock and capability['input']=='image':description+=' Thumbnail is the prepared input, not a rendered view.'
                manifest=build_manifest(work,r['id'],MODELS[g]+'s',name,description,'mock,test-only' if mock else g+',generated','.'+fmt,meta)
                def commit(c):
                    check_active(c,r['id'])
                    c.execute("UPDATE jobs SET status='completed',phase='completed',result_count=?,updated=?,cleanup=1 WHERE id=?",(count,time.time(),r['id']))
                publish(work,manifest,commit)
        finally:
            if locked:import_lock.release()
    def process(r,s):
        id=r['id']
        try:
            with client(s) as remote:
                if r['status'] in TERMINAL:
                    cleanup(r,remote);return
                # Check again after cancellation or service deletion while waiting
                # on an earlier cleanup request. Publication rechecks transactionally.
                with closing(connect()) as c:
                    current=get(c,id)
                    if current['status']!='running':return
                if r['generator'] in MOCKS and not cfg.enable_mock:finish_error(id,'mock_disabled');return
                if r['deadline']<=time.time():finish_error(id,'remote_submission_uncertain' if r['remote_policy']=='server' and not r['remote_accepted'] else 'generation_timeout');return
                if not r['remote_accepted']:
                    schema=remote.probe(r['generator'])
                    params=json.loads(r['params'])
                    if r['generator'] in TEXT_MODELS:
                        if schema is None or set(params)-set(schema):
                            finish_error(id,'generator_parameters_unavailable');return
                    policy=getattr(remote,'job_id_policy','client')
                    if policy=='server' and r['generator'] not in TEXT_MODELS:raise ProtocolError('Unsupported image policy')
                    if r['remote_policy'] is not None and r['remote_policy']!=policy:
                        finish_error(id,'remote_policy_changed');return
                    until=r['submit_until'] or min(r['deadline'],time.time()+getattr(remote,'result_ttl',3600))
                    if time.time()>=until:
                        finish_error(id,'remote_submission_uncertain');return
                    with closing(connect()) as c:
                        c.execute('BEGIN IMMEDIATE');current=get(c,id)
                        if current['status']!='running':return
                        c.execute('UPDATE jobs SET remote_policy=?,submit_until=? WHERE id=?',(policy,until,id));c.commit()
                    observe(s['id'],'online',schema=schema)
                    state=remote.submit(id,r['generator'],params,root/id/'input.image')
                    if state.get('model')!=r['generator']:raise ProtocolError('Mismatched job identity')
                    rid=validate_remote_id(state.get('id'),policy,id)
                    with closing(connect()) as c:
                        c.execute('BEGIN IMMEDIATE')
                        if c.execute('SELECT 1 FROM jobs j JOIN generation_services s ON s.id=j.service_id WHERE s.url=? AND j.remote_id=? AND j.id<>?',(s['url'],rid,id)).fetchone():
                            raise ProtocolError('Remote ID reused for a different local job')
                        c.execute('UPDATE jobs SET remote_accepted=1,remote_id=? WHERE id=?',(rid,id));c.commit();r=get(c,id)
                else:
                    rid=validate_remote_id(r['remote_id'],r['remote_policy'] or 'client',id)
                    state=remote.status(rid)
                observe(s['id'],'online')
                if state.get('id')!=rid or state.get('model')!=r['generator']:raise ProtocolError('Mismatched job identity')
                status=state.get('status');phase=state.get('phase')
                if status=='completed':
                    with closing(connect()) as c:
                        c.execute("UPDATE jobs SET phase='registering',updated=? WHERE id=? AND status='running'",(time.time(),id));c.commit()
                    register_result(r,state,remote)
                elif status in ('queued','running') and phase in PHASES:
                    with closing(connect()) as c:
                        c.execute("UPDATE jobs SET phase=?,updated=? WHERE id=? AND status='running'",(phase,time.time(),id));c.commit()
                elif status in ('failed','cancelled'):
                    # Only accept documented, redacted codes; never expose provider errors.
                    reason=state.get('error')
                    safe=('llm_failed','invalid_design_or_output','generation_failed','timeout','result_capacity')
                    code='remote_'+status
                    if r['generator'] in TEXT_MODELS and status=='failed' and reason in safe:code='remote_'+reason
                    finish_error(id,code)
                else:raise ProtocolError('Invalid remote state')
        except httpx.HTTPStatusError as e:
            code=e.response.status_code
            observe(s['id'],'error')
            if code==404 and r['remote_accepted']:finish_error(id,'remote_job_lost')
            elif code in (400,401,403,404,409,413,415,422) or 300<=code<400:finish_error(id,'remote_rejected')
            # Busy or transient server errors retry the same UUID until timeout.
        except httpx.HTTPError:observe(s['id'],'offline')
        except (ProtocolError,FormatError,ValueError,KeyError,TypeError,IndexError,OverflowError,Image.DecompressionBombError):
            observe(s['id'],'error');finish_error(id,'invalid_remote_result')
        except HTTPException as e:
            if e.status_code==409 and e.detail=='Duplicate content name':finish_error(id,'duplicate_content_name')
            elif e.status_code!=409:finish_error(id,'registration_failed')
        except Exception:
            LOG.exception('Generation dispatch failed for %s',id);finish_error(id,'dispatch_failed')
    def dispatch_once():
        if not dispatch_lock.acquire(blocking=False):return
        try:
            with closing(connect()) as c:
                # Bound queue residence as well as active processing. An offline
                # service never blocks catalogue operations or other job admission.
                c.execute("UPDATE jobs SET status='failed',phase='failed',error='queue_timeout',updated=? WHERE status='queued' AND created<?",(time.time(),time.time()-cfg.job_timeout_seconds));c.commit()
                services=c.execute('SELECT * FROM generation_services ORDER BY id').fetchall()
            for s in services:
                if stop.is_set():break
                with closing(connect()) as c:
                    c.execute('BEGIN IMMEDIATE')
                    # One active job per registered service. Independent services
                    # may generate concurrently; no network I/O inside transaction.
                    r=c.execute("SELECT * FROM jobs WHERE service_id=? AND status='running' ORDER BY created LIMIT 1",(s['id'],)).fetchone()
                    if r is None:
                        r=c.execute("SELECT * FROM jobs WHERE service_id=? AND status='queued' ORDER BY created,id LIMIT 1",(s['id'],)).fetchone()
                        if r:
                            now=time.time();c.execute("UPDATE jobs SET status='running',phase='preparing',deadline=?,updated=? WHERE id=?",(now+cfg.job_timeout_seconds,now,r['id']));r=get(c,r['id'])
                    pending=c.execute('SELECT * FROM jobs WHERE service_id=? AND cleanup=1 ORDER BY updated LIMIT 1',(s['id'],)).fetchone();c.commit()
                if pending:process(pending,s)
                if r:process(r,s)
        finally:dispatch_lock.release()
    app.state.dispatch_once=dispatch_once
    prior_lifespan=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(app):
        def loop():
            while not stop.is_set():
                try:dispatch_once()
                except Exception:LOG.exception('Dispatcher iteration failed')
                wake.wait(1);wake.clear()
        async with prior_lifespan(app):
            thread=threading.Thread(target=loop,name='gs-dispatch',daemon=True);thread.start()
            try:yield
            finally:stop.set();wake.set();thread.join(timeout=3)
    app.router.lifespan_context=lifespan

    @app.get('/v1/services',dependencies=[Depends(authorize)])
    def services():
        with closing(connect()) as c:return {'items':[service_public(r) for r in c.execute('SELECT * FROM generation_services ORDER BY name,id')]}
    @app.post('/v1/services/discover',dependencies=[Depends(authorize)])
    def discover_service(req:ServiceDiscovery):
        # Explicit administrator action; never follow remote-provided origins.
        try:
            url=validate_origin(req.url,req.allow_http);key=validate_key(req.api_key)
            if hmac.compare_digest(key.encode(),cfg.api_key.encode()):raise ValueError('Use distinct generator key')
        except ValueError as e:raise HTTPException(422,str(e)) from None
        try:
            with GeneratorClient(url,key,req.allow_http) as remote:items=remote.discover().values()
            return {'items':[m for m in items if cfg.enable_mock or not m['mock']]}
        except httpx.HTTPError:raise HTTPException(502,'Generator connection failed') from None
        except (ProtocolError,ValueError):raise HTTPException(422,'Incompatible Generator API') from None
    @app.post('/v1/services',status_code=201,dependencies=[Depends(authorize)])
    def add_service(req:ServiceRegistration):
        if req.model is not None and (req.model not in MODELS or req.model in MOCKS and not cfg.enable_mock):raise HTTPException(422,'Unsupported or disabled generator')
        if req.model=='unisharp' and not req.accept_noncommercial:raise HTTPException(422,'Accept UniSHARP non-commercial license first')
        try:url=validate_origin(req.url,req.allow_http);key=validate_key(req.api_key)
        except ValueError as e:raise HTTPException(422,str(e)) from None
        if not req.name.strip() or hmac.compare_digest(key.encode(),cfg.api_key.encode()):raise HTTPException(422,'Use distinct generator key and nonblank name')
        if req.model is None:
            try:
                with GeneratorClient(url,key,req.allow_http) as remote:models=remote.discover()
            except httpx.HTTPError:raise HTTPException(502,'Generator connection failed') from None
            except (ProtocolError,ValueError):raise HTTPException(422,'Incompatible Generator API') from None
            models=filter_models(models,req.accept_noncommercial)
            if not models:raise HTTPException(422,'No permitted supported models (check license and capability)')
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE')
            existing=c.execute('SELECT * FROM generation_services WHERE url=? ORDER BY id',(url,)).fetchall()
            if req.model is None:
                if any(not hmac.compare_digest(x['api_key'],key) or bool(x['allow_http'])!=req.allow_http for x in existing):
                    raise HTTPException(409,'Existing registration has different credentials or HTTP policy')
                if any(x['model']=='*' for x in existing):raise HTTPException(409,'Service already registered; refresh its models')
                if existing:
                    # Consolidate old per-model registrations, preserving job and content IDs.
                    ids=[x['id'] for x in existing];id=ids[0]
                    if any(c.execute("SELECT 1 FROM jobs WHERE service_id=? AND (status IN ('queued','running') OR cleanup=1)",(sid,)).fetchone() for sid in ids):
                        raise HTTPException(409,'Finish active jobs and remote cleanup before consolidating')
                    if any(x['accept_nc'] for x in existing) and not req.accept_noncommercial:raise HTTPException(422,'Accept existing UniSHARP non-commercial license first')
                    for sid in ids[1:]:
                        c.execute('UPDATE jobs SET service_id=? WHERE service_id=?',(id,sid));c.execute('DELETE FROM generation_services WHERE id=?',(sid,))
                    c.execute("UPDATE generation_services SET model='*',name=?,accept_nc=? WHERE id=?",(req.name.strip(),int(req.accept_noncommercial),id))
                else:
                    if c.execute('SELECT count(*) FROM generation_services').fetchone()[0]>=16:raise HTTPException(429,'Too many generation services')
                    id=str(uuid.uuid4());c.execute('INSERT INTO generation_services (id,name,url,model,api_key,allow_http,accept_nc) VALUES (?,?,?,?,?,?,?)',(id,req.name.strip(),url,'*',key,int(req.allow_http),int(req.accept_noncommercial)))
            else:
                if c.execute('SELECT count(*) FROM generation_services').fetchone()[0]>=16:raise HTTPException(429,'Too many generation services')
                if any(x['model'] in ('*',req.model) for x in existing):raise HTTPException(409,'Service already registered')
                id=str(uuid.uuid4());c.execute('INSERT INTO generation_services (id,name,url,model,api_key,allow_http,accept_nc) VALUES (?,?,?,?,?,?,?)',(id,req.name.strip(),url,req.model,key,int(req.allow_http),int(req.accept_noncommercial)))
            c.commit();row=get_service(c,id)
        if req.model is None:observe(id,'online',models=models)
        return service_public(row)
    @app.post('/v1/services/{id}/test',dependencies=[Depends(authorize)])
    def test_service(id:uuid.UUID):
        with closing(connect()) as c:s=get_service(c,id)
        try:
            with client(s) as remote:
                if s['model']=='*':
                    models=allowed_models(s,remote.discover());observe(str(id),'online',models=models)
                else:
                    schema=remote.probe(s['model']);observe(str(id),'online',schema=schema)
        except httpx.HTTPError:observe(str(id),'offline')
        except (ProtocolError,ValueError):observe(str(id),'error')
        return service_public(s)
    @app.delete('/v1/services/{id}',dependencies=[Depends(authorize)])
    def delete_service(id:uuid.UUID):
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE');get_service(c,id)
            if c.execute("SELECT 1 FROM jobs WHERE service_id=? AND status IN ('queued','running')",(str(id),)).fetchone():raise HTTPException(409,'Cancel active jobs before deleting service')
            c.execute('DELETE FROM generation_services WHERE id=?',(str(id),));c.execute('UPDATE jobs SET cleanup=0 WHERE service_id=?',(str(id),));c.commit()
        with seen_lock:
            seen.pop(str(id),None);capabilities.pop(str(id),None);discovered.pop(str(id),None)
        return {'deleted':str(id)}
    @app.get('/v1/generators',dependencies=[Depends(authorize)])
    def generators():
        data=[]
        for s in services()['items']:
            if s['model'] is None:
                for m in s['models']:
                    data.append({**s,**m,'id':s['id'],'model':m['id'],'available':True})
            elif cfg.enable_mock or not s['mock']:data.append(s)
        return {'enabled':bool(data),'items':data}
    image_fields={'image','gaussians','seed','background','margin','projection'}
    free_fields={'prompt','quality','seed'}
    circle_fields={'style','text','center_text','repeat'}
    common_fields={'name','service_id','model'}
    async def job_fields(request:Request):
        # FastAPI's typed forms intentionally ignore extra fields. Inspect the
        # already parsed form to reject unknown/duplicate fields before admission.
        form=await request.form();names=[k for k,_ in form.multi_items()]
        if len(names)!=len(set(names)) or set(names)-(common_fields|image_fields|free_fields|circle_fields):
            raise HTTPException(422,'Unknown or duplicate generation fields')
        return set(names)-common_fields
    @app.post('/v1/jobs',status_code=202,dependencies=[Depends(authorize)])
    def submit(name:str=Form(...,min_length=1,max_length=200),service_id:uuid.UUID=Form(...),image:UploadFile|None=File(None),
               gaussians:int=Form(262144),seed:int|None=Form(None),background:str=Form('auto'),margin:float=Form(.10),projection:str=Form('perspective'),
               prompt:str|None=Form(None,max_length=8192),quality:str|None=Form(None,max_length=16),
               style:str|None=Form(None,max_length=16),text:str|None=Form(None,max_length=64),
               center_text:str|None=Form(None,max_length=64),repeat:int|None=Form(None),model:str|None=Form(None,max_length=32),fields:set=Depends(job_fields)):
        name=name.strip()
        if not name:raise HTTPException(422,'Invalid name')
        with closing(connect()) as c:s=get_service(c,service_id)
        if s['model']=='*':
            available={m['id']:m for m in service_public(s)['models']}
            if model not in MODELS:raise HTTPException(422,'Unsupported generation model')
            # A long editing session can outlive the capability cache. Refresh
            # on admission rather than discarding the user's input.
            if not available:
                try:
                    with client(s) as remote:available=allowed_models(s,remote.discover())
                    observe(s['id'],'online',models=available)
                except httpx.HTTPError:raise HTTPException(502,'Generator connection failed') from None
                except (ProtocolError,ValueError):raise HTTPException(422,'Incompatible Generator API') from None
            if model not in available:raise HTTPException(422,'Select an advertised model; refresh service first')
            selected=model
        else:
            if model is not None and model!=s['model']:raise HTTPException(422,'Wrong model for service')
            selected=s['model']
        if selected in MOCKS and not cfg.enable_mock:raise HTTPException(422,'Mock disabled')
        text_input=model_info(selected)['input']=='text'
        try:
            if text_input:
                allowed=free_fields|(circle_fields if selected in CIRCLE_MODELS else set())
                if fields-allowed:raise ValueError('Fields not allowed for text generation model')
                params=art_job_parameters(selected,prompt=prompt,quality=quality,seed=seed,
                                          style=style,text=text,center_text=center_text,repeat=repeat)
                schema=(available.get(selected,{}).get('parameters') if s['model']=='*' else service_public(s)['parameters'])
                if schema is not None and set(params)-set(schema):raise ValueError('Parameters unavailable on generator; refresh connection')
            else:
                if image is None or fields-image_fields:raise ValueError('Image generator requires image and image parameters')
                params=parameters(selected,gaussians,42 if seed is None else seed,background,margin,projection)
        except ValueError as e:raise HTTPException(422,str(e)) from None
        id=str(uuid.uuid4());folder=root/id;moved=False
        try:
            with tempfile.TemporaryDirectory(dir=root,prefix='submit-') as tmp:
                work=Path(tmp)
                if not text_input:
                    p=work/'input.image';copy_upload(image,p,MAX_INPUT)
                    try:validate_image(p,params)
                    except (OSError,ValueError,SyntaxError,Image.DecompressionBombError,Image.DecompressionBombWarning):raise HTTPException(422,'Invalid input image') from None
                with closing(connect()) as c:
                    c.execute('BEGIN IMMEDIATE');get_service(c,service_id)
                    if c.execute('SELECT count(*) FROM jobs').fetchone()[0]>=MAX_JOBS or c.execute("SELECT count(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0]>=MAX_PENDING:raise HTTPException(429,'Job capacity reached')
                    now=time.time();work.rename(folder);moved=True
                    c.execute('INSERT INTO jobs (id,generator,name,params,status,phase,created,updated,service_id) VALUES (?,?,?,?,?,?,?,?,?)',(id,selected,name,json.dumps(params),'queued','queued',now,now,str(service_id)));c.commit();moved=False;wake.set();return public(get(c,id))
        finally:
            if moved:shutil.rmtree(folder,ignore_errors=True)
    @app.get('/v1/jobs',dependencies=[Depends(authorize)])
    def listing(limit:int=Query(100,ge=1,le=100),offset:int=Query(0,ge=0)):
        with closing(connect()) as c:return {'items':[public(r) for r in c.execute('SELECT * FROM jobs ORDER BY created DESC,id LIMIT ? OFFSET ?',(limit,offset))],'total':c.execute('SELECT count(*) FROM jobs').fetchone()[0]}
    @app.get('/v1/jobs/{id}',dependencies=[Depends(authorize)])
    def details(id:uuid.UUID):
        with closing(connect()) as c:return public(get(c,id))
    @app.post('/v1/jobs/{id}/cancel',dependencies=[Depends(authorize)])
    def cancel(id:uuid.UUID):
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE');r=get(c,id)
            if r['status'] not in ('queued','running'):raise HTTPException(409,'Job already finished')
            c.execute("UPDATE jobs SET status='cancelled',phase='cancelled',error=CASE WHEN remote_policy='server' AND remote_id IS NULL THEN 'remote_submission_uncertain' ELSE error END,cleanup=CASE WHEN status='running' THEN 1 ELSE 0 END,updated=? WHERE id=?",(time.time(),str(id)));c.commit();wake.set();return public(get(c,id))
    @app.delete('/v1/jobs/{id}',dependencies=[Depends(authorize)])
    def delete(id:uuid.UUID):
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE');r=get(c,id)
            if r['status'] not in TERMINAL:raise HTTPException(409,'Cancel active job first')
            if r['cleanup']:raise HTTPException(409,'Remote cleanup pending; retry after generator reconnects or remove service')
            c.execute('DELETE FROM jobs WHERE id=?',(str(id),));c.commit()
        shutil.rmtree(root/str(id),ignore_errors=True);return {'deleted':str(id)}
