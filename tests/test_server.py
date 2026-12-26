import base64, ctypes as C, hashlib, importlib.util, io, json, struct
from pathlib import Path
import numpy as np
import pytest
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec,utils
from fastapi.testclient import TestClient
from PIL import Image
from server.config import Config
from server.main import create_app
from server.formats import zstd,inspect_spz,FormatError,EXT

KEY='test-only-'+('x'*32)
AUTH={'Authorization':'Bearer '+KEY}

def compress(data):
    lib=zstd(); lib.ZSTD_compressBound.argtypes=[C.c_size_t];lib.ZSTD_compressBound.restype=C.c_size_t
    lib.ZSTD_compress.argtypes=[C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.c_int];lib.ZSTD_compress.restype=C.c_size_t
    dst=C.create_string_buffer(lib.ZSTD_compressBound(len(data)));n=lib.ZSTD_compress(dst,len(dst),data,len(data),3);assert not lib.ZSTD_isError(n);return dst.raw[:n]

def spz_data(degree=0,n=3,rot=None,alpha=None):
    raw=[bytes(n*9), bytes([200])*n if alpha is None else alpha,bytes([128])*n*3,bytes([128])*n*3,struct.pack('<I',3<<30)*n if rot is None else rot]
    if degree:raw.append(bytes(n*3*((degree+1)**2-1)))
    compressed=[compress(x) for x in raw]
    return struct.pack('<4sIIBBBBI12s',b'NGSP',4,n,degree,12,0,len(raw),32,bytes(12))+b''.join(struct.pack('<QQ',len(c),len(r)) for c,r in zip(compressed,raw))+b''.join(compressed)

def glb_data(animated=True):
    views=[];access=[];binary=bytearray()
    def add(v,t):
        b=np.asarray(v,dtype='<f4').tobytes();views.append(dict(buffer=0,byteOffset=len(binary),byteLength=len(b)));binary.extend(b);access.append(dict(bufferView=len(views)-1,componentType=5126,count=len(v),type=t));return len(access)-1
    attrs={'POSITION':add([[1,0,0],[0,1,0]],'VEC3'),EXT+':ROTATION':add([[0,0,0,1]]*2,'VEC4'),EXT+':SCALE':add([[.1,.1,.1]]*2,'VEC3'),EXT+':OPACITY':add([[1],[.8]],'SCALAR'),EXT+':SH_DEGREE_0_COEF_0':add([[0,0,0]]*2,'VEC3')}
    d=dict(asset={'version':'2.0'},extensionsUsed=[EXT],scene=0,scenes=[{'nodes':[0]}],nodes=[{'mesh':0}],meshes=[{'primitives':[{'mode':0,'attributes':attrs,'extensions':{EXT:{'kernel':'ellipse','colorSpace':'lin_rec709_display'}}}]}],bufferViews=views,accessors=access,buffers=[{}])
    if animated:
        t=add([[0],[2]],'SCALAR');v=add([[0,0,0],[0,1,0]],'VEC3');d['animations']=[{'samplers':[{'input':t,'output':v}], 'channels':[{'sampler':0,'target':{'node':0,'path':'translation'}}]}]
    d['buffers'][0]['byteLength']=len(binary);j=json.dumps(d).encode();j+=b' '*(-len(j)%4)
    return struct.pack('<4sII',b'glTF',2,28+len(j)+len(binary))+struct.pack('<II',len(j),0x4e4f534a)+j+struct.pack('<II',len(binary),0x004e4942)+binary

def b64(s):return base64.urlsafe_b64decode(s+'='*(-len(s)%4))
def verify(e,pem):
    a,b,c=e['signature'].split('.');head=json.loads(b64(a));assert head['alg']=='ES256';payload=json.loads(b64(b));assert payload==e['manifest'];pub=serialization.load_pem_public_key(pem.encode());assert head['kid']==hashlib.sha256(pub.public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).hexdigest();sig=b64(c);assert len(sig)==64;pub.verify(utils.encode_dss_signature(int.from_bytes(sig[:32],'big'),int.from_bytes(sig[32:],'big')),(a+'.'+b).encode(),ec.ECDSA(hashes.SHA256()));return payload

@pytest.fixture
def client(tmp_path):return TestClient(create_app(Config(tmp_path,KEY)))

def upload(c,data,filename='a.spz',kind='objects',**extra):
    files={'model':(filename,data,'application/octet-stream'),**extra};return c.post('/v1/'+kind,headers=AUTH,data={'name':'Train model','tags':'one,two'},files=files)

@pytest.mark.parametrize('degree',range(5))
def test_spz_degrees(client,degree):
    data=spz_data(degree);r=upload(client,data);assert r.status_code==201,r.text;e=r.json();pub=client.get('/v1/signing-key',headers=AUTH).json()['public_key_pem'];m=verify(e,pub);assert m['sh_degree']==degree and m['gaussian_count']==3;url='/v1/objects/'+m['id'];download=client.get(url+'/content',headers=AUTH);assert download.content==data;assert hashlib.sha256(download.content).hexdigest()==m['files']['content']['sha256'];assert int(download.headers['Content-Length'])==len(data);assert client.get(url,headers=AUTH).json()==e

