"""Small single-process content catalogue; local staging, immutable payloads, signed manifests."""
from contextlib import asynccontextmanager, closing
from datetime import datetime, timezone
from pathlib import Path
import hashlib, hmac, importlib.util, io, json, os, secrets, shutil, sqlite3, subprocess, sys, tempfile, threading, uuid
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Query, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse, PlainTextResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from PIL import Image
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException as StarletteHTTPException
from .config import Config
from .formats import inspect_spz,inspect_glb,inspect_camera,FormatError,MAX_GLB,MAX_SPZ
from .signing import Signer
from .jobs import install_jobs

WEB=Path(__file__).parent/'web'/'index.html'
CHUNK=1024*1024

class BodyLimit:
    def __init__(self,app,limit,api_key,worker_token=""):
        self.app=app;self.limit=limit;self.api_key=api_key;self.worker_token=worker_token
    async def __call__(self,scope,receive,send):
        if scope['type']!='http' or scope['method']!='POST':return await self.app(scope,receive,send)
        h=Headers(scope=scope);length=h.get('content-length')
        auth=h.get('authorization','').split(' ',1)
        key=self.worker_token if scope['path'].startswith('/internal/worker/') else self.api_key
        if not key or len(auth)!=2 or auth[0].lower()!='bearer' or not hmac.compare_digest(auth[1].encode(),key.encode()):
            return await JSONResponse({'detail':'Valid Bearer API key required'},status_code=401,headers={'WWW-Authenticate':'Bearer'})(scope,receive,send)
        # Deliberate MVP policy: require length on uploads; reverse proxy should cap bodies too.
        if length is None or not length.isdecimal() or int(length)>self.limit:
            return await JSONResponse({'detail':'Content-Length required and must be within upload limit'},status_code=413)(scope,receive,send)
        seen=0
        async def bounded():
            nonlocal seen
            msg=await receive();seen+=len(msg.get('body',b''))
            if seen>self.limit:raise StarletteHTTPException(413,'Request exceeds upload limit')
            return msg
        await self.app(scope,bounded,send)


def copy_upload(upload,path,limit):
    n=0
    with path.open('xb') as out:
        while chunk:=upload.file.read(CHUNK):
            n+=len(chunk)
            if n>limit:raise HTTPException(413,'File exceeds upload limit')
            out.write(chunk)
    if not n:raise HTTPException(422,'Empty upload')

def describe(path,media):
    with path.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
    return {'filename':path.name,'bytes':path.stat().st_size,'sha256':digest,'media_type':media}

