"""Regression tests for content revisions using the real catalogue API."""
import hashlib
import io
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from PIL import Image
from server.config import Config
from server.main import create_app
from test_server import KEY, AUTH, spz_data, glb_data, verify


def camera_data():
    return json.dumps([dict(id=0,img_name='capture',width=100,height=100,fx=50,fy=50,
                            position=[0,0,0],rotation=[[1,0,0],[0,1,0],[0,0,1]])]).encode()


def png(color):
    out=io.BytesIO();Image.new('RGB',(20,30),color).save(out,format='PNG');return out.getvalue()


def upload(c,name='Example',kind='object',data=None,fmt='spz',camera=None,thumbnail=None):
    files={'model':('model.'+fmt, data if data is not None else spz_data())}
    if camera is not None:files['camera']=('camera.json',camera)
    if thumbnail is not None:files['thumbnail']=('thumb.png',thumbnail)
    return c.post('/v1/'+kind+'s',headers=AUTH,data={'name':name},files=files)


def base(m):return '/v1/'+m['kind']+'s/'+m['id']


def edit(c,m,auth=AUTH,thumbnail=None,**changes):
    d=dict(revision=m['revision'],target_kind=m['kind'],name=m['name'],description=m['description'],tags=','.join(m['tags']))
    d.update(changes)
    files={'thumbnail':('thumb.png',thumbnail)} if thumbnail is not None else None
    return c.post(base(m)+'/edit',headers=auth,data=d,files=files)


def manifest(r,code=200):
    assert r.status_code==code,r.text
    return r.json()['manifest']


def check_signed(c,r):
    pem=c.get('/v1/signing-key',headers=AUTH).json()['public_key_pem']
    return verify(r.json(),pem)


def test_names_move_revision_and_signature(tmp_path):
    with TestClient(create_app(Config(tmp_path,KEY))) as c:
        original=spz_data();m=manifest(upload(c,'Étoile',data=original),201)
        assert upload(c,'  E\u0301TOILE ').status_code==409
        scene=manifest(upload(c,'étoile','scene'),201)
        assert edit(c,m,target_kind='scene').status_code==409
        assert edit(c,m,name='   ').status_code==422
        assert edit(c,m,name='bad\x01name').status_code==422
        assert edit(c,m,auth={}).status_code==401
        assert edit(c,m,target_kind='other').status_code==422
        assert manifest(edit(c,m))==m
        r=edit(c,m,target_kind='scene',name='Different',description='new',tags='x, y')
        n=manifest(r);assert check_signed(c,r)==n
        assert n['revision']==2 and n['id']==m['id'] and n['kind']=='scene'
        assert n['created_at']==m['created_at'] and n['files']['content']==m['files']['content']
        assert n['description']=='new' and n['tags']==['x','y']
        assert c.get(base(m),headers=AUTH).status_code==404
        assert c.get(base(n)+'/content',headers=AUTH).content==original
        assert c.get('/v1/scenes',headers=AUTH).json()['total']==2
        assert edit(c,n,revision=1,name='stale').status_code==409
        assert c.get(base(scene),headers=AUTH).status_code==200


def test_camera_hidden_and_restored(tmp_path):
    with TestClient(create_app(Config(tmp_path,KEY))) as c:
        camera=camera_data();m=manifest(upload(c,kind='scene',camera=camera),201)
        n=manifest(edit(c,m,target_kind='object'))
        assert 'camera' not in n['files'] and 'camera_count' not in n
        assert c.get(base(n)+'/camera',headers=AUTH).status_code==404
        assert (tmp_path/'contents'/m['id']/'model.cameras.json').read_bytes()==camera
        p=manifest(edit(c,n,target_kind='scene'))
        assert p['revision']==3 and p['files']['camera']==m['files']['camera'] and p['camera_count']==1
        assert c.get(base(p)+'/camera',headers=AUTH).content==camera


def test_glb_move(tmp_path):
    with TestClient(create_app(Config(tmp_path,KEY))) as c:
        glb=glb_data();m=manifest(upload(c,data=glb,fmt='glb'),201)
        n=manifest(edit(c,m,target_kind='scene'))
        assert n['animated'] and n['animation_duration']==m['animation_duration']
        assert n['files']==m['files'] and c.get(base(n)+'/content',headers=AUTH).content==glb


def test_thumbnail_versions_and_restart(tmp_path):
    cfg=Config(tmp_path,KEY)
    with TestClient(create_app(cfg)) as c:
        m=manifest(upload(c,thumbnail=png('red')),201)
        first=c.get(base(m)+'/thumbnail',headers=AUTH).content
        assert edit(c,m,thumbnail=b'not PNG').status_code==422
        assert edit(c,m,thumbnail=png('blue'),remove_thumbnail=True).status_code==422
        r=edit(c,m,thumbnail=png('blue'));n=manifest(r);assert check_signed(c,r)==n
        assert n['files']['thumbnail']['filename']=='thumbnail.png'
        assert n['files']['content']==m['files']['content'] and n['revision']==2
        result=c.get(base(n)+'/thumbnail',headers=AUTH);assert result.status_code==200
        assert result.content!=first and hashlib.sha256(result.content).hexdigest()==n['files']['thumbnail']['sha256']
        assert 'filename="thumbnail.png"' in result.headers['content-disposition']
        assert result.headers['etag']=='"'+n['files']['thumbnail']['sha256']+'"'
        o=manifest(edit(c,n,description='metadata only'));assert o['files']==n['files']
    with TestClient(create_app(cfg)) as c:
        assert c.get(base(o)+'/thumbnail',headers=AUTH).content==result.content
        p=manifest(edit(c,o,remove_thumbnail=True));assert p['revision']==4
        assert c.get(base(p)+'/thumbnail',headers=AUTH).status_code==404
        assert (tmp_path/'contents'/m['id']/'thumbnail.png').read_bytes()==first


