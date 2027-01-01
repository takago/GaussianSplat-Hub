"""Durable content-server jobs, dispatched to optional standalone generators.

Single content-server process; no worker-facing inbound API. Local and remote
UUIDs are independent for server-issued job IDs. Catalogue publication and local completion share a transaction.
"""
from contextlib import asynccontextmanager, closing
import hmac
import json
import logging
import re
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path
import httpx
from fastapi import Depends, File, Form, HTTPException, UploadFile, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from PIL import Image
from .formats import inspect_spz, inspect_glb, inspect_camera, FormatError
from .generator_protocol import (ASSETS, MAX_INPUT, MAX_JOBS, MAX_PENDING, CATALOG_MODELS as MODELS, MOCKS,
                                 PHASES, TERMINAL, parameters, validate_image, model_info, art_job_parameters,
                                 TEXT_MODELS, CIRCLE_MODELS, QUALITY_BUDGETS, MAX_ART_RESULT)
from .ai_services import AIClient, AIError, assigned, validate_generated_image
from .ai_schema import upgrade as upgrade_ai_schema, upgrade_generator_registry
from .generator_client import GeneratorClient, ProtocolError, TLSConfigError, connection_error, validate_origin, validate_key, validate_remote_id
from .generator_registry import Registry, invalidate
from .content_edit import ensure_unique, validate_name, generated_name

LOG=logging.getLogger('gs-dispatch')


class ServiceDiscovery(BaseModel):
    url:str=Field(max_length=512)
    api_key:str=Field(min_length=24,max_length=512)
    allow_http:bool=False
    verify_tls:bool=True


class ServiceRegistration(BaseModel):
    name:str=Field(min_length=1,max_length=100)
    url:str=Field(max_length=512)
    model:str|None=Field(default=None,max_length=32)
    api_key:str=Field(min_length=24,max_length=512)
    allow_http:bool=False
    verify_tls:bool=True
    accept_noncommercial:bool=False


