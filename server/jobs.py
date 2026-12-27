"""Durable, single-server pull queue. Worker credentials never grant catalogue access."""
from contextlib import closing
from pathlib import Path
import hmac, json, math, secrets, shutil, tempfile, time, uuid, warnings
from fastapi import Depends, File, Form, Header, HTTPException, UploadFile, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from PIL import Image
from .formats import inspect_spz, inspect_camera, FormatError, MAX_SPZ

MAX_INPUT=32*1024**2
MAX_PIXELS=32_000_000
MAX_JOBS=100
MAX_PENDING=16
PHASES=('preparing','loading','generating','encoding','registering')
TERMINAL=('completed','failed','cancelled')
SCENE_GENERATORS=('unisharp','mock-scene')
MOCK_GENERATORS=('mock','mock-scene')

def collection(generator):
    return 'scenes' if generator in SCENE_GENERATORS else 'objects'

class Claim(BaseModel):
    generator:str=Field(max_length=16)

class Update(BaseModel):
    phase:str=Field(max_length=32)

class Failure(BaseModel):
    code:str=Field(max_length=64)


def install_jobs(app,cfg,connect,authorize,import_lock,stage,copy_upload,thumbnail_upload,build_manifest,publish):
    root=cfg.root/'jobs';root.mkdir(exist_ok=True,mode=0o700)
    if not 10<=cfg.job_lease_seconds<=600 or cfg.job_timeout_seconds<cfg.job_lease_seconds:
        raise RuntimeError('Invalid job lease or timeout')
    with closing(connect()) as c:
        c.execute('''CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, generator TEXT NOT NULL, name TEXT NOT NULL,
            params TEXT NOT NULL, status TEXT NOT NULL, phase TEXT NOT NULL,
            created REAL NOT NULL, updated REAL NOT NULL, lease TEXT,
            lease_until REAL, deadline REAL, error TEXT, result_count INTEGER)''')
        c.execute('CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(generator,status,created)')
        # Never resume a potentially still-running GPU operation after server restart.
        c.execute("UPDATE jobs SET status='failed',phase='failed',error='server_restarted',lease=NULL,updated=? WHERE status='running'",(time.time(),));c.commit()
    seen={}
    def enabled():
        if not cfg.worker_token:raise HTTPException(503,'Generation disabled; configure GS_WORKER_TOKEN')
    def worker_auth(authorization:str=Header('')):
        a=authorization.split(' ',1)
        if not cfg.worker_token or len(a)!=2 or a[0].lower()!='bearer' or not hmac.compare_digest(a[1].encode(),cfg.worker_token.encode()):
            raise HTTPException(401,'Worker authentication required')
    def available_generators():
        return ['idol']+(['mock','mock-scene'] if cfg.enable_mock else [])+(['unisharp'] if cfg.enable_unisharp else [])
    def generator_ok(g):
        if g not in available_generators():raise HTTPException(422,'Generator unavailable')
    def expire(c):
        now=time.time()
        c.execute("UPDATE jobs SET status='failed',phase='failed',error='worker_timeout',lease=NULL,updated=? WHERE status='running' AND (lease_until<=? OR deadline<=?)",(now,now,now))
    def get(c,id):
        r=c.execute('SELECT * FROM jobs WHERE id=?',(str(id),)).fetchone()
        if r is None:raise HTTPException(404,'Job not found')
        return r
    def active(c,id,lease):
        r=get(c,id);now=time.time()
        if r['status']!='running' or not r['lease'] or not hmac.compare_digest(r['lease'].encode(),lease.encode()) or min(r['lease_until'],r['deadline'])<=now:
            raise HTTPException(409,'Job lease no longer active')
        return r
    def public(r):
        return {'id':r['id'],'generator':r['generator'],'name':r['name'],'parameters':json.loads(r['params']),
                'status':r['status'],'phase':r['phase'],'created_at':r['created'],'updated_at':r['updated'],'error':r['error'],
                'result':{'id':r['id'],'kind':collection(r['generator'])[:-1],'format':'spz','gaussian_count':r['result_count']} if r['status']=='completed' else None}
    def read_state(id):
        with closing(connect()) as c:
            expire(c);c.commit();return get(c,id)
    def touch(c,id,lease,phase=None):
        r=active(c,id,lease);now=time.time();seen[r['generator']]=now
        # Heartbeats never move progress backwards.
        current=r['phase'];next_phase=phase if phase in PHASES and PHASES.index(phase)>=PHASES.index(current) else current
        c.execute('UPDATE jobs SET phase=?,updated=?,lease_until=? WHERE id=?',(next_phase,now,min(now+cfg.job_lease_seconds,r['deadline']),str(id)))
        return r

    @app.get('/v1/generators',dependencies=[Depends(authorize)])
    def generators():
        return {'enabled':bool(cfg.worker_token),'items':[{'id':g,'online':time.time()-seen.get(g,0)<30,'mock':g in MOCK_GENERATORS,'kind':collection(g)[:-1]} for g in available_generators() if cfg.worker_token]}

    @app.post('/v1/jobs',status_code=202,dependencies=[Depends(authorize)])
    def submit(image:UploadFile=File(...),name:str=Form(...,min_length=1,max_length=200),generator:str=Form('idol'),
               gaussians:int=Form(262144),seed:int=Form(42),background:str=Form('auto'),margin:float=Form(.10),projection:str=Form('perspective')):
        enabled();generator_ok(generator);name=name.strip()
        scene=generator in SCENE_GENERATORS
        if not name or (scene and projection not in ('perspective','panorama')) or (not scene and (not 32768<=gaussians<=1048576 or gaussians%32 or not 0<=seed<2**63 or background not in ('auto','remove','keep') or not math.isfinite(margin) or not 0<=margin<=.40)):
            raise HTTPException(422,'Invalid generation parameters')
        id=str(uuid.uuid4());folder=root/id;moved=False
        try:
            with tempfile.TemporaryDirectory(dir=root,prefix='submit-') as temp:
                work=Path(temp);p=work/'input.image';copy_upload(image,p,MAX_INPUT)
                try:
                    with warnings.catch_warnings():
                        warnings.simplefilter('error',Image.DecompressionBombWarning)
                        with Image.open(p) as im:
                            if im.format not in ('PNG','JPEG','WEBP') or im.width*im.height>MAX_PIXELS or getattr(im,'n_frames',1)!=1:raise ValueError('Unsupported image')
                            im.verify()
                        if scene and projection=='panorama':
                            # Reopen: PNG getexif may load the image, invalidating verify().
                            with Image.open(p) as im:
                                orientation=im.getexif().get(274,1);w,h=im.size
                                if orientation in (5,6,7,8):w,h=h,w
                                if w!=2*h:raise ValueError('ERP must be 2:1')
                except (OSError,ValueError,SyntaxError,Image.DecompressionBombError,Image.DecompressionBombWarning):raise HTTPException(422,'Invalid single PNG/JPEG/WebP image') from None
                params=dict(projection=projection) if scene else dict(gaussians=gaussians,seed=seed,background=background,margin=margin)
                with closing(connect()) as c:
                    c.execute('BEGIN IMMEDIATE');expire(c)
                    if c.execute('SELECT count(*) FROM jobs').fetchone()[0]>=MAX_JOBS or c.execute("SELECT count(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0]>=MAX_PENDING:
                        raise HTTPException(429,'Job capacity reached; delete finished jobs or wait')
                    now=time.time();work.rename(folder);moved=True
                    c.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(id,generator,name,json.dumps(params),'queued','queued',now,now,None,None,None,None,None));c.commit();moved=False
                    return public(get(c,id))
        finally:
            if moved:shutil.rmtree(folder,ignore_errors=True)

    @app.get('/v1/jobs',dependencies=[Depends(authorize)])
    def listing(limit:int=Query(100,ge=1,le=100),offset:int=Query(0,ge=0)):
        with closing(connect()) as c:
            expire(c);c.commit();rows=c.execute('SELECT * FROM jobs ORDER BY created DESC,id LIMIT ? OFFSET ?',(limit,offset)).fetchall()
            return {'items':[public(r) for r in rows],'total':c.execute('SELECT count(*) FROM jobs').fetchone()[0]}

    @app.get('/v1/jobs/{id}',dependencies=[Depends(authorize)])
    def details(id:uuid.UUID):return public(read_state(id))

    @app.post('/v1/jobs/{id}/cancel',dependencies=[Depends(authorize)])
    def cancel(id:uuid.UUID):
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE');expire(c);r=get(c,id)
            if r['status'] not in ('queued','running'):raise HTTPException(409,'Job already finished')
            c.execute("UPDATE jobs SET status='cancelled',phase='cancelled',lease=NULL,updated=? WHERE id=?",(time.time(),str(id)));c.commit();return public(get(c,id))

    @app.delete('/v1/jobs/{id}',dependencies=[Depends(authorize)])
    def delete(id:uuid.UUID):
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE');expire(c);r=get(c,id)
            if r['status'] not in TERMINAL:raise HTTPException(409,'Cancel active job first')
            c.execute('DELETE FROM jobs WHERE id=?',(str(id),));c.commit()
        shutil.rmtree(root/str(id),ignore_errors=True)
        return {'deleted':str(id)}

    @app.post('/internal/worker/claim',dependencies=[Depends(worker_auth)],include_in_schema=False)
    def claim(req:Claim):
        generator_ok(req.generator);now=time.time();seen[req.generator]=now
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE');expire(c)
            # MVP: one active job per generator. Multiple pollers cannot claim same job.
            if c.execute("SELECT 1 FROM jobs WHERE generator=? AND status='running'",(req.generator,)).fetchone():c.commit();return {'job':None}
            r=c.execute("SELECT * FROM jobs WHERE generator=? AND status='queued' ORDER BY created,id LIMIT 1",(req.generator,)).fetchone()
            if r is None:c.commit();return {'job':None}
            lease=secrets.token_urlsafe(32);c.execute("UPDATE jobs SET status='running',phase='preparing',lease=?,lease_until=?,deadline=?,updated=? WHERE id=?",(lease,now+cfg.job_lease_seconds,now+cfg.job_timeout_seconds,now,r['id']));c.commit()
            return {'job':public(get(c,r['id'])),'lease':lease,'lease_seconds':cfg.job_lease_seconds}

    @app.get('/internal/worker/{id}/input',dependencies=[Depends(worker_auth)],include_in_schema=False)
    def input_image(id:uuid.UUID,x_gs_lease:str=Header('')):
        with closing(connect()) as c:active(c,id,x_gs_lease)
        p=root/str(id)/'input.image'
        if not p.is_file():raise HTTPException(410,'Input missing')
        return FileResponse(p,media_type='application/octet-stream')

    @app.post('/internal/worker/{id}/heartbeat',dependencies=[Depends(worker_auth)],include_in_schema=False)
    def heartbeat(id:uuid.UUID,req:Update,x_gs_lease:str=Header('')):
        if req.phase not in PHASES:raise HTTPException(422,'Invalid phase')
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE');touch(c,id,x_gs_lease,req.phase);c.commit();return {'active':True}

    @app.post('/internal/worker/{id}/fail',dependencies=[Depends(worker_auth)],include_in_schema=False)
    def fail(id:uuid.UUID,req:Failure,x_gs_lease:str=Header('')):
        code=req.code if req.code in ('generation_failed','input_failed','encoding_failed','upload_failed','worker_stopped') else 'generation_failed'
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE');active(c,id,x_gs_lease);c.execute("UPDATE jobs SET status='failed',phase='failed',error=?,lease=NULL,updated=? WHERE id=?",(code,time.time(),str(id)));c.commit()
        return {'failed':True}

    @app.post('/internal/worker/{id}/result',dependencies=[Depends(worker_auth)],include_in_schema=False)
    def result(id:uuid.UUID,model:UploadFile=File(...),thumbnail:UploadFile|None=File(None),camera:UploadFile|None=File(None),x_gs_lease:str=Header('')):
        with closing(connect()) as c:r=active(c,id,x_gs_lease)
        if not import_lock.acquire(blocking=False):raise HTTPException(503,'Server import busy; retry')
        try:
            with tempfile.TemporaryDirectory(dir=stage,prefix='generated-') as temp:
                work=Path(temp);output=work/'model.spz';copy_upload(model,output,MAX_SPZ);meta=inspect_spz(output)
                if r['generator']=='idol' and (meta['gaussian_count']!=json.loads(r['params'])['gaussians'] or meta['sh_degree']!=0):raise FormatError('Idol output count or SH degree mismatch')
                if thumbnail:thumbnail_upload(thumbnail,work)
                g=r['generator'];kind=collection(g);mock=g in MOCK_GENERATORS
                if camera:
                    if kind!='scenes':raise FormatError('Camera requires Scene')
                    cp=work/'model.cameras.json';copy_upload(camera,cp,4*1024**2);meta['camera_count']=inspect_camera(cp)
                if g=='unisharp' and meta['sh_degree']!=0:raise FormatError('UniSHARP output must be SH0')
                name=('[MOCK] '+r['name'])[:200] if mock else r['name']
                description='TEST ONLY: pre-existing SPZ fixture, not generated from the input image.' if mock else ('Generated by Idol.' if g=='idol' else 'Generated by UniSHARP (Insta360 Research; CC BY-NC 4.0 model). Source-centered RDF; optional camera is a virtual reference, not calibration. https://github.com/Insta360-Research-Team/UniSHARP')
                if thumbnail and not mock:description+=' Thumbnail is the prepared input, not a rendered view.'
                manifest=build_manifest(work,str(id),kind,name,description,'mock,test-only' if mock else g+',generated','.spz',meta)
                def finish(c):
                    active(c,id,x_gs_lease)
                    c.execute("UPDATE jobs SET status='completed',phase='completed',result_count=?,lease=NULL,updated=? WHERE id=?",(meta['gaussian_count'],time.time(),str(id)))
                publish(work,manifest,finish)
                return {'id':str(id),'gaussian_count':meta['gaussian_count']}
        except (FormatError,ValueError,KeyError,TypeError,IndexError,OverflowError,Image.DecompressionBombError) as e:raise HTTPException(422,'Invalid generated SPZ, camera or thumbnail') from None
        finally:import_lock.release()
