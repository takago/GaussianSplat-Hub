"""Isolated conversion process; pinned official SPZ encoder, not a custom encoder."""
import sys
from pathlib import Path
import numpy as np
from .formats import require, MAX_RECORDS


def ply_count(path):
    # Restrict native parser inputs to original binary little-endian, float32, vertex-only 3DGS.
    with path.open('rb') as f:
        lines=[]; total=0
        while True:
            raw=f.readline(4097);total+=len(raw)
            require(raw and len(raw)<=4096 and total<=65536,'Invalid PLY header')
            line=raw.decode('ascii').strip(); lines.append(line)
            if line=='end_header':break
        require(lines[:2]==['ply','format binary_little_endian 1.0'],'Only binary little-endian original 3DGS PLY supported')
        elements=[s.split() for s in lines if s.startswith('element ')]
        require(len(elements)==1 and len(elements[0])==3 and elements[0][1]=='vertex','PLY must contain only vertices')
        n=int(elements[0][2]); require(0<n<=MAX_RECORDS,'PLY count outside limit')
        props=[]
        for line in lines[2:-1]:
            if line.startswith(('comment ','obj_info ','element ')):continue
            p=line.split(); require(len(p)==3 and p[:2]==['property','float'],'Only float32 PLY vertex properties accepted');props.append(p[2])
        base={'x','y','z','f_dc_0','f_dc_1','f_dc_2','opacity',*(f'scale_{i}' for i in range(3)),*(f'rot_{i}' for i in range(4))}
        rest=[p for p in props if p.startswith('f_rest_')]
        require(len(rest) in (0,9,24,45,72) and set(rest)=={f'f_rest_{i}' for i in range(len(rest))},'Incomplete PLY SH attributes')
        require(len(props)==len(set(props)) and base<=set(props)<=base|set(rest)|{'nx','ny','nz'},'Unexpected PLY properties')
        require(path.stat().st_size==total+n*len(props)*4,'PLY byte length mismatch')
        data=np.memmap(path,dtype='<f4',mode='r',offset=total,shape=(n,len(props)))
        for i in range(0,n,65536):require(bool(np.isfinite(data[i:i+65536]).all()),'Nonfinite PLY data')
        del data
    return n


def splat_cloud(path,spz):
    dtype=np.dtype([('position','<f4',(3,)),('sigma','<f4',(3,)),('rgba','u1',(4,)),('wxyz','u1',(4,))]);size=path.stat().st_size
    require(size>0 and size%32==0 and size//32<=MAX_RECORDS,'Invalid SPLAT record count or size')
    data=np.fromfile(path,dtype=dtype)
    require(np.isfinite(data['position']).all() and np.isfinite(data['sigma']).all() and (data['sigma']>0).all(),'Invalid SPLAT geometry')
    q=(data['wxyz'][:,[1,2,3,0]].astype(np.float32)-128)/128
    length=np.linalg.norm(q,axis=1);good=length>1e-6;q[good]/=length[good,None];q[~good]=[0,0,0,1]
    alpha=np.clip(data['rgba'][:,3].astype(np.float32)/255,1e-7,1-1e-7)
    cloud=spz.GaussianCloud();cloud.sh_degree=0;cloud.positions=data['position'].flatten();cloud.scales=np.log(data['sigma']).flatten();cloud.rotations=q.flatten();cloud.alphas=np.log(alpha/(1-alpha));cloud.colors=((data['rgba'][:,:3].astype(np.float32)/255-.5)/.28209479177387814).flatten();cloud.sh=np.empty(0,dtype=np.float32)
    return cloud


def convert(source,target):
    import spz
    opts=spz.UnpackOptions();opts.to_coord=spz.CoordinateSystem.RDF
    if source.suffix=='.ply':
        n=ply_count(source);cloud=spz.load_splat_from_ply(str(source),opts);require(cloud.num_points==n,'Official PLY decode count mismatch')
    elif source.suffix=='.splat':cloud=splat_cloud(source,spz)
    else:raise ValueError('Conversion supports PLY/SPLAT only')
    require(0<cloud.num_points<=MAX_RECORDS,'Invalid decoded count')
    p=np.asarray(cloud.positions);require(np.isfinite(p).all() and (np.abs(p)<2047.999).all(),'Position exceeds SPZ 12-bit fractional range; transform model and cameras first')
    for attr in ('scales','rotations','colors','sh','alphas'):require(np.isfinite(np.asarray(getattr(cloud,attr))).all(),'Nonfinite source attributes')
    pack=spz.PackOptions();pack.from_coord=spz.CoordinateSystem.RDF;pack.version=4
    require(spz.save_spz(cloud,pack,str(target)),'Official SPZ encoder failed')

if __name__=='__main__':
    try:convert(Path(sys.argv[1]),Path(sys.argv[2]))
    except Exception as e:
        print(f'Conversion failed: {e}',file=sys.stderr);sys.exit(1)
