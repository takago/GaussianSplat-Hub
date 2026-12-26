"""Idol activated tensors -> original PLY convention -> pinned official SPZ v4.
Production path never writes PLY. Optional PLY is for independent parity tests.
"""
from dataclasses import dataclass
from pathlib import Path
import numpy as np
from server.formats import inspect_spz

MIN_COUNT, MAX_COUNT = 32768, 1048576


def check_count(n):
    if type(n) is not int or not MIN_COUNT <= n <= MAX_COUNT or n%32:
        raise ValueError('num_gaussians must be 32768..1048576 and divisible by 32')


@dataclass
class Attributes:
    xyz: np.ndarray
    dc: np.ndarray
    opacity_logit: np.ndarray
    scale_log: np.ndarray
    xyzw: np.ndarray

    @property
    def count(self): return len(self.xyz)


def _array(value):
    if hasattr(value,'detach'):
        value=value.detach().float().cpu().numpy()
    return np.asarray(value,dtype=np.float32)


def attributes(g, expected_count=None):
    xyz=_array(g['xyz'])
    if xyz.ndim!=3 or xyz.shape[0]!=1 or xyz.shape[2]!=3:
        raise ValueError(f'Expected xyz [1,N,3], got {xyz.shape}')
    n=xyz.shape[1]
    if not 0<n<=MAX_COUNT or (expected_count is not None and n!=expected_count):
        raise ValueError(f'Unexpected Gaussian count: {n}')
    def field(name, shapes):
        a=_array(g[name])
        if a.shape not in shapes or not np.isfinite(a).all():
            raise ValueError(f'Invalid {name}: {a.shape}')
        return a.reshape(n,-1)
    xyz=field('xyz',[(1,n,3)])
    dc=field('features_dc',[(1,n,3),(1,n,1,3),(1,n,3,1)])
    alpha=field('opacity',[(1,n),(1,n,1)])[:,0]
    scale=field('scaling',[(1,n,3)])
    q=field('rotation',[(1,n,4)])
    if np.any(alpha<0) or np.any(alpha>1) or np.any(scale<=0):
        raise ValueError('Idol must return activated opacity and positive scales')
    if np.any(np.abs(xyz)>=2047.999):
        raise ValueError('Position exceeds pinned SPZ encoder range')
    norms=np.linalg.norm(q.astype(np.float64),axis=1)
    if np.any(norms<1e-6) or np.any(np.abs(norms-1)>.05):
        raise ValueError('Invalid Idol WXYZ quaternion')
    # Match existing Idol recipe's +90deg X rotation (Z-up -> Y-up).
    # Then treat resulting numerical PLY world as RDF, just as server.convert.
    # This does NOT infer the semantic world frame from its Y-up label.
    pos=np.stack((xyz[:,0],-xyz[:,2],xyz[:,1]),axis=1)
    w,x,y,z=(q/norms[:,None]).T
    rot=(np.stack((x+w,y-z,z+y,w-x),axis=1)*np.sqrt(.5)).astype(np.float32)
    alpha=np.clip(alpha,1e-6,1-1e-6)
    return Attributes(pos,dc,np.log(alpha/(1-alpha)),np.log(np.maximum(scale,1e-6)),rot)


def encode(a: Attributes, target: Path):
    import spz
    cloud=spz.GaussianCloud(); cloud.sh_degree=0; cloud.antialiased=False
    cloud.positions=a.xyz.flatten(); cloud.colors=a.dc.flatten()
    cloud.scales=a.scale_log.flatten(); cloud.alphas=a.opacity_logit.flatten()
    cloud.rotations=a.xyzw.flatten(); cloud.sh=np.empty(0,dtype=np.float32)
    opts=spz.PackOptions(); opts.from_coord=spz.CoordinateSystem.RDF; opts.version=4
    if not spz.save_spz(cloud,opts,str(target)):
        raise RuntimeError('Official SPZ encoder failed')
    meta=inspect_spz(target)
    if meta['gaussian_count']!=a.count or meta['sh_degree']!=0:
        raise RuntimeError('SPZ output count/degree mismatch')
    return meta


def write_reference_ply(a: Attributes, path: Path):
    # Standard binary original 3DGS PLY, no dependency on plyfile.
    names=['x','y','z','nx','ny','nz','f_dc_0','f_dc_1','f_dc_2','opacity',
           'scale_0','scale_1','scale_2','rot_0','rot_1','rot_2','rot_3']
    data=np.concatenate((a.xyz,np.zeros_like(a.xyz),a.dc,a.opacity_logit[:,None],
                         a.scale_log,a.xyzw[:,[3,0,1,2]]),axis=1).astype('<f4')
    header='ply\nformat binary_little_endian 1.0\nelement vertex '+str(a.count)+'\n'
    header+=''.join('property float '+x+'\n' for x in names)+'end_header\n'
    with path.open('xb') as out:
        out.write(header.encode('ascii')); data.tofile(out)


def compare_reference(a: Attributes, direct: Path, folder: Path):
    """Compare decoded direct and PLY-mediated encoding; retain artifacts for visual test."""
    import spz
    from server.convert import convert
    ply=folder/'reference.ply'; encoded=folder/'reference.spz'
    write_reference_ply(a,ply); convert(ply,encoded)
    inspect_spz(encoded)
    opts=spz.UnpackOptions(); opts.to_coord=spz.CoordinateSystem.RDF
    x=spz.load_spz(str(direct),opts); y=spz.load_spz(str(encoded),opts)
    if x.num_points!=a.count or y.num_points!=a.count:
        raise RuntimeError('Reference count mismatch')
    result={}
    for name in ('positions','scales','colors','alphas','sh'):
        u=np.asarray(getattr(x,name)); v=np.asarray(getattr(y,name))
        # Alpha endpoints may be +/- infinity after inverse sigmoid.
        if u.shape!=v.shape or not np.array_equal(np.isposinf(u),np.isposinf(v)) or not np.array_equal(np.isneginf(u),np.isneginf(v)) or np.isnan(u).any() or np.isnan(v).any():
            raise RuntimeError(f'Reference mismatch: {name}')
        mask=np.isfinite(u)&np.isfinite(v)
        err=float(np.max(np.abs(u[mask]-v[mask]),initial=0))
        if err>1e-5: raise RuntimeError(f'Reference mismatch {name}: {err}')
        result[name]=err
    u=np.asarray(x.rotations).reshape(-1,4);v=np.asarray(y.rotations).reshape(-1,4)
    err=float(np.max(np.minimum(np.linalg.norm(u-v,axis=1),np.linalg.norm(u+v,axis=1)),initial=0))
    if not np.isfinite(err) or err>0.005: raise RuntimeError(f'Reference rotation mismatch: {err}')
    result['rotations_sign_invariant']=err
    return result
