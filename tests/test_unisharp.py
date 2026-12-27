"""No CUDA or model weights required: synthetic PLY and real HTTP mock Scene."""
import hashlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path
import numpy as np
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from server.config import Config
from server.main import create_app
from server.formats import FormatError, inspect_camera, inspect_spz
from generators.unisharp.runner import VERTEX,SUPPLEMENT,canonical_ply,prepare_scene,reference_camera,execute,child_env
from test_server import AUTH,KEY,spz_data,verify
from test_jobs import TOKEN,WORKER,claim,job,cancel,live_server


def raw_ply(path,vertices=None,extrinsic=None,colour=0):
    if vertices is None:
        vertices=np.zeros((3,14),dtype='<f4');vertices[:,0]=[1,-2,0];vertices[:,1]=[-3,4,0];vertices[:,2]=[4,5,6];vertices[:,6]=[-np.inf,0,np.inf];vertices[:,7:10]=-2;vertices[:,10]=1
    if extrinsic is None:extrinsic=np.eye(4,dtype='<f4')
    lines=['ply','format binary_little_endian 1.0',f'element vertex {len(vertices)}']+[f'property float {v}' for v in VERTEX]
    for name,n,kind in SUPPLEMENT:lines += [f'element {name} {n}',f'property {kind} {name}']
    data=('\n'.join(lines+['end_header',''])).encode()+vertices.astype('<f4').tobytes()+extrinsic.astype('<f4').tobytes()+bytes(9*4+2*4+2*4+2*4)+bytes([colour,1,5,0]);path.write_bytes(data);return vertices


def test_canonical_ply(tmp_path):
    src=tmp_path/'raw.ply';dst=tmp_path/'standard.ply';v=raw_ply(src)
    assert canonical_ply(src,dst)==len(v)
    out=np.frombuffer(dst.read_bytes().split(b'end_header\n',1)[1],dtype='<f4').reshape(-1,14)
    assert np.array_equal(out[:,:6],v[:,:6]);assert np.array_equal(out[:,7:],v[:,7:]);assert np.isfinite(out).all();assert out[0,6]<-16 and out[2,6]>16


@pytest.mark.parametrize('bad',['truncated','extra','unknown','nan','position','rotation','extrinsic','colour','big_count'])
def test_reject_ply(tmp_path,bad):
    p=tmp_path/'raw.ply';v=raw_ply(p)
    if bad=='truncated':p.write_bytes(p.read_bytes()[:-1])
    elif bad=='extra':p.write_bytes(p.read_bytes()+b'x')
    elif bad=='unknown':p.write_bytes(p.read_bytes().replace(b'property float f_dc_0',b'property float unknown'))
    elif bad=='big_count':p.write_bytes(p.read_bytes().replace(b'element vertex 3',b'element vertex 2097153'))
    elif bad=='extrinsic':raw_ply(p,extrinsic=np.eye(4)*2)
    elif bad=='colour':raw_ply(p,colour=1)
    else:
        if bad=='nan':v[0,6]=np.nan
        if bad=='position':v[0,0]=3000
        if bad=='rotation':v[0,10]=0
        raw_ply(p,v)
    with pytest.raises((FormatError,ValueError)):canonical_ply(p,tmp_path/'bad.ply')


def test_prepare_scene():
    im=Image.new('RGB',(2048,1024),'red');im.paste('blue',(1024,0,2048,1024))
    out=prepare_scene(im,'panorama');assert out.size==(1280,640);assert out.getpixel((0,0))==(255,0,0);assert out.getpixel((1279,639))==(0,0,255)
    assert prepare_scene(Image.new('RGB',(1024,768),'red'),'perspective').size==(768,576)
    assert prepare_scene(Image.new('RGB',(40,20),'red'),'panorama').size==(40,20)
    with pytest.raises(ValueError):prepare_scene(Image.new('RGB',(100,51)),'panorama')
    with pytest.raises(ValueError):prepare_scene(Image.new('RGBA',(100,50)),'panorama')


