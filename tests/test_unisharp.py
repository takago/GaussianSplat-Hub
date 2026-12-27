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


def test_child_process(monkeypatch,tmp_path):
    monkeypatch.setenv('GS_API_KEY','secret');monkeypatch.setenv('GS_GENERATOR_KEY','secret');assert 'GS_API_KEY' not in child_env() and 'GS_GENERATOR_KEY' not in child_env()
    execute([sys.executable,'-c','print("ok")'],tmp_path,lambda:None,timeout=10)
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
assert 'GS_GENERATOR_KEY' not in os.environ
out=pathlib.Path(a.out_dir)/'source';out.mkdir()
shutil.copyfile(pathlib.Path(a.checkpoint),out/'gaussians.ply')
(out/'metadata.json').write_text(json.dumps({'camera_kind':a.camera}))
''')
    adapter=runner.UniSharp.__new__(runner.UniSharp);adapter.root=root;adapter.checkpoint=raw
    def fake_convert(p,target):
        assert ply_count(p)==3;target.write_bytes(spz_data(n=3))
    monkeypatch.setattr(runner,'convert',fake_convert);monkeypatch.setenv('GS_GENERATOR_KEY','test-secret')
    class HB:
        phases=[]
        def stage(self,s):self.phases.append(s)
        def check(self):pass
    hb=HB();work=tmp_path/'work';work.mkdir();im=adapter.generate(Image.new('RGB',(80,40)),'panorama',work,hb)
    assert im.size==(80,40);assert hb.phases==['loading','generating','encoding'];assert inspect_spz(work/'model.spz')['gaussian_count']==3;assert inspect_camera(work/'model.cameras.json')==1
