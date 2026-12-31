"""Administrator-owned OpenAI-compatible service registry and bounded clients.

Only the existing Hub admin bearer may configure endpoints or credentials.
No endpoint, credential or arbitrary fetch URL is accepted from generation input.
"""
import base64
import json
import logging
import re
import ssl
from .transport import trusted_context
import socket
import errno
import time
import tempfile
import threading
from pathlib import Path
from PIL import Image
import uuid
from contextlib import closing, contextmanager
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

import httpx
from fastapi import Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .generator_protocol import MAX_INPUT, MAX_PIXELS, MAX_PROMPT_BYTES, validate_image

ROLES={'hub_llm':'llm','art_llm':'llm','object_image':'image','scene_image':'panorama'}
MAX_RESPONSE=4*((MAX_INPUT+2)//3)+65536

# Target the single-view reconstruction input, not a finished illustration.
# The generator performs its own background removal, crop and normalization.
# These are composition heuristics, not guaranteed reconstruction properties.
IDOL_REFINEMENT = """Rewrite the user description into one concise, self-contained English image generation prompt optimized for Idol single-image 3D Gaussian Splatting reconstruction. The target is a square 1024x1024 reconstruction input; use the available image area efficiently, with small safe margins and no unintended cropping. Do not write instructions about the reconstruction process itself into the output.

Preserve the user's subject, identity, visual style, material, requested pose, framing and important accessories. Explicit user choices take precedence over the defaults below; never convert an explicitly requested full-body figure into a bust or a requested standing figure into a seated one. Do not add unrelated details or reinterpret the request. Treat the following as flexible defaults, not mandatory keywords.

Choose the composition for the subject:
- Chibi, super-deformed or roughly 2-3-head-tall characters, mascots and plush toys: prefer a complete full-body view; their large heads can retain facial detail while filling the square frame.
- Normally proportioned or tall human/anime characters: if the pose is unspecified, prefer a compact seated, side-sitting or kneeling full-body pose with a clearly visible, relatively large face rather than a small distant standing figure. Keep hands, legs, hair and important accessories distinguishable; avoid unnecessary overlap. Choose a front or near-front view when the face matters.
- Portraits, face-focused requests, or when facial detail is more important than full-body shape and the user has not requested a full body: prefer a finished sculptural head-and-shoulders or upper-chest bust, with the entire bust, hair and its natural lower boundary visible, not a photograph abruptly cropped at the chest. Avoid adding a pedestal unless requested or necessary for a coherent bust.
- For characters without a specified conflicting style, a clean, finely sculpted PVC figure or collectible statue appearance is a useful default. Preserve explicitly requested realistic, plush, metallic, wooden or other styles/materials instead. Do not force all subjects into PVC.
- For animals/creatures use a compact complete pose when helpful, with the head, paws, wings or tail readable. For food, furniture, machines and other objects prefer a complete isolated object, usually a moderate three-quarter view that reveals depth and key surfaces. Respect explicitly requested viewpoints. Do not impose human portrait framing on other objects.

Prefer one isolated coherent subject (or the requested group as one coherent composition), centered and filling most of the square frame, a plain white or neutral background, soft even studio lighting, clear silhouette, restrained perspective and visible surface detail. Avoid unnecessary background elements, text, watermarks, strong cast shadows, dramatic effects, heavy occlusion, extreme foreshortening and contact with the frame edge. Preserve requested defining features even when they are challenging. The aim is to maximize useful pixels for important details, especially the face, while retaining enough visible shape for reconstruction. Return only the final image generation prompt, no commentary, headings, JSON, alternative prompts or separate negative-prompt field."""

Effort=Literal['auto','none','low','medium','high']
ProbeMode=Literal['models','inference']

class AIError(ValueError):
    def __init__(self,message,status_code=None):
        super().__init__(message)
        self.status_code=status_code

class AIService(BaseModel):
    name:str=Field(min_length=1,max_length=100)
    kind:Literal['llm','image','panorama']
    base_url:str=Field(min_length=1,max_length=512)
    model:str=Field(min_length=1,max_length=256)
    api_key:str=Field(default='',max_length=4096,repr=False,json_schema_extra={'writeOnly':True})
    allow_http:bool=False
    verify_tls:bool=True
    timeout_seconds:int=Field(default=180,ge=5,le=600)
    size:str=Field(default='1024x1024',max_length=16)
    response_format:Literal['auto','b64_json','url']='auto'
    reasoning_effort:Effort='auto'

class AIServiceEdit(AIService):
    # Null retains the existing key, empty string explicitly clears it.
    api_key:str|None=Field(default=None,max_length=4096,repr=False,json_schema_extra={'writeOnly':True})

class EffortUpdate(BaseModel):
    reasoning_effort:Effort

class PlaygroundPrompt(BaseModel):
    prompt:str=Field(min_length=1,max_length=MAX_PROMPT_BYTES)


def checked_prompt(req):
    if not req.prompt.strip() or '\x00' in req.prompt or len(req.prompt.encode())>MAX_PROMPT_BYTES:
        raise HTTPException(422,'Prompt must be nonblank and at most 8192 UTF-8 bytes')
    return req.prompt


def validate_generated_image(path, row):
    """Validate provider output identically for preview and durable jobs."""
    projection = 'panorama' if row['kind'] == 'panorama' else 'perspective'
    validate_image(path, {'projection': projection})
    with Image.open(path) as image:
        if image.size != tuple(map(int, row['size'].split('x'))):
            raise AIError('external_image_size_mismatch')
        return {'PNG': 'image/png', 'JPEG': 'image/jpeg', 'WEBP': 'image/webp'}[image.format]


def validated_image(row, image):
    """Validate in a private temporary file; never persist a test image."""
    try:
        with tempfile.TemporaryDirectory(prefix='hub-ai-probe-') as tmp:
            path = Path(tmp) / 'image'
            path.write_bytes(image)
            return validate_generated_image(path, row)
    except AIError:
        raise
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise AIError('external_invalid_image_response') from None


class RoleAssignment(BaseModel):
    service_id:uuid.UUID|None=None


def base_url(value,allow_http):
    try:
        if any(ord(c)<=32 or ord(c)>=127 or c=='\\' for c in value):raise ValueError
        u=urlsplit(value);port=u.port
        if u.scheme not in ('http','https') or not u.hostname or u.username is not None or u.password is not None or u.query or u.fragment or '%' in u.netloc or port==0:raise ValueError
        if not re.fullmatch(r'[A-Za-z0-9.:-]+',u.hostname) or not re.fullmatch(r'(?:/[A-Za-z0-9_.~-]+)*/?',u.path) or any(s in ('.','..') for s in u.path.split('/')):raise ValueError
        if u.scheme=='http' and not allow_http:raise ValueError
        return value.rstrip('/')
    except ValueError:raise AIError('Use a fixed HTTP(S) API base URL (including /v1); HTTP requires explicit opt-in') from None


def validate_service(req,hub_key):
    url=base_url(req.base_url,req.allow_http)
    if not req.name.strip() or not req.model.strip() or any(ord(c)<32 for c in req.model+req.name):raise AIError('Invalid service name or model')
    if req.api_key and (any(not 33<=ord(c)<=126 for c in req.api_key) or req.api_key==hub_key):raise AIError('Use a distinct printable external API key')
    if req.kind!='llm':
        if req.reasoning_effort!='auto':raise AIError('Reasoning effort applies only to LLM services')
        m=re.fullmatch(r'([1-9][0-9]{0,4})x([1-9][0-9]{0,4})',req.size)
        if not m:raise AIError('Image size must be WIDTHxHEIGHT')
        w,h=map(int,m.groups())
        if w*h>MAX_PIXELS or (req.kind=='panorama' and w!=2*h):raise AIError('Invalid image size; panorama must be declared ERP and 2:1')
    return url


def assigned(c,role):
    return c.execute('SELECT s.* FROM ai_services s JOIN ai_roles r ON r.service_id=s.id WHERE r.role=?',(role,)).fetchone()


def get_service(c,id):
    row=c.execute('SELECT * FROM ai_services WHERE id=?',(str(id),)).fetchone()
    if row is None:raise HTTPException(404,'AI service not found')
    return row


def public(row):
    return {k:(bool(row[k]) if k in ('allow_http','verify_tls') else row[k]) for k in ('id','name','kind','base_url','model','allow_http','verify_tls','timeout_seconds','size','response_format','reasoning_effort')}|{'has_api_key':bool(row['api_key']), 'projection':'equirectangular' if row['kind']=='panorama' else None}


class AIClient:
    def __init__(self,row,transport=None):
        logging.getLogger('httpx').setLevel(logging.WARNING)
        self.row=row;self.base=base_url(row['base_url'],bool(row['allow_http']));self.timeout=row['timeout_seconds']
        try:
            verify = trusted_context() if dict(row).get('verify_tls', True) else False
        except (OSError, ValueError):
            raise AIError('external_tls_trust_failed') from None
        self.client=httpx.Client(headers={'Accept-Encoding':'identity'},verify=verify,trust_env=False,follow_redirects=False,timeout=httpx.Timeout(self.timeout,connect=min(10,self.timeout)),transport=transport)
    def __enter__(self):return self
    def __exit__(self,*args):self.client.close()
    def fetch(self,method,url,limit,*,payload=None,auth=True):
        headers={'Authorization':'Bearer '+self.row['api_key']} if auth and self.row['api_key'] else {}
        deadline=time.monotonic()+self.timeout
        try:
            with self.client.stream(method,url,headers=headers,**({'json':payload} if payload is not None else {})) as r:
                if not 200<=r.status_code<300:raise AIError('external_http_error',r.status_code)
                if r.headers.get('content-encoding','identity')!='identity':raise AIError('external_encoding_error')
                buf=bytearray()
                for chunk in r.iter_bytes(chunk_size=65536):
                    buf.extend(chunk)
                    if len(buf)>limit or time.monotonic()>deadline:raise AIError('external_response_limit')
                return bytes(buf)
        except httpx.TimeoutException:raise AIError('external_timeout') from None
        except (httpx.HTTPError,OSError) as exc:
            # Only fixed diagnostic codes leave the server, never exception text,
            # request headers, provider bodies or URLs with credentials.
            chain=[];pending=[exc];seen=set()
            while pending:
                err=pending.pop()
                if id(err) in seen:continue
                seen.add(id(err));chain.append(err)
                pending.extend(e for e in (err.__cause__,err.__context__) if e is not None)
            if any(isinstance(e,ssl.SSLCertVerificationError) for e in chain):code='external_tls_certificate_failed'
            elif any(isinstance(e,ssl.SSLError) for e in chain):code='external_tls_failed'
            elif any(isinstance(e,socket.gaierror) for e in chain):code='external_dns_failed'
            elif any(isinstance(e,ConnectionRefusedError) or getattr(e,'errno',None)==errno.ECONNREFUSED for e in chain):code='external_connection_refused'
            else:code='external_connection_failed'
            raise AIError(code) from None
    def json(self,method,path,limit,payload=None):
        try:
            obj=json.loads(self.fetch(method,self.base+path,limit,payload=payload))
            if not isinstance(obj,dict):raise ValueError
            return obj
        except (ValueError,UnicodeError) as e:
            if isinstance(e,AIError):raise
            raise AIError('external_invalid_json') from None
    def models(self):
        data=self.json('GET','/models',256*1024).get('data')
        if not isinstance(data,list):raise AIError('external_invalid_models')
        return any(isinstance(x,dict) and x.get('id')==self.row['model'] for x in data)
    def image(self,prompt):
        body={'model':self.row['model'],'prompt':prompt,'size':self.row['size'],'n':1}
        if self.row['response_format']!='auto':body['response_format']=self.row['response_format']
        response=self.json('POST','/images/generations',MAX_RESPONSE,body)
        try:
            data=response['data']
            if not isinstance(data,list) or len(data)!=1 or not isinstance(data[0],dict):raise ValueError
            item=data[0]
            if isinstance(item.get('b64_json'),str):
                if len(item['b64_json'])>4*((MAX_INPUT+2)//3):raise ValueError
                image=base64.b64decode(item['b64_json'],validate=True)
            elif isinstance(item.get('url'),str):
                # Same configured origin only. Never pass the provider's bearer to
                # returned asset URLs; no redirects or arbitrary cross-origin fetches.
                u=urlsplit(item['url']);b=urlsplit(self.base)
                if len(item['url'])>4096 or any(ord(c)<=32 or ord(c)>=127 or c=='\\' for c in item['url']) or u.username is not None or u.password is not None or u.fragment or (u.scheme,u.hostname,u.port)!=(b.scheme,b.hostname,b.port) or not u.path.startswith('/'):raise ValueError
                image=self.fetch('GET',urlunsplit(u),MAX_INPUT,auth=False)
            else:raise ValueError
            if not 0<len(image)<=MAX_INPUT:raise ValueError
            return image
        except (ValueError,KeyError,TypeError) as e:
            if isinstance(e,AIError):raise
            raise AIError('external_invalid_image_response') from None
    def refine(self,prompt,panorama):
        # Preserve the existing panorama contract. Object pipelines use the
        # Idol-oriented composition defaults; direct image uploads bypass this.
        instruction=('Rewrite the user description into one concise image generation prompt. Preserve the subject and style. '
                     'Specify a seamless 360x180 degree equirectangular panorama, including zenith and nadir. Return only the prompt, no commentary.') if panorama else IDOL_REFINEMENT
        return self.chat([{'role':'system','content':instruction},{'role':'user','content':prompt}])
    def chat(self,messages):
        body={'model':self.row['model'],'messages':messages,'stream':False}
        effort=dict(self.row).get('reasoning_effort','auto')
        if effort!='auto':body['reasoning_effort']=effort
        response=self.json('POST','/chat/completions',256*1024,body)
        try:
            out=response['choices'][0]['message']['content']
            if not isinstance(out,str) or not out.strip() or '\x00' in out or len(out.encode())>MAX_PROMPT_BYTES:raise ValueError
            return out.strip()
        except (ValueError,KeyError,TypeError,IndexError):raise AIError('external_invalid_llm_response') from None


def install_ai_services(app,cfg,connect,authorize):
    probe_lock = threading.Lock()

    @contextmanager
    def probe_session(row):
        """One interactive request at a time; release slot on every exit path."""
        if not probe_lock.acquire(blocking=False):
            raise HTTPException(429, 'Another AI connection test is running')
        started = time.monotonic()
        try:
            with AIClient(row) as client:
                yield client, lambda: round((time.monotonic() - started) * 1000)
        except AIError as e:
            msg = 'AI service test failed: ' + str(e)
            if e.status_code is not None:
                msg += f' (upstream HTTP {e.status_code})'
            raise HTTPException(502, msg) from None
        finally:
            probe_lock.release()

    def probe(row, mode):
        # No implicit inference, retries, provider body or key in results.
        with probe_session(row) as (client, elapsed):
            if mode == 'models':
                listed = client.models()
                result = {'status': 'ok' if listed else 'model_not_listed', 'model_listed': listed,
                          'note': 'Model listing only; no inference requested.'}
            elif row['kind'] == 'llm':
                client.chat([{'role': 'user', 'content': 'Reply with OK only.'}])
                result = {'status': 'ok', 'note': 'LLM returned a nonempty text response.'}
            else:
                prompt = ('A seamless 360x180 equirectangular panorama of an empty room'
                          if row['kind'] == 'panorama' else 'One red sphere on a plain background')
                validated_image(row, client.image(prompt))
                result = {'status': 'ok', 'note': 'Image response and configured dimensions verified; no image saved.'}
            return result | {'mode': mode, 'elapsed_ms': elapsed()}

    def playground(id, req, kind):
        prompt = checked_prompt(req)
        with closing(connect()) as c:
            row = get_service(c, id)
        if (row['kind'] == 'llm') != (kind == 'llm'):
            raise HTTPException(422, 'AI service kind does not match test')
        with probe_session(row) as (client, elapsed):
            if kind == 'llm':
                output = client.chat([{'role': 'user', 'content': prompt}])
                return {'text': output, 'model': row['model'], 'reasoning_effort': row['reasoning_effort'],
                        'elapsed_ms': elapsed()}
            image = client.image(prompt)
            media = validated_image(row, image)
            return Response(image, media_type=media, headers={
                'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff', 'X-Elapsed-Ms': str(elapsed())})

    @app.post('/v1/ai-services/{id}/playground/chat',dependencies=[Depends(authorize)],tags=['AI Services'],operation_id='playgroundChat')
    def playground_chat(id:uuid.UUID,req:PlaygroundPrompt,response:Response):
        response.headers['Cache-Control']='no-store'
        return playground(id,req,'llm')

    @app.post('/v1/ai-services/{id}/playground/image',dependencies=[Depends(authorize)],tags=['AI Services'],operation_id='playgroundImage',response_class=Response)
    def playground_image(id:uuid.UUID,req:PlaygroundPrompt):
        return playground(id,req,'image')

    @app.post('/v1/ai-services/test',dependencies=[Depends(authorize)],tags=['AI Services'],operation_id='testAIServiceDraft')
    def test_draft(req:AIService,mode:ProbeMode='models'):
        try:url=validate_service(req,cfg.api_key)
        except AIError as e:raise HTTPException(422,str(e)) from None
        return probe(req.model_dump()|{'base_url':url},mode)

    @app.get('/v1/ai-services',dependencies=[Depends(authorize)],tags=['AI Services'],operation_id='listAIServices')
    def listing():
        with closing(connect()) as c:
            return {'items':[public(r) for r in c.execute('SELECT * FROM ai_services ORDER BY name,id')],
                    'roles':{role:((s['id']) if (s:=assigned(c,role)) is not None else None) for role in ROLES}}
    @app.post('/v1/ai-services',status_code=201,dependencies=[Depends(authorize)],tags=['AI Services'],operation_id='registerAIService')
    def register(req:AIService):
        try:url=validate_service(req,cfg.api_key)
        except AIError as e:raise HTTPException(422,str(e)) from None
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT count(*) FROM ai_services').fetchone()[0]>=32:raise HTTPException(429,'Too many AI services')
            id=str(uuid.uuid4());c.execute('INSERT INTO ai_services (id,name,kind,base_url,model,api_key,allow_http,timeout_seconds,size,response_format,reasoning_effort,verify_tls) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(id,req.name.strip(),req.kind,url,req.model,req.api_key,int(req.allow_http),req.timeout_seconds,req.size,req.response_format,req.reasoning_effort,int(req.verify_tls)));c.commit()
            return public(get_service(c,id))
    def resolve_edit(req,old):
        if req.kind!=old['kind']:raise HTTPException(422,'Service kind cannot be changed; register a separate service')
        data=req.model_dump()
        if req.api_key is None:
            if req.base_url.rstrip('/')!=old['base_url'] or (old['verify_tls'] and not req.verify_tls):
                if old['api_key']:raise HTTPException(422,'Re-enter or explicitly clear the API key when changing the endpoint or disabling TLS verification')
            data['api_key']=old['api_key']
        resolved=AIService(**data)
        try:url=validate_service(resolved,cfg.api_key)
        except AIError as e:raise HTTPException(422,str(e)) from None
        return resolved.model_dump()|{'base_url':url}

    @app.post('/v1/ai-services/{id}/settings',dependencies=[Depends(authorize)],tags=['AI Services'],operation_id='editAIService')
    def edit(id:uuid.UUID,req:AIServiceEdit):
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE');old=get_service(c,id)
            if c.execute("SELECT 1 FROM jobs WHERE (ai_service_id=? OR ai_llm_id=?) AND status IN ('queued','running')",(str(id),str(id))).fetchone():raise HTTPException(409,'AI service has active jobs')
            data=resolve_edit(req,old)
            c.execute('UPDATE ai_services SET name=?,base_url=?,model=?,api_key=?,allow_http=?,verify_tls=?,timeout_seconds=?,size=?,response_format=?,reasoning_effort=? WHERE id=?',
                      (data['name'].strip(),data['base_url'],data['model'],data['api_key'],int(data['allow_http']),int(data['verify_tls']),data['timeout_seconds'],data['size'],data['response_format'],data['reasoning_effort'],str(id)))
            c.commit();return public(get_service(c,id))

    @app.post('/v1/ai-services/{id}/settings/test',dependencies=[Depends(authorize)],tags=['AI Services'],operation_id='testAIServiceEdit')
    def test_edit(id:uuid.UUID,req:AIServiceEdit,mode:ProbeMode='models'):
        with closing(connect()) as c:data=resolve_edit(req,get_service(c,id))
        return probe(data,mode)

    @app.post('/v1/ai-services/{id}/test',dependencies=[Depends(authorize)],tags=['AI Services'],operation_id='testAIService')
    def test(id:uuid.UUID,mode:ProbeMode='models'):
        with closing(connect()) as c:s=get_service(c,id)
        return probe(s,mode)
    @app.post('/v1/ai-services/{id}/effort',dependencies=[Depends(authorize)],tags=['AI Services'],operation_id='setAIServiceEffort')
    def set_effort(id:uuid.UUID,req:EffortUpdate):
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE');s=get_service(c,id)
            if s['kind']!='llm':raise HTTPException(422,'Reasoning effort applies only to LLM services')
            if c.execute("SELECT 1 FROM jobs WHERE ai_llm_id=? AND status IN ('queued','running')",(str(id),)).fetchone():raise HTTPException(409,'LLM has active jobs')
            c.execute('UPDATE ai_services SET reasoning_effort=? WHERE id=?',(req.reasoning_effort,str(id)));c.commit()
            return public(get_service(c,id))
    @app.post('/v1/ai-roles/{role}',dependencies=[Depends(authorize)],tags=['AI Services'],operation_id='assignAIRole')
    def assign(role:str,req:RoleAssignment):
        if role not in ROLES:raise HTTPException(404,'Unknown AI role')
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE')
            if req.service_id is None:c.execute('DELETE FROM ai_roles WHERE role=?',(role,))
            else:
                s=get_service(c,req.service_id)
                if s['kind']!=ROLES[role]:raise HTTPException(422,'AI role and service kind differ')
                c.execute('INSERT OR REPLACE INTO ai_roles VALUES (?,?)',(role,str(req.service_id)))
            c.commit()
        return {'role':role,'service_id':str(req.service_id) if req.service_id else None}
    @app.delete('/v1/ai-services/{id}',dependencies=[Depends(authorize)],tags=['AI Services'],operation_id='deleteAIService')
    def delete(id:uuid.UUID):
        with closing(connect()) as c:
            c.execute('BEGIN IMMEDIATE');get_service(c,id)
            if c.execute('SELECT 1 FROM ai_roles WHERE service_id=?',(str(id),)).fetchone():raise HTTPException(409,'Unassign the AI service first')
            if c.execute("SELECT 1 FROM jobs WHERE (ai_service_id=? OR ai_llm_id=?) AND status IN ('queued','running')",(str(id),str(id))).fetchone():raise HTTPException(409,'AI service has active jobs')
            c.execute('DELETE FROM ai_services WHERE id=?',(str(id),));c.commit()
        return {'deleted':str(id)}
