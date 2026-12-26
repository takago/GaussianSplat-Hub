import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
from PIL import Image
from generators.idol.prepare import load_image, prepare
from generators.idol.export_spz import attributes, check_count, encode, compare_reference, write_reference_ply
from generators.idol.models import snapshots, BLOCKS_REV, WEIGHTS_REV, COMPONENTS


def sample(n=64):
    rng=np.random.default_rng(42)
    q=rng.normal(size=(1,n,4)); q/=np.linalg.norm(q,axis=-1,keepdims=True)
    return {'xyz':rng.uniform(-.5,.5,(1,n,3)).astype('f4'),
            'features_dc':rng.uniform(-1,1,(1,n,1,3)).astype('f4'),
            'opacity':rng.uniform(.1,.9,(1,n,1)).astype('f4'),
            'scaling':rng.uniform(.001,.03,(1,n,3)).astype('f4'), 'rotation':q.astype('f4')}


def matrix(q):
    x,y,z,w=np.moveaxis(q,-1,0)
    return np.stack([1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w),
                     2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w),
                     2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)],axis=-1).reshape(-1,3,3)


def test_attributes_covariance():
    g=sample(10000); a=attributes(g,10000)
    m=np.array([[1,0,0],[0,0,-1],[0,1,0]])
    np.testing.assert_allclose(a.xyz,g['xyz'][0]@m.T,atol=1e-7)
    np.testing.assert_allclose(a.dc,g['features_dc'][0,:,0],atol=0)
    np.testing.assert_allclose(np.exp(a.scale_log),g['scaling'][0],rtol=1e-6)
    np.testing.assert_allclose(1/(1+np.exp(-a.opacity_logit)),g['opacity'][0,:,0],atol=1e-7)
    r=matrix(g['rotation'][0][:,[1,2,3,0]]); rr=matrix(a.xyzw)
    np.testing.assert_allclose(rr,m@r,atol=5e-7)
    ax=r*g['scaling'][0][:,None,:]; ax2=rr*np.exp(a.scale_log)[:,None,:]
    np.testing.assert_allclose(ax2@ax2.transpose(0,2,1),m@(ax@ax.transpose(0,2,1))@m.T,atol=2e-9)


@pytest.mark.parametrize('field,value',[('xyz',np.nan),('features_dc',np.inf),('scaling',0),('opacity',1.01),('opacity',-.1),('rotation',0),('xyz',2048)])
def test_invalid_attributes(field,value):
    g=sample();g[field][0,0]=value
    with pytest.raises(ValueError): attributes(g)


@pytest.mark.parametrize('n',[0,32767,32769,1048608,True])
def test_count_limits(n):
    with pytest.raises(ValueError): check_count(n)


def test_valid_count_and_shapes():
    for n in (32768,262144,1048576): check_count(n)
    g=sample(); g['features_dc']=np.zeros((1,64,3,3),'f4')
    with pytest.raises(ValueError): attributes(g)
    with pytest.raises(ValueError): attributes(sample(),expected_count=32)


def test_transparent_input(tmp_path):
    im=Image.new('RGBA',(200,100)); im.paste((255,0,0,255),(30,10,170,90))
    p=tmp_path/'x.png';im.save(p)
    result=prepare(load_image(p),remove=lambda _:pytest.fail('already has alpha'))
    assert result.mode=='RGB' and result.size==(1024,1024)
    assert result.getpixel((0,0))==(0,0,0) and result.getpixel((512,512))==(255,0,0)
    x1,y1,x2,y2=result.getbbox(); assert x2-x1==819 and abs((y2-y1)-468)<=1


def test_opaque_and_empty():
    im=Image.new('RGB',(20,10),'white'); calls=[]
    def remover(img): calls.append(True); return img
    assert prepare(im,remove=remover).size==(1024,1024) and calls==[True]
    prepare(im,background='keep',remove=lambda _:pytest.fail('keep must not remove'))
    with pytest.raises(ValueError): prepare(Image.new('RGBA',(10,10)))


def test_reject_images(tmp_path):
    p=tmp_path/'bad.bmp';Image.new('RGB',(10,10)).save(p)
    with pytest.raises(ValueError): load_image(p)
    p=tmp_path/'bad.png';p.write_bytes(b'not image')
    with pytest.raises(OSError): load_image(p)


def test_ply_reference(tmp_path):
    from server.convert import ply_count
    a=attributes(sample()); p=tmp_path/'ref.ply'; write_reference_ply(a,p)
    assert ply_count(p)==64
    raw=p.read_bytes(); data=np.frombuffer(raw.split(b'end_header\n',1)[1],dtype='<f4').reshape(-1,17)
    np.testing.assert_array_equal(data[:,:3],a.xyz)
    np.testing.assert_array_equal(data[:,-4:],a.xyzw[:,[3,0,1,2]])


@pytest.mark.skipif(importlib.util.find_spec('spz') is None,reason='Requires pinned official SPZ encoder')
def test_official_spz_parity(tmp_path):
    a=attributes(sample(32768)); path=tmp_path/'direct.spz'; meta=encode(a,path)
    assert meta['gaussian_count']==32768
    errors=compare_reference(a,path,tmp_path)
    assert errors['positions']==0


