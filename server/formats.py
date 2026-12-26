"""Conservative validation for the GaussianSplat-DotNet v0.1.9 subset."""
import ctypes as C
import ctypes.util
import json
import math
import struct
from pathlib import Path
import numpy as np

MAX_RECORDS = 2_097_152
MAX_SPZ = 256 * 1024**2
MAX_GLB = 256 * 1024**2  # server policy, narrower than viewer
EXT = 'KHR_gaussian_splatting'

class FormatError(ValueError): pass

def require(ok, message):
    if not ok: raise FormatError(message)

def strict_json(data):
    def unique(pairs):
        result = {}
        for k,v in pairs:
            require(k not in result, 'Duplicate JSON member')
            result[k] = v
        return result
    def bad(s): raise FormatError('Nonfinite JSON number')
    return json.loads(data, object_pairs_hook=unique, parse_constant=bad)

def exact(f,n):
    v=f.read(n); require(len(v)==n,'Truncated file'); return v

def zstd():
    lib=C.CDLL(ctypes.util.find_library('zstd') or 'libzstd.so.1')
    for name in ['ZSTD_findFrameCompressedSize','ZSTD_decompress','ZSTD_isError']:
        fn=getattr(lib,name); fn.restype=C.c_size_t if name!='ZSTD_isError' else C.c_uint
    lib.ZSTD_findFrameCompressedSize.argtypes=[C.c_void_p,C.c_size_t]
    lib.ZSTD_decompress.argtypes=[C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t]
    lib.ZSTD_isError.argtypes=[C.c_size_t]
    return lib

def expand(lib, src, expected):
    require(len(src)>=6 and src[:4]==b'\x28\xb5\x2f\xfd','Expected ordinary Zstandard frame')
    d=src[4]; require(not d&0x18,'Unsupported frame descriptor')
    p=5; single=bool(d&32); window=0
    if not single:
        wd=src[p];p+=1; basis=1 << (10+(wd>>3));window=basis+(basis>>3)*(wd&7)
    dl=(0,1,2,4)[d&3]; sl=(1 if single else 0,2,4,8)[d>>6]
    require(p+dl+sl<=len(src) and not any(src[p:p+dl]),'Invalid frame or dictionary')
    p+=dl
    if sl:
        size=int.from_bytes(src[p:p+sl],'little')+(256 if sl==2 else 0)
        require(size==expected,'Zstandard content size mismatch')
        if single: window=size
    require(window<=MAX_SPZ,'Zstandard window too large')
    n=lib.ZSTD_findFrameCompressedSize(src,len(src))
    require(not lib.ZSTD_isError(n) and n==len(src),'Invalid or concatenated Zstandard frame')
    out=bytearray(expected); buf=(C.c_char*expected).from_buffer(out)
    n=lib.ZSTD_decompress(buf,expected,src,len(src))
    require(not lib.ZSTD_isError(n) and n==expected,'Zstandard decompression failed or length mismatch')
    return out

def inspect_spz(path):
    length=path.stat().st_size; require(32<=length<=MAX_SPZ,'SPZ file size outside limit')
    lib=zstd()
    with path.open('rb') as f:
        magic,v,n,degree,frac,flags,streams,toc,res=struct.unpack('<4sIIBBBBI12s',exact(f,32))
        require(magic==b'NGSP' and v==4,'Only extension-free SPZ v4 is accepted')
        require(0<n<=MAX_RECORDS and degree<=4 and frac<=30,'SPZ point count, SH degree or fractional bits invalid')
        require(flags&~1==0 and toc==32 and res==bytes(12),'SPZ extensions/unknown fields unsupported')
        strides=[9,1,3,3,4]+([3*((degree+1)**2-1)] if degree else [])
        require(streams==len(strides),'SPZ stream count mismatch')
        entries=[struct.unpack('<QQ',exact(f,16)) for _ in strides]
        require(sum(c for c,r in entries)==length-f.tell(),'SPZ TOC size mismatch')
        retained=0
        for i,((c,r),stride) in enumerate(zip(entries,strides)):
            require(c>0 and r==n*stride,'SPZ TOC entry mismatch')
            raw=expand(lib,exact(f,c),r)
            if i==1: retained=int(np.count_nonzero(np.frombuffer(raw,dtype='u1')))
            if i==4:
                q=np.frombuffer(raw,dtype='<u4')
                for off in range(0,len(q),65536):
                    p=q[off:off+65536]; s=sum(((p>>shift)&511).astype(np.float64)**2 for shift in (0,10,20))/(2*511**2)
                    require(bool((s<=1.000001).all()),'Invalid packed quaternion')
            del raw
        require(retained>0,'No visible Gaussian')
    return dict(format='spz',gaussian_count=n,retained_count=retained,sh_degree=degree,animated=False,coordinate_system='RDF',stored_coordinate_system='RUB',antialiased=bool(flags&1))