@pytest.mark.parametrize('bad',[lambda d:d[:-1],lambda d:d+b'x',lambda d:d[:14]+b'\x02'+d[15:],lambda d:d[:8]+struct.pack('<I',999999999)+d[12:],lambda d:spz_data(rot=struct.pack('<I',0xffffffff)*3),lambda d:spz_data(alpha=bytes(3)),lambda d:d[:32]+struct.pack('<Q',2**63)+d[40:],lambda d:d[:4]+struct.pack('<I',3)+d[8:]])
def test_bad_spz(client,bad):
    r=upload(client,bad(spz_data()));assert r.status_code==422,r.text;assert client.get('/v1/objects',headers=AUTH).json()['total']==0

def test_glb_preserved(client):
    data=glb_data();r=upload(client,data,'test.glb');assert r.status_code==201,r.text;m=r.json()['manifest'];assert m['animated'] and m['animation_duration']==2.;assert client.get('/v1/objects/'+m['id']+'/content',headers=AUTH).content==data

def test_glb_bad(client):
    for data in [glb_data()[:-1],b'not glb']:
        assert upload(client,data,'a.glb').status_code==422

def test_camera_thumbnail(client):
    image=io.BytesIO();Image.new('RGB',(10,12),'red').save(image,format='PNG');cam=[dict(id=0,img_name='a',width=100,height=100,fx=50,fy=50,position=[0,0,0],rotation=[[1,0,0],[0,1,0],[0,0,1]])];camdata=json.dumps(cam).encode();r=upload(client,spz_data(),kind='scenes',camera=('camera.json',camdata),thumbnail=('a.png',image.getvalue()));assert r.status_code==201,r.text;m=r.json()['manifest'];url='/v1/scenes/'+m['id'];assert client.get(url+'/camera',headers=AUTH).content==camdata;assert m['camera_count']==1;thumb=client.get(url+'/thumbnail',headers=AUTH);assert thumb.headers['content-type']=='image/png';assert hashlib.sha256(thumb.content).hexdigest()==m['files']['thumbnail']['sha256']

def test_auth_search_delete(client):
    assert client.get('/health').status_code==200;assert client.get('/').status_code==200;assert client.get('/v1/objects').status_code==401;assert client.post('/v1/objects',data={'name':'x'},files={'model':('x.spz',spz_data())}).status_code==401
    e=upload(client,spz_data()).json();id=e['manifest']['id'];url='/v1/objects/'+id
    assert client.get('/v1/objects?q=train',headers=AUTH).json()['total']==1;assert client.get('/v1/objects?q=%25',headers=AUTH).json()['total']==0;assert client.get('/v1/scenes/'+id,headers=AUTH).status_code==404;assert client.delete(url).status_code==401;assert client.delete(url,headers=AUTH).status_code==200;assert client.get(url,headers=AUTH).status_code==404

def test_signing_persistence_and_unsigned(tmp_path):
    cfg=Config(tmp_path,KEY);c=TestClient(create_app(cfg));e=upload(c,spz_data()).json();kid=c.get('/v1/info',headers=AUTH).json()['kid'];c=TestClient(create_app(cfg));assert c.get('/v1/info',headers=AUTH).json()['kid']==kid;assert c.get('/v1/objects/'+e['manifest']['id'],headers=AUTH).json()==e
    (tmp_path/'signing-key.pem').unlink();with_error=False
    with pytest.raises(RuntimeError):create_app(cfg)
    c=TestClient(create_app(Config(tmp_path/'unsigned',KEY,signing=False,public_read=True)));r=upload(c,spz_data());assert r.status_code==201 and r.json()['signature'] is None;assert c.get('/v1/objects').status_code==200;assert c.delete('/v1/objects/'+r.json()['manifest']['id']).status_code==401

def test_tamper(client):
    e=upload(client,spz_data()).json();pub=client.get('/v1/signing-key',headers=AUTH).json()['public_key_pem'];e['manifest']['name']='tampered';with_error=False
    with pytest.raises(AssertionError):verify(e,pub)
    a,b,c=e['signature'].split('.');bad=bytearray(b64(c));bad[0]^=1;e['signature']=a+'.'+b+'.'+base64.urlsafe_b64encode(bad).rstrip(b'=').decode();e['manifest']=json.loads(b64(b))
    from cryptography.exceptions import InvalidSignature
    with pytest.raises(InvalidSignature):verify(e,pub)

def test_limits(tmp_path):
    c=TestClient(create_app(Config(tmp_path,KEY,max_upload=128)));assert upload(c,spz_data()).status_code==413

@pytest.mark.skipif(importlib.util.find_spec('spz') is None,reason='Pinned official SPZ encoder unavailable')
@pytest.mark.parametrize('ext',['splat','ply'])
def test_official_conversion(client,ext):
    if ext=='splat':data=struct.pack('<6f8B',1.,2.,3.,.1,.1,.1,128,128,128,200,255,128,128,128)
    else:
        props=['x','y','z','f_dc_0','f_dc_1','f_dc_2','opacity','scale_0','scale_1','scale_2','rot_0','rot_1','rot_2','rot_3'];data=('ply\nformat binary_little_endian 1.0\nelement vertex 1\n'+''.join('property float '+p+'\n' for p in props)+'end_header\n').encode()+struct.pack('<14f',1,2,3,0,0,0,2,-2,-2,-2,1,0,0,0)
    r=upload(client,data,'a.'+ext);assert r.status_code==201,r.text;assert r.json()['manifest']['format']=='spz';assert r.json()['manifest']['source_format']==ext
