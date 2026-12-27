"""Independent adapter for the reviewed upstream UniSHARP CLI.

CPU-only tests can check preparation and PLY translation without importing torch.
The upstream program is executed once per job in a child process (Linux).
"""
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import numpy as np
from PIL import Image
from server.formats import MAX_RECORDS, MAX_SPZ, inspect_spz, inspect_camera, require
from server.convert import convert, ply_count

REPO_REV='5263322553d3e6eff405976dc900bc5de36b7ba8'
UNIK3D_REV='29f7862f3c3ee79c53ef0153dfc901ce511df575'
CHECKPOINT_SHA256='1ccc570f51f9025431f4a5d672ab1e6f90a70d4b9383ada1d9a9b7a6755dd4f7'
VERTEX=('x','y','z','f_dc_0','f_dc_1','f_dc_2','opacity','scale_0','scale_1','scale_2','rot_0','rot_1','rot_2','rot_3')
# The exact reviewed upstream PLY contains these fixed-size supplementary elements.
SUPPLEMENT=(('extrinsic',16,'float'),('intrinsic',9,'float'),('image_size',2,'uint'),('frame',2,'int'),('disparity',2,'float'),('color_space',1,'uchar'),('version',3,'uchar'))


def prepare_scene(image,projection):
    if projection not in ('perspective','panorama'):raise ValueError('Unsupported projection')
    im=image.convert('RGBA');w,h=im.size
    if min(w,h)<4 or im.getchannel('A').getextrema()!=(255,255):raise ValueError('Scene requires an opaque image')
    if projection=='panorama' and w!=2*h:raise ValueError('ERP must have exact 2:1 aspect ratio')
    limit=1280 if projection=='panorama' else 768
    scale=min(1.0,limit/max(w,h))
    if projection=='panorama':
        height=max(4,round(h*scale));size=(height*2,height)
    else:size=(round(w*scale),round(h*scale))
    if min(size)<4:raise ValueError('Scene image too narrow after resize')
    return im.convert('RGB').resize(size,Image.Resampling.LANCZOS)


def canonical_ply(source,target):
    """Strip only the known metadata elements, preserving RDF SH0 attributes.

    UniSHARP emits OpenCV camera-frame positions, standard WXYZ rotations,
    log scales, sRGB SH0 and opacity logits. Identity source extrinsic is required.
    The PLY loader on the CPU server intentionally accepts vertex-only PLY.
    """
    require(0<source.stat().st_size<=MAX_SPZ,'UniSHARP PLY outside size limit')
    with source.open('rb') as f:
        lines=[];length=0
        while True:
            raw=f.readline(4097);length+=len(raw)
            require(raw and len(raw)<=4096 and length<=65536,'Bad PLY header')
            line=raw.decode('ascii').strip();lines.append(line)
            if line=='end_header':break
        require(lines[:2]==['ply','format binary_little_endian 1.0'],'Expected little-endian binary PLY')
        # Ignore only comments, never unknown elements, properties, or list types.
        data=[line for line in lines[2:-1] if not line.startswith(('comment ','obj_info '))]
        first=data[0].split() if data else []
        require(len(first)==3 and first[:2]==['element','vertex'],'Expected vertex element first')
        n=int(first[2]);require(0<n<=MAX_RECORDS,'UniSHARP count exceeds Viewer limit; use smaller source image')
        expected=[f'property float {v}' for v in VERTEX]
        for name,count,kind in SUPPLEMENT:expected.extend([f'element {name} {count}',f'property {kind} {name}'])
        require(data[1:]==expected,'Unexpected UniSHARP PLY schema')
        sizes={'float':4,'uint':4,'int':4,'uchar':1};tail=sum(count*sizes[kind] for _,count,kind in SUPPLEMENT)
        nbytes=n*len(VERTEX)*4
        require(source.stat().st_size==length+nbytes+tail,'PLY byte length mismatch')
        f.seek(length+nbytes);ext=np.frombuffer(f.read(64),dtype='<f4').reshape(4,4)
        require(np.allclose(ext,np.eye(4),rtol=0,atol=1e-6),'Expected source-centered identity extrinsic')
        f.seek(-4,os.SEEK_END)
        require(f.read(4)==bytes([0,1,5,0]),'Unexpected colour space or PLY metadata version')
    a=np.memmap(source,mode='r',dtype='<f4',offset=length,shape=(n,len(VERTEX)))
    with target.open('xb') as f:
        f.write(('ply\nformat binary_little_endian 1.0\nelement vertex '+str(n)+'\n'+'\n'.join(f'property float {v}' for v in VERTEX)+'\nend_header\n').encode('ascii'))
        for start in range(0,n,65536):
            b=np.array(a[start:start+65536],copy=True)
            # Upstream logit(0 or 1) gives legitimate +/-inf limits; reject NaNs.
            op=b[:,6];require(not np.isnan(op).any(),'NaN opacity')
            b[:,6]=np.clip(op,-16.118095,16.118095)
            require(np.isfinite(b).all(),'Nonfinite geometry or colour')
            require((np.abs(b[:,:3])<2047.999).all(),'Position outside SPZ range')
            q=b[:,10:14];norm=np.linalg.norm(q.astype(np.float64),axis=1)
            require((np.abs(norm-1)<.04).all(),'Invalid quaternion')
            f.write(b.astype('<f4',copy=False).tobytes())
    del a
    require(ply_count(target)==n,'Canonical PLY validation failed')
    return n


