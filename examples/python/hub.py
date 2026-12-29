#!/usr/bin/env python3
"""Small standard-library REST example (no Hub SDK)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid

MAX_IMAGE=32*1024**2
MAX_ASSET=256*1024**2

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


def origin(value):
    u=urllib.parse.urlsplit(value)
    if u.scheme not in ('http','https') or not u.hostname or u.username is not None or u.password is not None or u.path not in ('','/') or u.query or u.fragment or '\\' in value:raise ValueError('Expected an HTTP(S) origin')
    return value.rstrip('/')


def resource(kind,id):
    if kind not in ('objects','scenes'):raise ValueError('Choose objects/scenes')
    return f'/v1/{kind}/{uuid.UUID(id)}'


def multipart(fields,image):
    if not 0<image.stat().st_size<=MAX_IMAGE:raise ValueError('Image size outside 1 byte–32 MiB')
    boundary='HubExample'+uuid.uuid4().hex
    items=[f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k,v in fields.items()]
    items.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="input.image"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode(),image.read_bytes(),f'\r\n--{boundary}--\r\n'.encode()])
    return b''.join(items),'multipart/form-data; boundary='+boundary


class Example:
    def __init__(self,base,key):
        self.base=origin(base);self.key=key
        if not key:raise ValueError('Set GS_API_KEY')
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    def request(self,path,body=None,content_type=None):
        headers={'Authorization':'Bearer '+self.key,'Accept-Encoding':'identity'}
        if body is not None:headers['Content-Type']=content_type or 'application/json'
        return self.opener.open(urllib.request.Request(self.base+path,data=body,headers=headers),timeout=60)
    def json(self,path,body=None,content_type=None):
        with self.request(path,body,content_type) as response:
            return json.load(response)
    def text_job(self,service,model,name,prompt=None,text=None):
        fields={'service_id':str(uuid.UUID(service)),'model':model,'name':name}
        if prompt is not None:fields['prompt']=prompt
        if text is not None:fields['text']=text
        return self.json('/v1/jobs',urllib.parse.urlencode(fields).encode(),'application/x-www-form-urlencoded')
    def image_job(self,service,model,name,image,projection=None):
        fields={'service_id':str(uuid.UUID(service)),'model':model,'name':name}
        if projection is not None:fields['projection']=projection
        body,ctype=multipart(fields,image)
        return self.json('/v1/jobs',body,ctype)
    def download(self,kind,id,dest):
        # This example verifies bytes against the retrieved manifest, not JWS trust.
        # For signature verification use independently trusted key and tools/verify-download.py.
        path=resource(kind,id);envelope=self.json(path);m=envelope['manifest']
        if m['id']!=str(uuid.UUID(id)) or m['kind']!=kind[:-1]:raise ValueError('Manifest identity mismatch')
        desc=m['files']['content'];n=desc['bytes'];digest=desc['sha256']
        if type(n) is not int or not 0<n<=MAX_ASSET or not re.fullmatch('[0-9a-f]{64}',digest):raise ValueError('Invalid descriptor')
        sha=hashlib.sha256();count=0;tmp=None
        try:
            with tempfile.NamedTemporaryFile(dir=dest.parent,prefix='.hub-',delete=False) as f:
                tmp=Path(f.name)
                with self.request(path+'/content') as response:
                    if response.headers.get('Content-Encoding','identity')!='identity' or response.headers.get('Content-Length')!=str(n):raise ValueError('Unexpected asset length/encoding')
                    while chunk:=response.read(1024**2):
                        count+=len(chunk)
                        if count>n:raise ValueError('Oversized download')
                        sha.update(chunk);f.write(chunk)
            if count!=n or sha.hexdigest()!=digest:raise ValueError('Asset SHA-256/length mismatch')
            os.link(tmp,dest)  # atomic no-overwrite promotion, same filesystem
            return {'path':str(dest),'bytes':count,'sha256':digest,'signature_verified':False}
        finally:
            if tmp is not None:tmp.unlink(missing_ok=True)


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='cmd',required=True)
    for cmd in ('info','services','generators'):sub.add_parser(cmd)
    s=sub.add_parser('list');s.add_argument('kind',choices=('scenes','objects'));s.add_argument('query',nargs='?',default='');s.add_argument('--offset',type=int,default=0)
    for cmd in ('get','download'):
        s=sub.add_parser(cmd);s.add_argument('kind',choices=('scenes','objects'));s.add_argument('id');
        if cmd=='download':s.add_argument('dest',type=Path)
    for cmd in ('refresh','job'):
        s=sub.add_parser(cmd);s.add_argument('id')
    for cmd in ('text','image'):
        s=sub.add_parser(cmd);s.add_argument('service_id');s.add_argument('model');s.add_argument('name')
        if cmd=='text':s.add_argument('--prompt');s.add_argument('--text')
        else:s.add_argument('image',type=Path);s.add_argument('--projection',choices=('perspective','panorama'))
    a=p.parse_args()
    try:
        c=Example(os.environ.get('GS_HUB_URL','http://127.0.0.1:27750'),os.environ.get('GS_API_KEY',''))
        if a.cmd in ('info','services','generators'):r=c.json('/v1/'+a.cmd)
        elif a.cmd=='list':r=c.json('/v1/'+a.kind+'?'+urllib.parse.urlencode({'q':a.query,'limit':20,'offset':a.offset}))
        elif a.cmd=='get':r=c.json(resource(a.kind,a.id))
        elif a.cmd=='download':r=c.download(a.kind,a.id,a.dest)
        elif a.cmd=='refresh':r=c.json('/v1/services/'+str(uuid.UUID(a.id))+'/test',b'{}')
        elif a.cmd=='job':r=c.json('/v1/jobs/'+str(uuid.UUID(a.id)))
        elif a.cmd=='text':r=c.text_job(a.service_id,a.model,a.name,a.prompt,a.text)
        else:r=c.image_job(a.service_id,a.model,a.name,a.image,a.projection)
        print(json.dumps(r,ensure_ascii=False,indent=2))
    except urllib.error.HTTPError as e:p.exit(1,f'Hub HTTP {e.code}; inspect jobs before retrying a submission.\n')
    except (ValueError,OSError,KeyError,TypeError) as e:p.exit(1,f'Example failed: {type(e).__name__}; check inputs/connection and job history.\n')

if __name__=='__main__':main()
