"""Bounded, fixed-origin REST calls. Never follow URLs provided by tool input."""
from dataclasses import dataclass
import base64
import binascii
import json
import os
import re
import ssl
import time
from urllib.parse import urlsplit
from uuid import UUID
import httpx

MAX_IMAGE=2*1024**2  # MCP message cap, not Hub's REST image limit
MAX_JSON=2*1024**2
COLLECTIONS=('scenes','objects')
IMAGE_MODELS=('idol','unisharp','mock','mock-scene')
TEXT_MODELS=('gaussianart-static','gaussianart-animated','gaussianart-circle-static','gaussianart-circle-animated')

from .transport import HubError, mcp_authority, mcp_hosts, mcp_host_allowed, mcp_sdk_hosts, mcp_url


def key(value):
    if not isinstance(value,str) or not 24<=len(value)<=512 or any(not 33<=ord(c)<=126 for c in value):
        raise HubError('Set a private printable ASCII API key (24–512 characters).')
    return value


def origin(value,allow_http=False):
    try:
        if not isinstance(value,str) or len(value)>512 or any(ord(c)<=32 or ord(c)>=127 or c=='\\' for c in value):raise ValueError
        u=urlsplit(value); port=u.port
        if u.scheme not in ('http','https') or not u.hostname or u.username is not None or u.password is not None or u.path not in ('','/') or u.query or u.fragment or '?' in value or '#' in value or '%' in u.netloc or port==0:raise ValueError
        if not re.fullmatch(r'[A-Za-z0-9.:-]+',u.hostname):raise ValueError
        if u.scheme=='http' and u.hostname not in ('127.0.0.1','localhost','::1') and not allow_http:
            raise HubError('Non-loopback Hub HTTP needs explicit GS_MCP_ALLOW_HTTP=1 on a trusted private network.')
        return value.rstrip('/')
    except HubError:raise
    except ValueError:raise HubError('Hub URL must be a fixed HTTP(S) origin without path or credentials.') from None


def uid(value):
    try:
        if str(UUID(value))==value:return value
    except (ValueError,TypeError,AttributeError):pass
    raise HubError('Expected a canonical UUID.')


def collection(value):
    if value not in COLLECTIONS:raise HubError('Collection must be scenes or objects.')
    return value


def bounded(value,low,high,name):
    if type(value) is not int or not low<=value<=high:raise HubError(f'{name} must be {low}–{high}.')
    return value


def name_field(value):
    if not isinstance(value,str) or not 1<=len(value.strip())<=200 or len(value)>200:raise HubError('Name must be 1–200 characters.')
    return value.strip()