def test_legacy_duplicates_not_destroyed(tmp_path):
    with TestClient(create_app(Config(tmp_path,KEY))) as c:
        m=manifest(upload(c,'A'),201);n=manifest(upload(c,'B'),201)
        # Simulate an old DB which predates the uniqueness rule.
        n['name']='A'
        with sqlite3.connect(tmp_path/'catalog.sqlite3') as db:
            db.execute('UPDATE contents SET name=?,manifest=?,jws=NULL WHERE id=?',('A',json.dumps(n),n['id']))
        assert c.get('/v1/objects',headers=AUTH).json()['total']==2
        assert upload(c,'a').status_code==409
        assert manifest(edit(c,n,description='legacy'))['revision']==2
        latest=c.get(base(n),headers=AUTH).json()['manifest']
        assert manifest(edit(c,latest,name='B'))['name']=='B'
        assert c.get('/v1/objects',headers=AUTH).json()['total']==2
        assert c.get(base(m),headers=AUTH).status_code==200


def test_concurrent_revision_and_name(tmp_path):
    with TestClient(create_app(Config(tmp_path,KEY))) as c:
        m=manifest(upload(c,'before'),201)
        with ThreadPoolExecutor(2) as pool:
            codes=list(pool.map(lambda x:edit(c,m,name=x).status_code,['one','two']))
        assert sorted(codes)==[200,409]
        # Import serialization may return 503 rather than waiting; retry then
        # ensure duplicate never enters the DB.
        with ThreadPoolExecutor(2) as pool:
            codes=list(pool.map(lambda _:upload(c,'new').status_code,range(2)))
        assert codes.count(201)==1 and all(x in (201,409,503) for x in codes)
        assert upload(c,'new').status_code==409


def test_signing_disabled_cannot_downgrade(tmp_path):
    with TestClient(create_app(Config(tmp_path,KEY))) as c:
        m=manifest(upload(c),201)
    with TestClient(create_app(Config(tmp_path,KEY,signing=False,public_read=True))) as c:
        assert edit(c,m,name='changed').status_code==409
        assert edit(c,m,auth={},name='changed').status_code==401
        assert c.get(base(m)).json()['manifest']==m
        n=manifest(upload(c,'unsigned'),201)
        r=edit(c,n,name='new');assert manifest(r)['revision']==2 and r.json()['signature'] is None


def test_missing_thumbnail_does_not_return_old_image(tmp_path):
    with TestClient(create_app(Config(tmp_path,KEY))) as c:
        m=manifest(upload(c,thumbnail=png('red')),201)
        n=manifest(edit(c,m,thumbnail=png('blue')))
        (tmp_path/'contents'/m['id']/('thumbnail-'+n['files']['thumbnail']['sha256']+'.png')).unlink()
        assert c.get(base(n)+'/thumbnail',headers=AUTH).status_code==503


def test_failed_db_update_keeps_old_thumbnail(tmp_path):
    app=create_app(Config(tmp_path,KEY))
    with TestClient(app,raise_server_exceptions=False) as c:
        m=manifest(upload(c,thumbnail=png('red')),201)
        first=c.get(base(m)+'/thumbnail',headers=AUTH).content
        with sqlite3.connect(tmp_path/'catalog.sqlite3') as db:
            db.execute("CREATE TRIGGER deny_revision BEFORE UPDATE ON contents BEGIN SELECT RAISE(ABORT, 'test rollback'); END")
        assert edit(c,m,thumbnail=png('blue')).status_code==500
        assert c.get(base(m),headers=AUTH).json()['manifest']==m
        assert c.get(base(m)+'/thumbnail',headers=AUTH).content==first
        with sqlite3.connect(tmp_path/'catalog.sqlite3') as db:
            db.execute('DROP TRIGGER deny_revision')
        n=manifest(edit(c,m,thumbnail=png('blue')))
        assert n['revision']==2
        assert c.get(base(n)+'/thumbnail',headers=AUTH).content!=first


def test_editor_module_available_without_renderer(tmp_path):
    with TestClient(create_app(Config(tmp_path,KEY))) as c:
        r=c.get('/viewer/content-editor.js')
        assert r.status_code==200 and 'text/javascript' in r.headers['content-type']
        assert 'submitEdit' in r.text and r.headers['x-content-type-options']=='nosniff'
