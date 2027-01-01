import asyncio
import base64
import json
from uuid import uuid4
import httpx
import pytest
from hub_mcp.client import HubClient, HubError, Settings, MAX_IMAGE, MAX_JSON, origin, image_bytes
from hub_mcp.service import PrivateHTTP

KEY='a'*32; MCP_KEY='b'*32; ID=str(uuid4())

def client(handler,write=False):return HubClient(Settings('http://localhost:27750',KEY,enable_generation=write),httpx.MockTransport(handler))

@pytest.mark.parametrize('url',['https://a.example/path','http://a.example','https://user:pass@host','http://localhost:0','https://host?','https://host#','https://host\\x','file:///tmp/x'])
def test_origin_refused(url):
    with pytest.raises(HubError):origin(url)


def test_origin_private_optin():assert origin('http://gs-hub-server:8000',True)=='http://gs-hub-server:8000'


def test_search_and_auth():
    def handle(req):
        assert req.url.host=='localhost' and req.url.path=='/v1/objects'
        assert req.url.params['q']=='円 & 光' and req.url.params['limit']=='12'
        assert req.headers['Authorization']=='Bearer '+KEY
        return httpx.Response(200,json={'items':[],'total':0,'limit':12,'offset':0})
    assert client(handle).search('objects','円 & 光',12)['total']==0

@pytest.mark.parametrize('kind,id',[('https://evil.example',ID),('objects','../services'),('scenes','https://evil.example')])
def test_path_injection(kind,id):
    with pytest.raises(HubError):client(lambda req:pytest.fail('network access')).content(kind,id)


def test_content_reference():
    e={'manifest':{'id':ID,'kind':'scene','files':{'content':{'sha256':'1'*64},'camera':{},'evil':{'url':'https://evil.example'}}},'signature':'signed'}
    r=client(lambda req:httpx.Response(200,json=e)).content('scenes',ID)
    assert r['envelope']==e and r['asset_paths']=={'content':f'/v1/scenes/{ID}/content','camera':f'/v1/scenes/{ID}/camera'}


def test_content_wrong_identity():
    with pytest.raises(HubError,match='identity'):client(lambda req:httpx.Response(200,json={'manifest':{'id':str(uuid4()),'kind':'object','files':{'content':{}}}})).content('objects',ID)


def test_generator_service_fields_filtered():
    c=client(lambda req:httpx.Response(200,json={'items':[{'id':ID,'name':'Generator','url':'http://private','api_key':'secret','model':'idol','available':True}]}))
    assert c.services()=={'items':[{'id':ID,'name':'Generator','model':'idol','available':True}]}


def test_refresh_and_cancel_empty_json():
    seen=[]
    def handle(req):
        seen.append(req.url.path);assert req.method=='POST' and req.content==b'{}' and req.headers['Content-Length']=='2'
        return httpx.Response(200,json={'id':ID})
    c=client(handle,True);assert c.refresh(ID)=={'id':ID};assert c.cancel(ID,True)=={'id':ID}
    assert seen==[f'/v1/services/{ID}/test',f'/v1/jobs/{ID}/cancel']


def test_generation_disabled():
    c=client(lambda req:pytest.fail('network access'))
    for call in (lambda:c.submit_text(ID,'gaussianart-static','name',prompt='x'),lambda:c.submit_image(ID,'idol','name','eA=='),lambda:c.cancel(ID,True)):
        with pytest.raises(HubError,match='disabled'):call()


def test_text_form_only_relevant_fields():
    from urllib.parse import parse_qs
    def handle(req):
        assert req.url.path=='/v1/jobs' and req.method=='POST'
        assert req.headers['Content-Type']=='application/x-www-form-urlencoded'
        assert parse_qs(req.content.decode())=={'service_id':[ID],'model':['gaussianart-static'],'name':['art'],'prompt':['青白い光'],'quality':['standard']}
        return httpx.Response(202,json={'id':ID,'status':'queued'})
    assert client(handle,True).submit_text(ID,'gaussianart-static','art',prompt='青白い光',quality='standard',style=None)['status']=='queued'


def test_circle_form_and_image_multipart():
    def handle(req):
        assert req.url.path=='/v1/jobs' and req.headers.get('Content-Length')
        if 'multipart' in req.headers['Content-Type']:
            assert b'name="image"; filename="input.image"' in req.content and b'PNG_BYTES' in req.content and b'name="gaussians"' in req.content and b'name="projection"' not in req.content
        else:assert b'text=abc' in req.content and b'prompt=' not in req.content
        return httpx.Response(202,json={'id':ID})
    c=client(handle,True);c.submit_text(ID,'gaussianart-circle-static','circle',text='abc',seed=None);c.submit_image(ID,'idol','object',base64.b64encode(b'PNG_BYTES').decode(),gaussians=32768,projection=None)