def test_reference_camera(tmp_path):
    p=tmp_path/'camera.json';reference_camera(p);assert inspect_camera(p)==1;d=json.loads(p.read_text())[0];assert d['position']==[0,0,0] and d['rotation']==np.eye(3).tolist()


def submit_scene(c,g='mock-scene',projection='panorama',size=(80,40)):
    b=io.BytesIO();Image.new('RGB',size,'red').save(b,format='PNG')
    return c.post('/v1/jobs',headers=AUTH,data={'name':'Scene test','generator':g,'projection':projection},files={'image':('image.png',b.getvalue(),'image/png')})


def test_scene_generator_config(tmp_path):
    c=TestClient(create_app(Config(tmp_path/'a',KEY,worker_token=TOKEN)))
    assert submit_scene(c,'unisharp').status_code==422
    assert submit_scene(c).status_code==422
    c=TestClient(create_app(Config(tmp_path/'b',KEY,worker_token=TOKEN,enable_mock=True,enable_unisharp=True)))
    items={i['id']:i for i in c.get('/v1/generators',headers=AUTH).json()['items']};assert items['unisharp']['kind']=='scene' and items['idol']['kind']=='object' and items['mock-scene']['mock']
    assert submit_scene(c,projection='fisheye').status_code==422
    assert submit_scene(c,size=(80,41)).status_code==422
    assert submit_scene(c,projection='perspective',size=(80,41)).status_code==202
    r=submit_scene(c,'unisharp');assert r.status_code==202,r.text;assert r.json()['parameters']=={'projection':'panorama'}
    assert claim(c,'idol')['job'] is None


def upload_scene(c,id,lease,camera=None,model=None):
    files={'model':('model.spz',spz_data(n=7) if model is None else model)}
    if camera is not None:files['camera']=('camera.json',camera)
    return c.post(f'/internal/worker/{id}/result',headers={**WORKER,'X-GS-Lease':lease},files=files)


def test_scene_commit_and_signed_camera(tmp_path):
    c=TestClient(create_app(Config(tmp_path/'db',KEY,worker_token=TOKEN,enable_unisharp=True)))
    r=submit_scene(c,'unisharp');assert r.status_code==202,r.text;id=r.json()['id'];lease=claim(c,'unisharp')['lease']
    p=tmp_path/'camera.json';reference_camera(p)
    assert upload_scene(c,id,lease,b'[{"width":1}]').status_code==422
    assert upload_scene(c,id,lease,p.read_bytes(),spz_data(degree=1)).status_code==422
    assert upload_scene(c,id,lease,p.read_bytes()).status_code==200
    assert upload_scene(c,id,lease,p.read_bytes()).status_code==409
    assert job(c,id)['result']['kind']=='scene';assert c.get('/v1/objects/'+id,headers=AUTH).status_code==404
    pub=c.get('/v1/signing-key',headers=AUTH).json()['public_key_pem'];m=verify(c.get('/v1/scenes/'+id,headers=AUTH).json(),pub)
    assert m['kind']=='scene' and m['camera_count']==1 and 'unisharp' in m['tags'];assert hashlib.sha256(p.read_bytes()).hexdigest()==m['files']['camera']['sha256'];assert c.get('/v1/scenes/'+id+'/camera',headers=AUTH).content==p.read_bytes()
    assert c.get('/v1/scenes/'+id+'/content',headers=AUTH).content==spz_data(n=7)


def test_scene_cancel(tmp_path):
    c=TestClient(create_app(Config(tmp_path,KEY,worker_token=TOKEN,enable_mock=True)))
    id=submit_scene(c).json()['id'];lease=claim(c,'mock-scene')['lease'];assert cancel(c,id).status_code==200
    assert upload_scene(c,id,lease).status_code==409;assert c.get('/v1/scenes',headers=AUTH).json()['total']==0