def image_bytes(encoded):
    if not isinstance(encoded,str) or len(encoded)>4*((MAX_IMAGE+2)//3):raise HubError('MCP image exceeds 2 MiB; use REST for larger files.')
    try:data=base64.b64decode(encoded,validate=True)
    except (ValueError,binascii.Error):raise HubError('Expected raw standard base64, not a URL or data URI.') from None
    if not 0<len(data)<=MAX_IMAGE:raise HubError('MCP image must be 1 byte–2 MiB.')
    return data


@dataclass(frozen=True,repr=False)
class Settings:
    hub_url:str
    hub_key:str
    allow_http:bool=False
    enable_generation:bool=False
    allowed_hosts:tuple[str,...]=()

    @classmethod
    def env(cls):
        return cls(origin(os.environ.get('GS_MCP_HUB_URL','http://127.0.0.1:27750'),os.environ.get('GS_MCP_ALLOW_HTTP')=='1'),key(os.environ.get('GS_API_KEY') or os.environ.get('GS_MCP_HUB_KEY','')),os.environ.get('GS_MCP_ALLOW_HTTP')=='1',os.environ.get('GS_MCP_ENABLE_GENERATION')=='1')


class HubClient:
    def __init__(self,settings,transport=None):
        self.settings=settings
        self.url=origin(settings.hub_url,settings.allow_http)
        self.key=key(settings.hub_key)
        self.transport=transport

    def request(self,method,path,**kwargs):
        # Paths are constructed only by typed adapter methods below.
        if not path.startswith('/v1/') or '?' in path or '\\' in path:raise HubError('Invalid REST endpoint.')
        deadline=time.monotonic()+90
        try:
            with httpx.Client(base_url=self.url,headers={'Authorization':'Bearer '+self.key,'Accept':'application/json','Accept-Encoding':'identity'},trust_env=False,verify=ssl.create_default_context(),follow_redirects=False,timeout=httpx.Timeout(45,connect=5),transport=self.transport) as client:
                with client.stream(method,path,**kwargs) as response:
                    if not 200<=response.status_code<300:
                        hint=' Check the job list before retrying a submission.' if method=='POST' and path=='/v1/jobs' else ''
                        raise HubError(f'Hub returned HTTP {response.status_code}.'+hint)
                    if response.headers.get('content-encoding','identity')!='identity' or response.headers.get('content-type','').split(';')[0]!='application/json':raise HubError('Unexpected Hub response type.')
                    data=bytearray()
                    for chunk in response.iter_bytes(chunk_size=16384):
                        data.extend(chunk)
                        if len(data)>MAX_JSON or time.monotonic()>deadline:raise HubError('Hub JSON response exceeds limit.')
            result=json.loads(data)
            if not isinstance(result,dict):raise HubError('Expected a Hub JSON object.')
            return result
        except HubError:raise
        except (httpx.HTTPError,OSError,ValueError):
            hint=' Submission outcome uncertain; inspect jobs before retrying.' if method=='POST' and path=='/v1/jobs' else ''
            raise HubError('Hub connection or response failed.'+hint) from None

    def info(self):return self.request('GET','/v1/info')
    def signing_key(self):return self.request('GET','/v1/signing-key')
    def search(self,kind,query='',limit=20,offset=0):
        if not isinstance(query,str) or len(query)>200:raise HubError('Query exceeds 200 characters.')
        return self.request('GET','/v1/'+collection(kind),params={'q':query,'limit':bounded(limit,1,50,'limit'),'offset':bounded(offset,0,1000000,'offset')})
    def content(self,kind,id):
        kind=collection(kind);id=uid(id);path=f'/v1/{kind}/{id}'
        envelope=self.request('GET',path)
        try:
            m=envelope['manifest'];files=m['files']
            if m['id']!=id or m['kind']!=kind[:-1] or 'content' not in files:raise ValueError
            paths={role:path+'/'+role for role in ('content','camera','thumbnail') if role in files}
        except (KeyError,TypeError,ValueError):raise HubError('Unexpected manifest identity.') from None
        # Keep the envelope byte semantics unchanged, never substitute untrusted URLs.
        return {'envelope':envelope,'asset_paths':paths,'note':'Download through verified HTTPS and authenticated REST. Verify any present signature with an independently trusted key; unsigned content has no signature authentication. Always verify bytes and SHA-256. No binary is embedded.'}
    def services(self):
        result=self.request('GET','/v1/services')
        return {'items':[self.service_summary(s) for s in result['items']]}
    @staticmethod
    def service_summary(s):
        return {k:s[k] for k in ('id','name','model','models','connection','available','online','registered','last_checked_at','last_discovered_at','model_info_stale','last_error','verify_tls','kind','input','format','parameters','mock','noncommercial') if k in s}
    def refresh(self,id):return self.service_summary(self.request('POST','/v1/services/'+uid(id)+'/test',json={}))
    def generators(self):
        result=self.request('GET','/v1/generators')
        return {'enabled':result['enabled'],'items':[self.service_summary(s) for s in result['items']]}
    def pipeline_capabilities(self):
        data=self.request('GET','/v1/ai-services')
        # Do not expose provider endpoints or secret presence to the MCP client.
        roles=data['roles']
        return {'text_to_object':bool(roles.get('object_image')),'text_to_scene':bool(roles.get('scene_image')),'prompt_refinement':bool(roles.get('hub_llm'))}
    def submit_pipeline(self,service_id,model,name,prompt,refine_prompt=None,gaussians=None):
        self.require_write()
        if model not in ('idol','unisharp'):raise HubError('Select Idol or UniSHARP.')
        if not isinstance(prompt,str) or not prompt.strip() or len(prompt.encode('utf-8'))>8192:raise HubError('Prompt must be nonblank and at most 8192 UTF-8 bytes.')
        fields={'name':name_field(name),'service_id':uid(service_id),'model':model,'source_prompt':prompt}
        if refine_prompt is not None:
            if not isinstance(refine_prompt,bool):raise HubError('refine_prompt must be a boolean or omitted.')
            fields['refine_prompt']=str(refine_prompt).lower()
        if gaussians is not None:
            if model!='idol':raise HubError('Gaussian count applies only to Idol.')
            fields['gaussians']=bounded(gaussians,32768,1048576,'gaussians')
        return self.request('POST','/v1/jobs',data=fields)
    def jobs(self,limit=20,offset=0):return self.request('GET','/v1/jobs',params={'limit':bounded(limit,1,50,'limit'),'offset':bounded(offset,0,1000000,'offset')})
    def job(self,id):return self.request('GET','/v1/jobs/'+uid(id))
    def require_write(self):
        if not self.settings.enable_generation:raise HubError('Generation is disabled by the MCP operator.')
    def submit_text(self,service_id,model,name,**params):
        self.require_write()
        if model not in TEXT_MODELS:raise HubError('Expected a GaussianArt model.')
        allowed={'prompt','quality','seed'}|({'style','text','center_text','repeat'} if 'circle' in model else set())
        fields={k:v for k,v in params.items() if v is not None}
        if set(fields)-allowed:raise HubError('Unexpected text generation parameters.')
        prompt=fields.get('prompt')
        if prompt is not None and (not isinstance(prompt,str) or len(prompt.encode('utf-8'))>8192):raise HubError('Prompt exceeds 8192 UTF-8 bytes.')
        if 'circle' not in model and (not isinstance(prompt,str) or not prompt.strip()):raise HubError('Free generation requires a prompt.')
        if 'circle' in model and (not isinstance(fields.get('text'),str) or not fields['text'].strip()):raise HubError('Circle generation requires text.')
        return self.request('POST','/v1/jobs',data={'name':name_field(name),'service_id':uid(service_id),'model':model,**fields})
    def submit_image(self,service_id,model,name,encoded,**params):
        self.require_write()
        if model not in IMAGE_MODELS:raise HubError('Expected an image model.')
        allowed={'projection'} if model in ('unisharp','mock-scene') else {'gaussians','seed','background','margin'}
        fields={k:v for k,v in params.items() if v is not None}
        if set(fields)-allowed:raise HubError('Parameters do not apply to the selected image model.')
        return self.request('POST','/v1/jobs',data={'name':name_field(name),'service_id':uid(service_id),'model':model,**fields},files={'image':('input.image',image_bytes(encoded),'application/octet-stream')})
    def cancel(self,id,confirm=False):
        self.require_write()
        if confirm is not True:raise HubError('Explicit confirm=true is required to cancel a job.')
        return self.request('POST','/v1/jobs/'+uid(id)+'/cancel',json={})