def test_snapshot_pins(monkeypatch,tmp_path):
    b=tmp_path/'blocks';b.mkdir(); w=tmp_path/'weights';w.mkdir()
    for f in ('modular_config.json','modular_model_index.json'): (b/f).touch()
    for name in COMPONENTS:
        d=w/name;d.mkdir();(d/'config.json').touch();(d/'model.safetensors').touch()
    calls=[]
    def fake(repo,**kwargs): calls.append((repo,kwargs));return str(b if 'blocks' in repo else w)
    monkeypatch.setitem(sys.modules,'huggingface_hub',SimpleNamespace(snapshot_download=fake))
    assert snapshots(tmp_path/'cache')==(b,w)
    assert [c[1]['revision'] for c in calls]==[BLOCKS_REV,WEIGHTS_REV]
    assert all(c[1]['local_files_only'] for c in calls)
    snapshots(tmp_path/'cache',download=True)
    assert all(not c[1]['local_files_only'] for c in calls[2:])


def test_pipeline_lazy_reuse_and_offline_paths(monkeypatch,tmp_path):
    from generators.idol import pipeline
    calls=[]
    class FakePipe:
        def load_components(self,**kw): calls.append(('weights',kw))
        def to(self,device): calls.append(('device',device));return self
    class FakeModular:
        @staticmethod
        def from_pretrained(*args,**kwargs): calls.append(('blocks',args,kwargs));return FakePipe()
    cuda=SimpleNamespace(is_available=lambda:True,is_bf16_supported=lambda:True,synchronize=lambda:None,
                         empty_cache=lambda:calls.append(('empty',)))
    monkeypatch.setitem(sys.modules,'torch',SimpleNamespace(cuda=cuda,bfloat16='bf16'))
    monkeypatch.setitem(sys.modules,'diffusers',SimpleNamespace(ModularPipeline=FakeModular))
    monkeypatch.setattr(pipeline,'version',lambda _: '0.43.0')
    monkeypatch.setattr(pipeline,'snapshots',lambda _:(tmp_path/'blocks',tmp_path/'weights'))
    p=pipeline.IdolPipeline(tmp_path);assert p.pipe is None and not calls
    assert p.load()>=0 and p.load()==0
    assert [c[0] for c in calls]==['blocks','weights','device']
    assert calls[0][2]['local_files_only'] and calls[1][1]['local_files_only']
    assert set(calls[1][1]['pretrained_model_name_or_path'])==set(COMPONENTS)
    p.close(); assert p.pipe is None and calls[-1]==('empty',)


def test_pipeline_output_and_arguments(monkeypatch,tmp_path):
    from generators.idol.pipeline import IdolPipeline
    from contextlib import nullcontext
    calls=[]; n=32768
    class FakeGenerator:
        def __init__(self,device): assert device=='cuda'
        def manual_seed(self,seed): assert seed==42; return self
    def infer(**kw): calls.append(kw); return {'gaussians':sample(n)}
    p=IdolPipeline(tmp_path);p.pipe=infer
    p.torch=SimpleNamespace(cuda=SimpleNamespace(synchronize=lambda:None),inference_mode=nullcontext,Generator=FakeGenerator)
    a,secs,transfer=p.generate(Image.new('RGB',(1024,1024)),n,42)
    assert a.count==n and secs>=0 and transfer>=0
    assert calls[0]['num_gaussians']==n and calls[0]['num_inference_steps']==50 and calls[0]['output']=='gaussians'


def test_worker_failed_no_output(monkeypatch,tmp_path):
    from generators.idol import worker, pipeline
    class FakeRunner:
        def __init__(self,cache): pass
        def close(self): pass
    monkeypatch.setattr(pipeline,'IdolPipeline',FakeRunner)
    monkeypatch.setitem(sys.modules,'torch',SimpleNamespace(cuda=SimpleNamespace(is_available=lambda:False)))
    monkeypatch.setenv('HF_HUB_OFFLINE','0')
    p=tmp_path/'image.png';Image.new('RGB',(16,16),'white').save(p)
    out=tmp_path/'out'
    with pytest.raises(RuntimeError,match='CUDA unavailable'):
        worker.main(['generate','--input',str(p),'--output-dir',str(out),'--background','keep'])
    assert not out.exists() and not list(tmp_path.glob('.idol-*'))


def test_spz_revision(monkeypatch):
    import importlib.metadata as metadata
    import json
    from generators.idol.models import check_spz_revision, SPZ_REV
    monkeypatch.setattr(metadata,'distribution',lambda _:SimpleNamespace(read_text=lambda _:json.dumps({'vcs_info':{'commit_id':SPZ_REV}})))
    check_spz_revision()
    monkeypatch.setattr(metadata,'distribution',lambda _:SimpleNamespace(read_text=lambda _:'{}'))
    with pytest.raises(RuntimeError,match='revision mismatch'): check_spz_revision()