def inspect_glb(path):
    """Narrow float32, uncompressed, self-contained Gaussian GLB / TRS subset.
    Not a general Khronos validator; actual viewer roundtrip is a release gate.
    """
    size=path.stat().st_size; require(28<=size<=MAX_GLB,'GLB file size outside limit')
    with path.open('rb') as f:
        magic,ver,total=struct.unpack('<4sII',exact(f,12)); require(magic==b'glTF' and ver==2 and total==size,'Invalid GLB header')
        n,typ=struct.unpack('<II',exact(f,8)); require(0<n<=4*1024**2 and n%4==0 and typ==0x4e4f534a,'Invalid GLB JSON chunk')
        d=strict_json(exact(f,n)); n,typ=struct.unpack('<II',exact(f,8)); require(n%4==0 and typ==0x004e4942 and n==size-f.tell(),'Expected single BIN chunk'); binary=exact(f,n)
    require(d['asset']['version']=='2.0','glTF 2.0 required')
    require(set(d.get('extensionsUsed',[]))<={EXT} and set(d.get('extensionsRequired',[]))<={EXT},'Unsupported GLB extension')
    require(not any(d.get(k) for k in ('skins','images','textures','cameras')),'Unsupported GLB resource')
    buffers=d['buffers']; require(len(buffers)==1 and 'uri' not in buffers[0] and 0<=len(binary)-buffers[0]['byteLength']<=3,'Self-contained GLB required')
    views=d['bufferViews']; acc=d['accessors']; require(len(views)<=4096 and len(acc)<=4096,'Too many GLB accessors')
    def index(seq,i):
        require(type(i) is int and 0<=i<len(seq),'GLB index out of range');return seq[i]
    cache={}; work=0
    def read(i,t):
        nonlocal work
        a=index(acc,i); require(a['type']==t and a['componentType']==5126 and not a.get('normalized') and 'sparse' not in a,'Only float32 non-sparse accessors supported')
        if i in cache:return cache[i]
        v=index(views,a['bufferView']); require(v['buffer']==0,'Invalid GLB buffer')
        nc={'SCALAR':1,'VEC3':3,'VEC4':4}[t]; off=v.get('byteOffset',0); local=a.get('byteOffset',0); length=v['byteLength']; stride=v.get('byteStride',nc*4); count=a['count']
        require(all(type(x) is int for x in (off,local,length,stride,count)) and 0<count<=MAX_RECORDS and min(off,local,length)>=0 and stride>=nc*4 and stride%4==0 and (off+local)%4==0 and off+length<=buffers[0]['byteLength'] and local+(count-1)*stride+nc*4<=length,'Invalid accessor bounds')
        work+=count*nc*4; require(work<=512*1024**2,'GLB accessor work budget exceeded')
        arr=np.ndarray((count,nc),dtype='<f4',buffer=binary,offset=off+local,strides=(stride,4)); require(bool(np.isfinite(arr).all()),'Nonfinite GLB data'); cache[i]=arr; return arr
    def vector(v,n):
        a=np.asarray(v,dtype=np.float64); require(a.shape==(n,) and bool(np.isfinite(a).all()) and bool((np.abs(a)<=1e8).all()),'Invalid node transform'); return a
    def unit(a):return bool((np.abs(np.sum(a.astype(np.float64)**2,axis=-1)-1)<.04).all())
    nodes=d['nodes']; require(0<len(nodes)<=4096,'Invalid node count'); parents={}
    for i,node in enumerate(nodes):
        require(not any(k in node for k in ('matrix','skin','weights','extensions')),'Only plain TRS nodes supported')
        vector(node.get('translation',[0,0,0]),3); require(unit(vector(node.get('rotation',[0,0,0,1]),4)),'Invalid node rotation'); require(bool((vector(node.get('scale',[1,1,1]),3)>0).all()),'Invalid node scale')
        for child in node.get('children',[]):
            index(nodes,child); require(child!=i and child not in parents,'Invalid node parent'); parents[child]=i
    active=set()
    def visit(i,depth):
        node=index(nodes,i); require(i not in active and depth<=64,'Invalid hierarchy'); active.add(i)
        for c in node.get('children',[]):visit(c,depth+1)
    for i in index(d['scenes'],d.get('scene',0))['nodes']:
        require(i not in parents,'Invalid root');visit(i,0)
    require(len(active)==len(nodes),'Inactive nodes unsupported in this server subset')
    count=0; spaces=set()
    for i in active:
        node=nodes[i]
        if 'mesh' not in node:continue
        for p in index(d['meshes'],node['mesh'])['primitives']:
            require(p.get('mode',4)==0 and not any(k in p for k in ('indices','targets','material')) and set(p['extensions'])=={EXT},'Only unindexed Gaussian POINTS supported')
            e=p['extensions'][EXT]; require(e.get('kernel')=='ellipse' and e.get('projection','perspective')=='perspective' and e.get('sortingMethod','cameraDistance')=='cameraDistance','Unsupported Gaussian primitive')
            cs=e['colorSpace']; require(cs in ('lin_rec709_display','srgb_rec709_display'),'Unsupported color space'); spaces.add(cs)
            at=p['attributes']; specs={'POSITION':'VEC3',EXT+':ROTATION':'VEC4',EXT+':SCALE':'VEC3',EXT+':OPACITY':'SCALAR',EXT+':SH_DEGREE_0_COEF_0':'VEC3'}
            require(set(at)<=set(specs)|{'COLOR_0'},'Only SH0 float GLB supported')
            vals={k:read(at[k],t) for k,t in specs.items()}; m=len(vals['POSITION']); require(all(len(x)==m for x in vals.values()),'Attribute count mismatch')
            require(unit(vals[EXT+':ROTATION']) and bool((vals[EXT+':SCALE']>0).all()) and bool(((vals[EXT+':OPACITY']>=0)&(vals[EXT+':OPACITY']<=1)).all()),'Invalid Gaussian attributes')
            require(bool((np.abs(vals['POSITION'])<=1e8).all()) and bool((vals[EXT+':SCALE']<=1e8).all()),'Geometry outside server limits')
            if 'COLOR_0' in at: require(len(read(at['COLOR_0'],'VEC4'))==m,'COLOR_0 count mismatch')
            count+=m;require(count<=1_048_576,'GLB point count exceeds limit')
    require(count>0 and len(spaces)==1,'No supported Gaussian primitive or mixed colors')
    duration=0.; tracks=0
    for anim in d.get('animations',[]):
        used=set()
        for ch in anim['channels']:
            target=ch['target']; node=target['node']; index(nodes,node); p=target['path']; require(p in ('translation','rotation','scale') and (node,p) not in used,'Invalid TRS channel'); used.add((node,p))
            s=index(anim['samplers'],ch['sampler']); require(s.get('interpolation','LINEAR') in ('LINEAR','STEP'),'Only LINEAR/STEP supported')
            t=read(s['input'],'SCALAR')[:,0]; v=read(s['output'],'VEC4' if p=='rotation' else 'VEC3'); require(0<len(t)<=4096 and len(v)==len(t) and t[0]>=0 and bool((np.diff(t)>0).all()),'Invalid keyframes')
            require(p!='rotation' or unit(v),'Invalid rotation key'); require(p!='scale' or bool((v>0).all()),'Invalid scale key'); require(bool((np.abs(v)<=1e8).all()) and t[-1]<=3600,'Animation exceeds limit');duration=max(duration,float(t[-1]));tracks+=1;require(tracks<=4096,'Too many tracks')
    return dict(format='glb',gaussian_count=count,sh_degree=0,animated=bool(tracks),animation_duration=duration,coordinate_system='glTF_Y_UP',color_space=next(iter(spaces)))

def inspect_camera(path):
    require(path.stat().st_size<=4*1024**2,'Camera JSON too large'); data=strict_json(path.read_bytes()); require(isinstance(data,list) and 0<len(data)<=4096,'Expected INRIA camera array')
    for cam in data:
        require(isinstance(cam,dict) and all(type(cam[k]) in (int,float) and math.isfinite(cam[k]) and 0<cam[k]<=100000 for k in ('width','height','fx','fy')),'Invalid camera intrinsics')
        p=np.asarray(cam['position'],dtype=float);r=np.asarray(cam['rotation'],dtype=float)
        require(p.shape==(3,) and r.shape==(3,3) and np.isfinite(p).all() and np.isfinite(r).all() and np.max(np.abs(p))<=1e8 and np.max(np.abs(r@r.T-np.eye(3)))<.03 and abs(np.linalg.det(r)-1)<.03,'Invalid camera pose')
    return len(data)