def test_live_mock_scene(tmp_path):
    fixture=tmp_path/'fixture.spz';fixture.write_bytes(spz_data(n=25))
    with live_server(tmp_path) as (base,c):
        r=submit_scene(c);assert r.status_code==202,r.text;id=r.json()['id'];env={**os.environ,'GS_WORKER_TOKEN':TOKEN};env.pop('GS_API_KEY',None)
        p=subprocess.run([sys.executable,'-m','generators.idol.worker','serve','--generator','mock-scene','--fixture',str(fixture),'--server',base,'--once'],env=env,capture_output=True,text=True,timeout=30)
        assert p.returncode==0,p.stderr
        j=job(c,id);assert j['status']=='completed',j;assert j['result']['kind']=='scene'
        m=verify(c.get('/v1/scenes/'+id,headers=AUTH).json(),c.get('/v1/signing-key',headers=AUTH).json()['public_key_pem']);assert m['name']=='[MOCK] Scene test' and m['gaussian_count']==25
        assert c.get('/v1/scenes/'+id+'/content',headers=AUTH).content==fixture.read_bytes()
        assert c.get('/v1/objects',headers=AUTH).json()['total']==0


def test_child_process(monkeypatch,tmp_path):
    monkeypatch.setenv('GS_API_KEY','secret');monkeypatch.setenv('GS_WORKER_TOKEN','secret');assert 'GS_API_KEY' not in child_env() and 'GS_WORKER_TOKEN' not in child_env()
    execute([sys.executable,'-c','print("ok")'],tmp_path,lambda:None,timeout=2)
    with pytest.raises(TimeoutError):execute([sys.executable,'-c','import time;time.sleep(30)'],tmp_path,lambda:None,timeout=.1)
    with pytest.raises(RuntimeError,match='cancelled'):
        def cancelled():raise RuntimeError('cancelled')
        execute([sys.executable,'-c','import time;time.sleep(30)'],tmp_path,cancelled,timeout=2)


def test_official_encoder_roundtrip(tmp_path):
    pytest.importorskip('spz')
    from server.convert import convert
    p=tmp_path/'raw.ply';raw_ply(p);clean=tmp_path/'standard.ply';canonical_ply(p,clean)
    target=tmp_path/'model.spz';convert(clean,target)
    meta=inspect_spz(target);assert meta['gaussian_count']==3 and meta['sh_degree']==0 and meta['coordinate_system']=='RDF'


def test_adapter_cli_contract_with_stub(tmp_path,monkeypatch):
    # Executes a tiny test program, NOT UniSHARP. Exercise exact argument construction,
    # output discovery, PLY translation and camera generation without CUDA or SPZ.
    from generators.unisharp import runner
    from server.convert import ply_count
    raw=tmp_path/'source-fixture.ply';raw_ply(raw)
    root=tmp_path/'upstream';(root/'scripts').mkdir(parents=True)
    script=root/'scripts'/'infer_unisharp.py'
    script.write_text('''import argparse,json,pathlib,shutil,os
p=argparse.ArgumentParser()
for name in ('checkpoint','image','out-dir','device','camera'):p.add_argument('--'+name,required=True)
p.add_argument('--save-ply',action='store_true');a=p.parse_args()
assert a.save_ply and a.camera=='panorama' and a.device=='cuda:0'
assert 'GS_WORKER_TOKEN' not in os.environ
out=pathlib.Path(a.out_dir)/'source';out.mkdir()
shutil.copyfile(pathlib.Path(a.checkpoint),out/'gaussians.ply')
(out/'metadata.json').write_text(json.dumps({'camera_kind':a.camera}))
''')
    adapter=runner.UniSharp.__new__(runner.UniSharp);adapter.root=root;adapter.checkpoint=raw
    def fake_convert(p,target):
        assert ply_count(p)==3;target.write_bytes(spz_data(n=3))
    monkeypatch.setattr(runner,'convert',fake_convert);monkeypatch.setenv('GS_WORKER_TOKEN','test-secret')
    class HB:
        phases=[]
        def stage(self,s):self.phases.append(s)
        def check(self):pass
    hb=HB();work=tmp_path/'work';work.mkdir();im=adapter.generate(Image.new('RGB',(80,40)),'panorama',work,hb)
    assert im.size==(80,40);assert hb.phases==['loading','generating','encoding'];assert inspect_spz(work/'model.spz')['gaussian_count']==3;assert inspect_camera(work/'model.cameras.json')==1