class ServiceEdit(BaseModel):
    name:str=Field(min_length=1,max_length=100)
    url:str=Field(max_length=512)
    api_key:str|None=Field(default=None,min_length=24,max_length=512,repr=False,json_schema_extra={'writeOnly':True})
    allow_http:bool=False
    verify_tls:bool|None=None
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
    if 'accept_nc' not in cols_service:
        c.execute('ALTER TABLE generation_services ADD COLUMN accept_nc INTEGER NOT NULL DEFAULT 0')
        c.execute("UPDATE generation_services SET accept_nc=1 WHERE model='unisharp'")
    upgrade_generator_registry(c)
    c.execute('CREATE INDEX IF NOT EXISTS jobs_dispatch ON jobs(service_id,status,created)')
    # Old leases have no meaning in Generator API v1. Keep old columns on
    # upgraded databases (no destructive schema rewrite); new DBs omit them.
    c.execute("UPDATE jobs SET status='failed',phase='failed',error='legacy_pull_job',updated=? "
              "WHERE service_id IS NULL AND status IN ('queued','running')", (time.time(),))
    if 'lease' in cols:
        c.execute('UPDATE jobs SET lease=NULL WHERE service_id IS NULL')
    upgrade_ai_schema(c)
    # A paid image request interrupted by restart cannot be safely retried.
    c.execute("UPDATE jobs SET status='failed',phase='failed',error='image_submission_uncertain',updated=? WHERE status='queued' AND ai_state='working'",(time.time(),))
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
    wake=threading.Event();stop=threading.Event();dispatch_lock=threading.Lock()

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
        out={'id':r['id'],'service_id':r['service_id'],'generator':r['generator'],'name':r['name'],'parameters':json.loads(r['params']),
                'status':r['status'],'phase':r['phase'],'created_at':r['created'],'updated_at':r['updated'],'error':r['error'],
                'result':result}
        if r['source_prompt'] is not None:out['source']={'prompt':r['source_prompt'],'image_prompt':r['image_prompt'],'image_service_id':r['ai_service_id'],'llm_service_id':r['ai_llm_id'],'image_ready':r['ai_state']=='ready'}
        return out
    def filter_models(models,accept_noncommercial):
        return {k:v for k,v in models.items() if (cfg.enable_mock or not v['mock']) and (accept_noncommercial or not v['noncommercial'])}
    def allowed_models(r,models):
        return filter_models(models,r['accept_nc'])
    def client(s):return GeneratorClient(s['url'],s['api_key'],bool(s['allow_http']),verify_tls=bool(s['verify_tls']))
    registry=Registry(connect,client,allowed_models)
    def service_public(r):
        models,state=registry.read(r)
        base={'id':r['id'],'name':r['name'],'url':r['url'],'model':None if r['model']=='*' else r['model'],
              'allow_http':bool(r['allow_http']),'verify_tls':bool(r['verify_tls']),'accept_noncommercial':bool(r['accept_nc']),**state}
        if r['model']=='*':
            return {**base,'models':list((models or {}).values()),'available':bool(models),'registered':True}
        capability=model_info(r['model'])
        schema=(models or {}).get(r['model'],{}).get('parameters')
        permitted=bool(allowed_models(r,{r['model']:capability}))
        return {**base,'kind':capability['kind'],'input':capability['input'],'format':capability['format'],
                'mock':capability['mock'],'noncommercial':capability['noncommercial'],'parameters':schema,
                'registered':True,'available':permitted and (models is None or r['model'] in models) and (capability['input']=='image' or schema is not None)}
    def refresh_registry_once():
        with closing(connect()) as c:
            rows=c.execute('SELECT * FROM generation_services ORDER BY id').fetchall()
        for s in rows:
            if stop.is_set():break
            if s['model'] in MOCKS and not cfg.enable_mock:continue
            if registry.due(s):registry.refresh(s)
    app.state.refresh_registry_once=refresh_registry_once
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
                name=generated_name(g,r['name'])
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
                    with registry.lock(s):
                        models=registry.discover(s,remote)
                        registry.record(s,'online',models=models)
                        if r['generator'] not in models:
                            finish_error(id,'generator_model_unavailable');return
                        schema=models[r['generator']].get('parameters')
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
                registry.record(s,'online')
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
            registry.record(s,'error',error='generator_http_'+str(code))
            if code==404 and r['remote_accepted']:finish_error(id,'remote_job_lost')
            elif code in (400,401,403,404,409,413,415,422) or 300<=code<400:finish_error(id,'remote_rejected')
            # Busy or transient server errors retry the same UUID until timeout.
        except httpx.HTTPError as e:
            status,error=connection_error(e);registry.record(s,status,error=error)
        except TLSConfigError:
            registry.record(s,'error',error='generator_tls_trust_failed');finish_error(id,'generator_tls_trust_failed')
        except (ProtocolError,FormatError,ValueError,KeyError,TypeError,IndexError,OverflowError,Image.DecompressionBombError):
            registry.record(s,'error',error='incompatible_generator_api');finish_error(id,'invalid_remote_result')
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
                        r=c.execute("SELECT * FROM jobs WHERE service_id=? AND status='queued' AND (ai_state IS NULL OR ai_state='ready') ORDER BY created,id LIMIT 1",(s['id'],)).fetchone()
                        if r:
                            now=time.time();c.execute("UPDATE jobs SET status='running',phase='preparing',deadline=?,updated=? WHERE id=?",(now+cfg.job_timeout_seconds,now,r['id']));r=get(c,r['id'])
                    pending=c.execute('SELECT * FROM jobs WHERE service_id=? AND cleanup=1 ORDER BY updated LIMIT 1',(s['id'],)).fetchone();c.commit()
                if pending:process(pending,s)
                if r:process(r,s)
        finally:dispatch_lock.release()
    # Independent image preparation worker. Never wait on an external AI request
    # while the existing generator dispatcher is polling registered services.
    ai_lock=threading.Lock(); ai_wake=threading.Event()
    def prepare_image_once():
        if not ai_lock.acquire(blocking=False):return
        try:
            with closing(connect()) as c:
                c.execute('BEGIN IMMEDIATE')
                r=c.execute("SELECT * FROM jobs WHERE status='queued' AND ai_state='pending' ORDER BY created,id LIMIT 1").fetchone()
                if r is None:return
                id=r['id']
                if time.time()-r['created']>=cfg.job_timeout_seconds:
                    c.execute("UPDATE jobs SET status='failed',phase='failed',error='queue_timeout',updated=? WHERE id=?",(time.time(),id));c.commit();return
                s=c.execute('SELECT * FROM ai_services WHERE id=?',(r['ai_service_id'],)).fetchone()
                llm=c.execute('SELECT * FROM ai_services WHERE id=?',(r['ai_llm_id'],)).fetchone() if r['ai_llm_id'] else None
                c.execute("UPDATE jobs SET ai_state='working',phase='image_generating',updated=? WHERE id=?",(time.time(),id));c.commit()
            try:
                if s is None or (r['ai_llm_id'] and llm is None):raise AIError('ai_service_missing')
                params=json.loads(r['params']);panorama=params.get('projection')=='panorama';prompt=r['source_prompt']
                if s['kind'] != ('panorama' if panorama else 'image'):
                    raise AIError('ai_service_kind_mismatch')
                if llm is not None:
                    with AIClient(llm) as ai:prompt=ai.refine(prompt,panorama)
                with closing(connect()) as c:
                    c.execute('BEGIN IMMEDIATE');current=c.execute('SELECT status,ai_state FROM jobs WHERE id=?',(id,)).fetchone()
                    if current is None or current['status']!='queued' or current['ai_state']!='working' or stop.is_set():return
                    c.execute('UPDATE jobs SET image_prompt=?,updated=? WHERE id=?',(prompt,time.time(),id));c.commit()
                with AIClient(s) as ai:data=ai.image(prompt)
                with tempfile.TemporaryDirectory(dir=root,prefix='ai-image-') as tmp:
                    p=Path(tmp)/'input.image';p.write_bytes(data)
                    validate_generated_image(p, s)
                    with closing(connect()) as c:
                        c.execute('BEGIN IMMEDIATE');current=c.execute('SELECT status,ai_state,created FROM jobs WHERE id=?',(id,)).fetchone()
                        if current is None or current['status']!='queued' or current['ai_state']!='working' or stop.is_set():return
                        if time.time()-current['created']>=cfg.job_timeout_seconds:
                            c.execute("UPDATE jobs SET status='failed',phase='failed',error='queue_timeout',updated=? WHERE id=?",(time.time(),id));c.commit();return
                        # File is visible to the dispatcher only after commit. If a
                        # crash occurs before commit, restart marks the request uncertain.
                        p.replace(root/id/'input.image')
                        c.execute("UPDATE jobs SET ai_state='ready',phase='queued',updated=? WHERE id=?",(time.time(),id));c.commit();wake.set()
            except (AIError,OSError,ValueError,SyntaxError,Image.DecompressionBombError,Image.DecompressionBombWarning) as e:
                # Only our own fixed error codes, never provider body or credentials.
                code=str(e) if isinstance(e,AIError) and re.fullmatch(r'[a-z_]{1,64}',str(e)) else 'invalid_generated_image'
                finish_error(id,code)
            except Exception:
                LOG.error('Image preparation failed for %s',id);finish_error(id,'image_preparation_failed')
        finally:ai_lock.release()
    app.state.prepare_image_once=prepare_image_once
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
            def ai_loop():
                while not stop.is_set():
                    try:prepare_image_once()
                    except Exception:LOG.error('AI preparation iteration failed')
                    ai_wake.wait(1);ai_wake.clear()
            thread=threading.Thread(target=loop,name='gs-dispatch',daemon=True);thread.start()
            ai_thread=threading.Thread(target=ai_loop,name='gs-image-preparation',daemon=True);ai_thread.start()
            def registry_loop():
                while not stop.is_set():
                    try:refresh_registry_once()
                    except Exception:LOG.error('Generator discovery iteration failed')
                    stop.wait(2)
            registry_thread=threading.Thread(target=registry_loop,name='gs-generator-discovery',daemon=True);registry_thread.start()
            try:yield
            finally:
                stop.set();wake.set();ai_wake.set();thread.join(timeout=3);ai_thread.join(timeout=3);registry_thread.join(timeout=3)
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
            with GeneratorClient(url,key,req.allow_http,verify_tls=req.verify_tls) as remote:items=remote.discover().values()
            return {'items':[m for m in items if cfg.enable_mock or not m['mock']]}
        except (httpx.HTTPError,OSError):raise HTTPException(502,'Generator connection or TLS trust failed') from None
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
                with GeneratorClient(url,key,req.allow_http,verify_tls=req.verify_tls) as remote:models=remote.discover()
            except (httpx.HTTPError,OSError):raise HTTPException(502,'Generator connection or TLS trust failed') from None
            except (ProtocolError,ValueError):raise HTTPException(422,'Incompatible Generator API') from None
            models=filter_models(models,req.accept_noncommercial)
            if not models:raise HTTPException(422,'No permitted supported models (check license and capability)')
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE')
            existing=c.execute('SELECT * FROM generation_services WHERE url=? ORDER BY id',(url,)).fetchall()
            if req.model is None:
                if any(not hmac.compare_digest(x['api_key'],key) or bool(x['allow_http'])!=req.allow_http or bool(x['verify_tls'])!=req.verify_tls for x in existing):
                    raise HTTPException(409,'Existing registration has different credentials or HTTP policy')
                if any(x['model']=='*' for x in existing):raise HTTPException(409,'Service already registered; refresh its models')
                if existing:
                    # Consolidate old per-model registrations, preserving job and content IDs.
                    ids=[x['id'] for x in existing];id=ids[0]
                    if any(c.execute("SELECT 1 FROM jobs WHERE service_id=? AND (status IN ('queued','running') OR cleanup=1)",(sid,)).fetchone() for sid in ids):
                        raise HTTPException(409,'Finish active jobs and remote cleanup before consolidating')
                    if any(x['accept_nc'] for x in existing) and not req.accept_noncommercial:raise HTTPException(422,'Accept existing UniSHARP non-commercial license first')
                    for sid in ids[1:]:
                        c.execute('UPDATE jobs SET service_id=? WHERE service_id=?',(id,sid));invalidate(c,sid);c.execute('DELETE FROM generation_services WHERE id=?',(sid,))
                    invalidate(c,id)
                    c.execute("UPDATE generation_services SET model='*',name=?,accept_nc=?,config_revision=config_revision+1 WHERE id=?",(req.name.strip(),int(req.accept_noncommercial),id))
                else:
                    if c.execute('SELECT count(*) FROM generation_services').fetchone()[0]>=16:raise HTTPException(429,'Too many generation services')
                    id=str(uuid.uuid4());c.execute('INSERT INTO generation_services (id,name,url,model,api_key,allow_http,accept_nc,verify_tls) VALUES (?,?,?,?,?,?,?,?)',(id,req.name.strip(),url,'*',key,int(req.allow_http),int(req.accept_noncommercial),int(req.verify_tls)))
            else:
                if c.execute('SELECT count(*) FROM generation_services').fetchone()[0]>=16:raise HTTPException(429,'Too many generation services')
                if any(x['model'] in ('*',req.model) for x in existing):raise HTTPException(409,'Service already registered')
                id=str(uuid.uuid4());c.execute('INSERT INTO generation_services (id,name,url,model,api_key,allow_http,accept_nc,verify_tls) VALUES (?,?,?,?,?,?,?,?)',(id,req.name.strip(),url,req.model,key,int(req.allow_http),int(req.accept_noncommercial),int(req.verify_tls)))
            c.commit();row=get_service(c,id)
        if req.model is None:registry.record(row,'online',models=models)
        return service_public(row)
    @app.post('/v1/services/{id}/settings',dependencies=[Depends(authorize)])
    def edit_service(id:uuid.UUID,req:ServiceEdit):
        # Never change a connection while the dispatcher owns it or remote
        # cleanup is pending. Keep historical job IDs and model kind intact.
        if not dispatch_lock.acquire(blocking=False):raise HTTPException(409,'Dispatcher busy; retry after jobs finish')
        try:
            with closing(connect()) as c:
                c.execute('BEGIN IMMEDIATE');old=get_service(c,id)
                if old['model'] in MOCKS and not cfg.enable_mock:raise HTTPException(422,'Mock generation is test-only; remove registration')
                if c.execute("SELECT 1 FROM jobs WHERE service_id=? AND (status IN ('queued','running') OR cleanup=1)",(str(id),)).fetchone():raise HTTPException(409,'Finish active jobs and remote cleanup before editing')
                try:
                    url=validate_origin(req.url,req.allow_http)
                    verify_tls=bool(old['verify_tls']) if req.verify_tls is None else req.verify_tls
                    if req.api_key is None and (url!=old['url'] or (old['verify_tls'] and not verify_tls)):raise ValueError('Re-enter generator key when changing the endpoint or disabling TLS verification')
                    key=validate_key(old['api_key'] if req.api_key is None else req.api_key)
                    if not req.name.strip() or hmac.compare_digest(key.encode(),cfg.api_key.encode()):raise ValueError('Use distinct generator key and nonblank name')
                    if old['model']=='unisharp' and not req.accept_noncommercial:raise ValueError('Accept UniSHARP non-commercial license first')
                except ValueError as e:raise HTTPException(422,str(e)) from None
                peers=c.execute('SELECT * FROM generation_services WHERE url=? AND id<>?',(url,str(id))).fetchall()
                if any(x['model']=='*' or old['model']=='*' or x['model']==old['model'] or x['api_key']!=key or bool(x['allow_http'])!=req.allow_http or bool(x['verify_tls'])!=verify_tls for x in peers):raise HTTPException(409,'Conflicting generator registration at this endpoint')
                changed=(url,key,int(req.allow_http),int(req.accept_noncommercial),int(verify_tls))!=(old['url'],old['api_key'],old['allow_http'],old['accept_nc'],old['verify_tls'])
                if changed:invalidate(c,str(id))
                c.execute('UPDATE generation_services SET name=?,url=?,api_key=?,allow_http=?,accept_nc=?,verify_tls=?,config_revision=config_revision+? WHERE id=?',(req.name.strip(),url,key,int(req.allow_http),int(req.accept_noncommercial),int(verify_tls),int(changed),str(id)))
                c.commit();row=get_service(c,id)
            return service_public(row)
        finally:dispatch_lock.release()
    @app.post('/v1/services/{id}/test',dependencies=[Depends(authorize)])
    def test_service(id:uuid.UUID):
        with closing(connect()) as c:s=get_service(c,id)
        if s['model'] in MOCKS and not cfg.enable_mock:raise HTTPException(422,'Mock generation is test-only; remove registration')
        registry.refresh(s,force=True)
        with closing(connect()) as c:return service_public(get_service(c,id))
    @app.delete('/v1/services/{id}',dependencies=[Depends(authorize)])
    def delete_service(id:uuid.UUID):
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE');get_service(c,id)
            if c.execute("SELECT 1 FROM jobs WHERE service_id=? AND status IN ('queued','running')",(str(id),)).fetchone():raise HTTPException(409,'Cancel active jobs before deleting service')
            invalidate(c,str(id));c.execute('DELETE FROM generation_services WHERE id=?',(str(id),));c.execute('UPDATE jobs SET cleanup=0 WHERE service_id=?',(str(id),));c.commit()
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
    image_fields={'image','gaussians','seed','background','margin','projection','source_prompt','refine_prompt'}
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
               source_prompt:str|None=Form(None,max_length=8192),refine_prompt:bool|None=Form(None),
               prompt:str|None=Form(None,max_length=8192),quality:str|None=Form(None,max_length=16),
               style:str|None=Form(None,max_length=16),text:str|None=Form(None,max_length=64),
               center_text:str|None=Form(None,max_length=64),repeat:int|None=Form(None),model:str|None=Form(None,max_length=32),fields:set=Depends(job_fields)):
        name=validate_name(name)
        with closing(connect()) as c:s=get_service(c,service_id)
        if s['model']=='*':
            if model not in MODELS:raise HTTPException(422,'Unsupported generation model')
            selected=model
        else:
            if model is not None and model!=s['model']:raise HTTPException(422,'Wrong model for service')
            selected=s['model']
        if selected in MOCKS and not cfg.enable_mock:raise HTTPException(422,'Mock generation is test-only')
        # Fast rejection before any discovery or paid/GPU work; repeated under
        # the final write transaction to reserve the name without a race.
        with closing(connect()) as c:ensure_unique(c,MODELS[selected]+'s',generated_name(selected,name))
        if s['model']=='*' or selected in TEXT_MODELS:
            available,state=registry.read(s)
            if registry.due(s,admission=True):
                available,state=registry.refresh(s)
            if state['connection']!='online':raise HTTPException(502,'Generator unavailable: '+(state['last_error'] or state['connection']))
            if selected not in (available or {}):raise HTTPException(422,'Selected model is not advertised by generator')
        else:
            # Preserve legacy explicit image registrations' durable offline queue.
            # The dispatcher probes before remote submission as in v0.7.1.
            available={}
        if not allowed_models(s,{selected:model_info(selected)}):raise HTTPException(422,'Model disabled or license not accepted')
        text_input=model_info(selected)['input']=='text'
        try:
            if text_input:
                allowed=free_fields|(circle_fields if selected in CIRCLE_MODELS else set())
                if fields-allowed:raise ValueError('Fields not allowed for text generation model')
                params=art_job_parameters(selected,prompt=prompt,quality=quality,seed=seed,
                                          style=style,text=text,center_text=center_text,repeat=repeat)
                schema=(available or {}).get(selected,{}).get('parameters')
                if schema is not None and set(params)-set(schema):raise ValueError('Parameters unavailable on generator; refresh connection')
            else:
                if fields-image_fields or (image is None)==(source_prompt is None):raise ValueError('Provide exactly one image or source_prompt')
                if 'refine_prompt' in fields and source_prompt is None:raise ValueError('Refinement requires source_prompt')
                if source_prompt is not None:
                    if not source_prompt.strip() or len(source_prompt.encode())>8192 or '\x00' in source_prompt:raise ValueError('Invalid source prompt')
                    if selected not in ('idol','unisharp','mock','mock-scene'):raise ValueError('Unsupported image generation pipeline')
                    if MODELS[selected]=='scene':projection='panorama'
                params=parameters(selected,gaussians,42 if seed is None else seed,background,margin,projection)
        except ValueError as e:raise HTTPException(422,str(e)) from None
        id=str(uuid.uuid4());folder=root/id;moved=False
        try:
            with tempfile.TemporaryDirectory(dir=root,prefix='submit-') as tmp:
                work=Path(tmp)
                if not text_input and source_prompt is None:
                    p=work/'input.image';copy_upload(image,p,MAX_INPUT)
                    try:validate_image(p,params)
                    except (OSError,ValueError,SyntaxError,Image.DecompressionBombError,Image.DecompressionBombWarning):raise HTTPException(422,'Invalid input image') from None
                with closing(connect()) as c:
                    c.execute('BEGIN IMMEDIATE');current_service=get_service(c,service_id)
                    if current_service['config_revision']!=s['config_revision']:raise HTTPException(409,'Generator settings changed; retry submission')
                    ensure_unique(c,MODELS[selected]+'s',generated_name(selected,name))
                    if c.execute('SELECT count(*) FROM jobs').fetchone()[0]>=MAX_JOBS or c.execute("SELECT count(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0]>=MAX_PENDING:raise HTTPException(429,'Job capacity reached')
                    ai=llm=None
                    if source_prompt is not None:
                        ai=assigned(c,'scene_image' if MODELS[selected]=='scene' else 'object_image')
                        if ai is None:raise HTTPException(503,'Configure the corresponding external image service first')
                        if refine_prompt is not False:
                            llm=assigned(c,'hub_llm')
                            if refine_prompt is True and llm is None:raise HTTPException(503,'Configure Hub LLM first or disable prompt refinement')
                    now=time.time();work.rename(folder);moved=True
                    c.execute('INSERT INTO jobs (id,generator,name,params,status,phase,created,updated,service_id,ai_state,ai_service_id,ai_llm_id,source_prompt) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(id,selected,name,json.dumps(params),'queued','queued',now,now,str(service_id),'pending' if ai is not None else None,ai['id'] if ai is not None else None,llm['id'] if llm is not None else None,source_prompt));c.commit();moved=False;wake.set();ai_wake.set();return public(get(c,id))
        finally:
            if moved:shutil.rmtree(folder,ignore_errors=True)
    @app.get('/v1/jobs',dependencies=[Depends(authorize)])
    def listing(limit:int=Query(100,ge=1,le=100),offset:int=Query(0,ge=0)):
        with closing(connect()) as c:return {'items':[public(r) for r in c.execute('SELECT * FROM jobs ORDER BY created DESC,id LIMIT ? OFFSET ?',(limit,offset))],'total':c.execute('SELECT count(*) FROM jobs').fetchone()[0]}
    @app.get('/v1/jobs/{id}',dependencies=[Depends(authorize)])
    def details(id:uuid.UUID):
        with closing(connect()) as c:return public(get(c,id))
    @app.get('/v1/jobs/{id}/input-image',dependencies=[Depends(authorize)])
    def input_image(id:uuid.UUID):
        with closing(connect()) as c:r=get(c,id)
        if r['ai_state']!='ready':raise HTTPException(404,'Generated input image unavailable')
        try:
            p=root/str(id)/'input.image'
            with p.open('rb') as f:data=f.read(MAX_INPUT+1)
        except OSError:raise HTTPException(404,'Generated input image unavailable') from None
        if not 0<len(data)<=MAX_INPUT:raise HTTPException(503,'Stored input image invalid')
        return Response(data,media_type='application/octet-stream',headers={'Cache-Control':'no-store','Content-Disposition':'attachment; filename="generated-input.image"','X-Content-Type-Options':'nosniff'})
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
