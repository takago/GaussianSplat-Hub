"""Bounded HTTP client for administrator-configured Generator API origins."""
import hashlib
import json
import re
import time
from urllib.parse import urlsplit
import httpx
from .generator_protocol import API_VERSION, ASSETS, model_info


class ProtocolError(ValueError):pass


def validate_origin(value,allow_http=False):
    try:
        if not isinstance(value,str) or len(value)>512 or any(ord(c)<=32 or ord(c)>=127 or c=='\\' for c in value):raise ValueError
        u=urlsplit(value);port=u.port
        if u.scheme not in ('http','https') or not u.hostname or u.username is not None or u.password is not None or u.path not in ('','/') or u.query or u.fragment or '%' in u.netloc or '?' in value or '#' in value:raise ValueError
        if not re.fullmatch(r'[A-Za-z0-9.:-]+',u.hostname) or port==0:raise ValueError
        if u.scheme=='http' and u.hostname not in ('localhost','127.0.0.1','::1') and not allow_http:
            raise ValueError('Remote HTTP requires explicit private-development opt-in')
        return value.rstrip('/')
    except ValueError as e:raise ValueError(str(e) or 'Expected HTTP(S) origin without credentials, path, query or fragment') from None


def validate_key(key):
    if not isinstance(key,str) or not 24<=len(key)<=512 or not key.isascii() or any(ord(c)<33 or ord(c)>126 for c in key):raise ValueError('Generator key must be 24–512 printable ASCII characters without spaces')
    return key


class GeneratorClient:
    def __init__(self,origin,key,allow_http=False,transport=None):
        self.client=httpx.Client(base_url=validate_origin(origin,allow_http),headers={'Authorization':'Bearer '+validate_key(key),'Accept-Encoding':'identity'},timeout=httpx.Timeout(15,connect=3),trust_env=False,follow_redirects=False,transport=transport)
    def __enter__(self):return self
    def __exit__(self,*args):self.client.close()
    def json(self,method,path,**kwargs):
        with self.client.stream(method,path,**kwargs) as r:
            r.raise_for_status();data=bytearray();deadline=time.monotonic()+20
            for chunk in r.iter_bytes(chunk_size=16384):
                data.extend(chunk)
                if len(data)>256*1024 or time.monotonic()>deadline:raise ProtocolError('Oversized or slow JSON response')
            try:value=json.loads(data)
            except (UnicodeError,ValueError):raise ProtocolError('Invalid JSON response') from None
            if not isinstance(value,dict):raise ProtocolError('Expected JSON object')
            return value
    def probe(self,model):
        info=self.json('GET','/v1/info')
        if info.get('api')!=API_VERSION or not isinstance(info.get('models'),list):raise ProtocolError('Incompatible Generator API version')
        expected=model_info(model)
        if not any(isinstance(m,dict) and all(m.get(k)==v for k,v in expected.items()) and (expected['format']!='glb' or 'spz_version' not in m) for m in info['models']):raise ProtocolError('Configured model or capabilities unavailable')
        return True
    def submit(self,id,model,params,image):
        if model_info(model)['input']=='text':
            return self.json('POST','/v1/jobs',data={'job_id':id,'model':model,**params})
        with image.open('rb') as f:
            return self.json('POST','/v1/jobs',data={'job_id':id,'model':model,**params},files={'image':('input.image',f,'application/octet-stream')})
    def status(self,id):return self.json('GET',f'/v1/jobs/{id}')
    def cancel(self,id):return self.json('POST',f'/v1/jobs/{id}/cancel',json={})
    def delete(self,id):return self.json('DELETE',f'/v1/jobs/{id}')
    def download(self,id,role,desc,dest):
        name,limit,_=ASSETS[role];length=desc.get('bytes');digest=desc.get('sha256')
        if type(length) is not int or not 0<length<=limit or not isinstance(digest,str) or not re.fullmatch('[0-9a-f]{64}',digest):raise ProtocolError('Invalid asset descriptor')
        endpoint='result' if role=='content' else role
        sha=hashlib.sha256();n=0;deadline=time.monotonic()+120
        with self.client.stream('GET',f'/v1/jobs/{id}/{endpoint}') as r:
            r.raise_for_status()
            if r.headers.get('content-encoding','identity')!='identity' or r.headers.get('content-length')!=str(length):raise ProtocolError('Asset length or encoding mismatch')
            with dest.open('xb') as f:
                for chunk in r.iter_bytes(chunk_size=1024**2):
                    n+=len(chunk)
                    if n>length or time.monotonic()>deadline:raise ProtocolError('Asset exceeds size or time limit')
                    sha.update(chunk);f.write(chunk)
            if n!=length or sha.hexdigest()!=digest:raise ProtocolError('Asset hash or length mismatch')