@pytest.mark.parametrize('encoded',['https://example.org/image.png','data:image/png;base64,AAAA','', '%%%%','A'*(4*((MAX_IMAGE+2)//3)+4)])
def test_base64_rejected(encoded):
    with pytest.raises(HubError):image_bytes(encoded)


def test_bad_model_parameters_and_unconfirmed_cancel():
    c=client(lambda req:pytest.fail('network access'),True)
    for call in (lambda:c.submit_image(ID,'unisharp','scene','eA==',gaussians=32768),lambda:c.submit_text(ID,'gaussianart-static','a',prompt='a',text='x'),lambda:c.submit_text(ID,'gaussianart-static','a',prompt='あ'*3000),lambda:c.cancel(ID)):
        with pytest.raises(HubError):call()


def test_no_redirect_and_no_error_echo():
    seen=[]
    def handle(req):
        seen.append(req.url.host);return httpx.Response(302,headers={'Location':'https://evil.example'},text='private '+KEY)
    with pytest.raises(HubError) as err:client(handle).info()
    assert KEY not in str(err.value) and seen==['localhost']


def test_timeout_submit_no_retry():
    calls=[]
    def handle(req):calls.append(req);raise httpx.ReadTimeout('secret '+KEY)
    with pytest.raises(HubError,match='uncertain') as err:client(handle,True).submit_text(ID,'gaussianart-static','art',prompt='hi')
    assert len(calls)==1 and KEY not in str(err.value)


def test_json_bounds():
    with pytest.raises(HubError,match='limit'):client(lambda r:httpx.Response(200,json={'x':'z'*MAX_JSON})).info()


def test_http_guard():
    from starlette.responses import JSONResponse
    calls=[]
    async def backend(scope,receive,send):calls.append(scope);await JSONResponse({'ok':True})(scope,receive,send)
    guard=PrivateHTTP(backend,Settings('http://localhost',KEY))
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=guard),base_url='http://127.0.0.1:27751') as c:
            assert (await c.post('/mcp')).status_code==401
            assert (await c.post('/mcp',headers={'Authorization':'Bearer '+MCP_KEY})).status_code==401
            h={'Authorization':'Bearer '+KEY}
            assert (await c.post('/mcp',headers={**h,'Origin':'http://evil.example'})).status_code==403
            assert (await c.post('/mcp',headers={**h,'Host':'evil.example'})).status_code==403
            assert (await c.post('/mcp',headers=h)).headers['Cache-Control']=='no-store'
    asyncio.run(run());assert len(calls)==1


def test_http_rejects_invalid_shared_token():
    for k in ('','short','a'*513,'a'*32+'\n'):
        with pytest.raises(HubError):PrivateHTTP(None,Settings('http://localhost',k))


@pytest.mark.parametrize('bad',['*','*.example.org','https://michael:37750','michael:0','michael:65536','michael:037750','user@michael','michael/','michael,','${HOST}','michael\n:37750','[not-ipv6]','a..b'])
def test_invalid_mcp_authority(bad):
    from hub_mcp.transport import mcp_hosts
    with pytest.raises(HubError):mcp_hosts(bad)


def test_mcp_authorities_and_url():
    from hub_mcp.transport import mcp_hosts,mcp_host_allowed,mcp_sdk_hosts,mcp_url
    allowed=mcp_hosts('Michael:37750,hub.example.org,[2001:db8::1]:443,michael:37750')
    assert allowed==('michael:37750','hub.example.org','[2001:db8::1]:443')
    assert all(mcp_host_allowed(h,allowed) for h in (*allowed,'localhost','127.0.0.1:65535','[::1]:8000','MICHAEL:37750'))
    assert not any(mcp_host_allowed(h,allowed) for h in ('michael','michael:443','evil.invalid','127.0.0.1.evil.invalid','localhost:0','[::1]:65536'))
    assert set(allowed)<=set(mcp_sdk_hosts(allowed))
    assert mcp_url('https://michael:37750/mcp') and mcp_url('https://[2001:db8::1]:443/mcp')
    for url in ('http://michael:37750/mcp','https://user@host/mcp','https://host/mcp?','https://host/mcp#','https://host/mcp/','https://host:0/mcp'):
        with pytest.raises(HubError):mcp_url(url)


@pytest.mark.parametrize('model',['mock','mock-scene'])
def test_mock_not_exposed_for_mcp_generation(model):
    from hub_mcp.client import IMAGE_MODELS
    from hub_mcp.service import ImageModel
    from typing import get_args
    assert model not in IMAGE_MODELS and model not in get_args(ImageModel)
    c=client(lambda req:pytest.fail('network access'),True)
    with pytest.raises(HubError):c.submit_image(ID,model,'object','eA==')
