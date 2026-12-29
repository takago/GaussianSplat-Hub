from fastapi.testclient import TestClient
from server.main import create_app
from server.config import Config
from test_server import KEY, AUTH, upload, spz_data
from server.api_docs import OPS


def test_openapi_operations_and_refs(tmp_path):
    c=TestClient(create_app(Config(tmp_path,KEY)))
    schema=c.get('/openapi.json').json();paths=schema['paths'];ops=[v for p in paths.values() for v in p.values() if isinstance(v,dict) and 'operationId' in v]
    assert len(ops)==len(OPS)==len({o['operationId'] for o in ops})
    assert {o['operationId'] for o in ops}=={o[2] for o in OPS}
    assert paths['/v1/jobs']['post']['responses']['202']['content']['application/json']['schema']['$ref'].endswith('/GenerationJob')
    assert 'multipart/form-data' in paths['/v1/jobs']['post']['requestBody']['content']
    assert 'image' not in paths['/v1/jobs']['post']['requestBody']['content']['application/x-www-form-urlencoded']['schema']['properties']
    assert paths['/v1/{kind}/{id}/{asset}']['get']['responses']['200']['content']['model/gltf-binary']['schema']['format']=='binary'
    def walk(x):
        if isinstance(x,dict):
            if '$ref' in x:
                node=schema
                for k in x['$ref'][2:].split('/'):node=node[k]
            for v in x.values():walk(v)
        elif isinstance(x,list):
            for v in x:walk(v)
    walk(schema)


def test_docs_auth_matches_runtime(tmp_path):
    for public in (False,True):
        c=TestClient(create_app(Config(tmp_path/str(public),KEY,public_read=public)))
        s=c.get('/openapi.json').json()['paths']
        assert ({} in s['/v1/{kind}']['get']['security']) is public
        assert ({} in s['/v1/info']['get']['security']) is public
        assert {} not in s['/v1/jobs']['post']['security']
        assert {} not in s['/v1/generators']['get']['security']
        assert c.get('/v1/objects').status_code==(200 if public else 401)
        assert c.get('/v1/generators').status_code==401


def test_documentation_does_not_change_response_or_signed_content(tmp_path):
    c=TestClient(create_app(Config(tmp_path,KEY)));raw=spz_data();r=upload(c,raw);assert r.status_code==201
    e=r.json();path='/v1/objects/'+e['manifest']['id'];before=c.get(path,headers=AUTH).json()
    c.get('/openapi.json').raise_for_status();assert before==c.get(path,headers=AUTH).json()==e
    assert c.get(path+'/content',headers=AUTH).content==raw