def reference_camera(path):
    # INRIA represents perspective only. This is a virtual 90-degree start view
    # at the source center, not an invented calibration of an ERP camera.
    path.write_text(json.dumps([dict(id=0,img_name='source-center-virtual',width=512,height=512,fx=256.,fy=256.,position=[0.,0.,0.],rotation=[[1.,0.,0.],[0.,1.,0.],[0.,0.,1.]])]),encoding='utf-8')
    inspect_camera(path)


def verify_checkout(root,revision):
    result=subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],text=True).strip()
    if result!=revision:raise RuntimeError('Upstream Git revision mismatch: '+str(root))
    if subprocess.check_output(['git','-C',str(root),'status','--porcelain','--untracked-files=no'],text=True).strip():raise RuntimeError('Upstream tracked sources modified: '+str(root))


def child_env():
    # Do not intentionally transmit the admin/worker token to external code.
    allowed={'PATH','HOME','USER','LOGNAME','LANG','LC_ALL','LD_LIBRARY_PATH','CUDA_HOME','CUDA_PATH','CUDA_VISIBLE_DEVICES','NVIDIA_VISIBLE_DEVICES','NVIDIA_DRIVER_CAPABILITIES','HF_HOME','HF_HUB_CACHE','TORCH_HOME','XDG_CACHE_HOME','TMPDIR','VIRTUAL_ENV','PYTORCH_CUDA_ALLOC_CONF','PYTORCH_ALLOC_CONF','MAX_JOBS','TORCH_CUDA_ARCH_LIST'}
    return {k:v for k,v in os.environ.items() if k in allowed}


def execute(argv,cwd,check,timeout=1500):
    """Terminate the process group on cancellation, timeout or interruption."""
    with subprocess.Popen(argv,cwd=cwd,env=child_env(),start_new_session=True) as proc:
        deadline=time.monotonic()+timeout
        try:
            while proc.poll() is None:
                check()
                if time.monotonic()>=deadline:raise TimeoutError('UniSHARP inference timed out')
                time.sleep(.25)
            check()
            if proc.returncode:raise RuntimeError(f'UniSHARP exited with status {proc.returncode}')
        finally:
            if proc.poll() is None:
                try:os.killpg(proc.pid,signal.SIGTERM)
                except ProcessLookupError:pass
                try:proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    try:os.killpg(proc.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                    proc.wait()


class UniSharp:
    def __init__(self,root,checkpoint,accepted):
        if not accepted:raise ValueError('Explicitly accept upstream non-commercial license')
        if root is None or checkpoint is None:raise ValueError('Specify --unisharp-root and --checkpoint')
        self.root=Path(root).resolve();self.checkpoint=Path(checkpoint).resolve()
        verify_checkout(self.root,REPO_REV);verify_checkout(self.root/'UniK3D',UNIK3D_REV)
        with self.checkpoint.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=CHECKPOINT_SHA256:raise RuntimeError('UniSHARP checkpoint SHA-256 mismatch')
        from generators.idol.models import check_spz_revision
        check_spz_revision()
    def generate(self,image,projection,work,hb):
        prepared=prepare_scene(image,projection);source=work/'source.png';prepared.save(source)
        output=work/'upstream';output.mkdir()
        hb.stage('loading');hb.stage('generating')
        execute([sys.executable,str(self.root/'scripts/infer_unisharp.py'),'--checkpoint',str(self.checkpoint),'--image',str(source),'--out-dir',str(output),'--device','cuda:0','--camera',projection,'--save-ply'],self.root,hb.check)
        # Upstream creates one subdirectory per input; never select an arbitrary result.
        candidates=list(output.glob('*/gaussians.ply'))
        if len(candidates)!=1:raise RuntimeError('Expected exactly one upstream PLY')
        metadata=json.loads((candidates[0].parent/'metadata.json').read_text())
        if metadata.get('camera_kind')!=projection:raise RuntimeError('Unexpected upstream camera projection')
        hb.stage('encoding');clean=work/'canonical.ply';n=canonical_ply(candidates[0],clean)
        hb.check();convert(clean,work/'model.spz');meta=inspect_spz(work/'model.spz')
        require(meta['gaussian_count']==n and meta['sh_degree']==0,'SPZ count or SH degree mismatch')
        reference_camera(work/'model.cameras.json')
        return prepared
