"""Shared bounded authenticated HTTP request helpers."""
import hmac
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException as StarletteHTTPException
CHUNK=1024*1024

class BodyLimit:
    def __init__(self,app,limit,api_key):
        self.app=app;self.limit=limit;self.api_key=api_key
    async def __call__(self,scope,receive,send):
        if scope['type']!='http' or scope['method']!='POST':return await self.app(scope,receive,send)
        h=Headers(scope=scope);length=h.get('content-length')
        auth=h.get('authorization','').split(' ',1)
        key=self.api_key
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