def create_app(config=None):
    cfg=config or Config.env()
    if cfg.worker_token and (len(cfg.worker_token)<24 or hmac.compare_digest(cfg.worker_token.encode(),cfg.api_key.encode())):
        raise RuntimeError('GS_WORKER_TOKEN must be distinct from GS_API_KEY and at least 24 characters')
    if (cfg.enable_mock or cfg.enable_unisharp) and not cfg.worker_token:raise RuntimeError('Optional generation requires GS_WORKER_TOKEN')
    root=cfg.root;root.mkdir(parents=True,exist_ok=True,mode=0o700);store=root/'contents';store.mkdir(exist_ok=True);stage=root/'staging';stage.mkdir(exist_ok=True)
    db=root/'catalog.sqlite3';lock=threading.RLock();import_lock=threading.Lock()
    if cfg.signing and db.exists() and not (root/'signing-key.pem').exists():
        with sqlite3.connect(db) as existing:
            if existing.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='contents'").fetchone()[0] and existing.execute('SELECT count(*) FROM contents WHERE jws IS NOT NULL').fetchone()[0]:
                raise RuntimeError('Signing key missing for existing signed catalogue; restore key from backup')
    signer=Signer(root/'signing-key.pem',cfg.signing)
    def connect():
        con=sqlite3.connect(db,timeout=15);con.row_factory=sqlite3.Row;return con
    with closing(connect()) as c:
        c.execute('PRAGMA journal_mode=WAL');c.execute('CREATE TABLE IF NOT EXISTS contents (id TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, created TEXT NOT NULL, manifest TEXT NOT NULL, jws TEXT)');c.execute('CREATE INDEX IF NOT EXISTS content_kind_created ON contents(kind,created,id)');c.commit()
    app=FastAPI(title='GaussianSplat-Server',version='0.2.0-dev3',docs_url='/docs',redoc_url=None);app.add_middleware(BodyLimit,limit=cfg.max_upload,api_key=cfg.api_key,worker_token=cfg.worker_token)
    bearer=HTTPBearer(auto_error=False)
    def authorize(cred:HTTPAuthorizationCredentials|None=Depends(bearer)):
        if cred is None or not hmac.compare_digest(cred.credentials.encode(),cfg.api_key.encode()):raise HTTPException(401,'Valid Bearer API key required',headers={'WWW-Authenticate':'Bearer'})
    def read_authorize(cred:HTTPAuthorizationCredentials|None=Depends(bearer)):
        if not cfg.public_read or cred is not None:authorize(cred)
    def row_for(c,kind,id):
        if kind not in ('scenes','objects'):raise HTTPException(404,'Unknown collection')
        row=c.execute('SELECT * FROM contents WHERE id=? AND kind=?',(str(id),kind)).fetchone()
        if row is None:raise HTTPException(404,'Content not found')
        return row
    def envelope(row):return {'manifest':json.loads(row['manifest']),'signature':row['jws']}
    def build_manifest(work,id,kind,name,description,tags,ext,meta):
        output=work/('model.glb' if ext=='.glb' else 'model.spz')
        files={'content':describe(output,'model/gltf-binary' if ext=='.glb' else 'application/octet-stream')}
        if (work/'model.cameras.json').is_file():files['camera']=describe(work/'model.cameras.json','application/json')
        if (work/'thumbnail.png').is_file():files['thumbnail']=describe(work/'thumbnail.png','image/png')
        now=datetime.now(timezone.utc).isoformat().replace('+00:00','Z')
        return {'schema':'gaussiansplat.manifest.v1','id':id,'revision':1,'kind':kind[:-1],'name':name,'description':description,'tags':[s.strip() for s in tags.split(',') if s.strip()][:32],'created_at':now,'source_format':ext[1:],'viewer_baseline':'v0.1.9','files':files,**meta}
    def publish(work,manifest,on_commit=None):
        # Same transaction for catalogue and job completion. Files are renamed before
        # commit; failure cleans up our own rename. A hard crash may leave an orphan.
        id=manifest['id'];target=store/id;sig=signer.sign(manifest);moved=False
        with lock,closing(connect()) as c:
            try:
                c.execute('BEGIN IMMEDIATE')
                if on_commit:on_commit(c)
                if target.exists():raise HTTPException(409,'Content directory already exists')
                os.rename(work,target);moved=True
                c.execute('INSERT INTO contents VALUES (?,?,?,?,?,?)',(id,manifest['kind']+'s',manifest['name'],manifest['created_at'],json.dumps(manifest,ensure_ascii=False,allow_nan=False),sig));c.commit();moved=False
            finally:
                if moved:shutil.rmtree(target,ignore_errors=True)
        return {'manifest':manifest,'signature':sig}
    def thumbnail_upload(thumbnail,work):
        p=work/'thumb-upload';copy_upload(thumbnail,p,8*1024**2)
        try:
            with Image.open(p) as im:
                if im.format not in ('PNG','JPEG') or im.width*im.height>16_000_000:raise FormatError('Thumbnail must be bounded PNG or JPEG')
                im.thumbnail((512,512));im.convert('RGB').save(work/'thumbnail.png',format='PNG')
        except OSError:raise FormatError('Invalid thumbnail') from None
        p.unlink()
    @app.get('/health')
    def health():return {'status':'ok','version':'0.2.0-dev3'}
    @app.get('/',response_class=HTMLResponse,include_in_schema=False)
    def home():return HTMLResponse(WEB.read_text(),headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' blob:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"})
    @app.get('/v1/info',dependencies=[Depends(read_authorize)])
    def info():return {'version':'0.2.0-dev3','viewer_baseline':'v0.1.9','signing':cfg.signing,'public_read':cfg.public_read,'kid':signer.kid,'formats':['spz','glb'],'conversion_available':importlib.util.find_spec('spz') is not None}
    @app.get('/v1/signing-key',dependencies=[Depends(read_authorize)])
    def public_key():
        if signer.pem is None:raise HTTPException(404,'Signing disabled')
        return {'alg':'ES256','kid':signer.kid,'public_key_pem':signer.pem,'trust_note':'Verify fingerprint through a trusted channel before use.'}
    install_jobs(app,cfg,connect,authorize,import_lock,stage,copy_upload,thumbnail_upload,build_manifest,publish)
    @app.get('/v1/{kind}',dependencies=[Depends(read_authorize)])
    def listing(kind:str,q:str=Query('',max_length=200),limit:int=Query(50,ge=1,le=200),offset:int=Query(0,ge=0,le=1000000)):
        if kind not in ('scenes','objects'):raise HTTPException(404,'Unknown collection')
        # Literal substring, not SQL wildcard semantics.
        with closing(connect()) as c:
            params=(kind,q.lower());where='kind=? AND instr(lower(name),?)>0' if q else 'kind=?';params=params if q else (kind,)
            total=c.execute('SELECT count(*) FROM contents WHERE '+where,params).fetchone()[0]
            rows=c.execute('SELECT * FROM contents WHERE '+where+' ORDER BY created DESC,id LIMIT ? OFFSET ?',(*params,limit,offset)).fetchall()
        return {'items':[envelope(r) for r in rows],'total':total,'limit':limit,'offset':offset}
    @app.post('/v1/{kind}',status_code=201,dependencies=[Depends(authorize)])
    def upload(kind:str,model:UploadFile=File(...),name:str=Form(...,min_length=1,max_length=200),description:str=Form('',max_length=2000),tags:str=Form('',max_length=500),source_coordinates:str=Form('RDF'),camera:UploadFile|None=File(None),thumbnail:UploadFile|None=File(None)):
        if kind not in ('scenes','objects'):raise HTTPException(404,'Unknown collection')
        name=name.strip()
        if not name:raise HTTPException(422,'Name must not be blank')
        ext=Path(model.filename or '').suffix.lower()
        if ext not in ('.ply','.splat','.spz','.glb'):raise HTTPException(415,'Unsupported model format')
        if ext in ('.ply','.splat') and source_coordinates!='RDF':raise HTTPException(422,'Conversion requires RDF source world (transform matching cameras first)')
        if camera and (kind!='scenes' or ext=='.glb'):raise HTTPException(422,'Camera sidecar supported only for SPZ Scene world')
        if ext in ('.ply','.splat') and importlib.util.find_spec('spz') is None:raise HTTPException(503,'Official SPZ Python encoder not installed; see README')
        if not import_lock.acquire(blocking=False):raise HTTPException(503,'Server is busy; retry later')
        id=str(uuid.uuid4())
        try:
            with tempfile.TemporaryDirectory(dir=stage,prefix='import-') as tmp:
                work=Path(tmp);src=work/('source'+ext);copy_upload(model,src,MAX_SPZ if ext!='.glb' else MAX_GLB)
                output=work/('model.glb' if ext=='.glb' else 'model.spz')
                if ext in ('.ply','.splat'):
                    # trusted fixed executable/module, no shell or user code
                    try:subprocess.run([sys.executable,'-m','server.convert',str(src),str(output)],check=True,timeout=cfg.conversion_timeout,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                    except subprocess.TimeoutExpired:raise HTTPException(422,'SPZ conversion timed out')
                    except subprocess.CalledProcessError:raise HTTPException(422,'SPZ conversion rejected input; check RDF, binary PLY/SPLAT and source limits')
                    src.unlink()
                else:src.rename(output)
                meta=inspect_glb(output) if ext=='.glb' else inspect_spz(output)
                if camera:
                    p=work/'model.cameras.json';copy_upload(camera,p,4*1024**2);meta['camera_count']=inspect_camera(p)
                if thumbnail:thumbnail_upload(thumbnail,work)
                return publish(work,build_manifest(work,id,kind,name,description,tags,ext,meta))
        except HTTPException:raise
        except (FormatError,ValueError,KeyError,TypeError,IndexError,OverflowError,RecursionError,ArithmeticError,Image.DecompressionBombError) as e:raise HTTPException(422,f'Invalid or unsupported content: {str(e)[:180]}') from None
        finally:
            import_lock.release()
    @app.get('/v1/{kind}/{id}',dependencies=[Depends(read_authorize)])
    def details(kind:str,id:uuid.UUID):
        with closing(connect()) as c:return envelope(row_for(c,kind,id))
    @app.get('/v1/{kind}/{id}/{asset}',dependencies=[Depends(read_authorize)])
    def download(kind:str,id:uuid.UUID,asset:str):
        if asset not in ('content','camera','thumbnail'):raise HTTPException(404,'Unknown asset')
        with lock,closing(connect()) as c:
            m=json.loads(row_for(c,kind,id)['manifest']);desc=m['files'].get(asset)
            if desc is None:raise HTTPException(404,'Asset not found')
            try:f=(store/str(id)/desc['filename']).open('rb')
            except FileNotFoundError:raise HTTPException(503,'Stored asset unavailable') from None
        def stream():
            with f:
                while data:=f.read(CHUNK):yield data
        return StreamingResponse(stream(),media_type=desc['media_type'],headers={'Content-Length':str(desc['bytes']),'ETag':'"'+desc['sha256']+'"','Content-Disposition':f'attachment; filename="{desc["filename"]}"','X-Content-Type-Options':'nosniff','Cache-Control':'private, no-transform'})
    @app.delete('/v1/{kind}/{id}',status_code=200,dependencies=[Depends(authorize)])
    def delete(kind:str,id:uuid.UUID):
        with lock,closing(connect()) as c:
            row_for(c,kind,id);c.execute('DELETE FROM contents WHERE id=?',(str(id),));c.commit();shutil.rmtree(store/str(id),ignore_errors=True)
        return {'deleted':str(id)}
    return app
