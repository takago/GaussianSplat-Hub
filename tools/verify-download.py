#!/usr/bin/env python3
"""Offline verification: verify a saved API envelope and its downloaded assets."""
import argparse, base64, hashlib, json, re
from pathlib import Path
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils

def b64(s):
    if not re.fullmatch(r'[A-Za-z0-9_-]+',s):raise ValueError('Invalid base64url')
    return base64.urlsafe_b64decode(s+'='*(-len(s)%4))

def authenticate_manifest(envelope,key=None,allow_unsigned=False):
    if len(json.dumps(envelope,ensure_ascii=False).encode('utf-8'))>65536:raise ValueError('Manifest envelope too large')
    manifest=envelope['manifest'];sig=envelope['signature']
    if sig is None:
        if not allow_unsigned:raise ValueError('Unsigned content rejected')
    else:
        if key is None:raise ValueError('Trusted public key required for signed content')
        a,b,c=sig.split('.');header=json.loads(b64(a));pub=serialization.load_pem_public_key(key.read_bytes())
        if not isinstance(pub,ec.EllipticCurvePublicKey) or not isinstance(pub.curve,ec.SECP256R1):raise ValueError('Expected P-256 public key')
        kid=hashlib.sha256(pub.public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).hexdigest()
        if header!={'alg':'ES256','kid':kid,'typ':'JWS'}:raise ValueError('Unexpected algorithm/key/header')
        raw=b64(c)
        if len(raw)!=64:raise ValueError('Wrong ES256 signature length')
        pub.verify(utils.encode_dss_signature(int.from_bytes(raw[:32],'big'),int.from_bytes(raw[32:],'big')),(a+'.'+b).encode('ascii'),ec.ECDSA(hashes.SHA256()))
        signed=json.loads(b64(b))
        if signed!=manifest:raise ValueError('Manifest does not match signed payload')
        manifest=signed
    if manifest['schema']!='gaussiansplat.manifest.v1' or 'content' not in manifest['files']:raise ValueError('Unsupported manifest')
    return manifest


def asset_specs(manifest):
    expected={'content':({'model.spz','model.glb'},256*1024**2),'camera':({'model.cameras.json'},4*1024**2),'thumbnail':({'thumbnail.png'},8*1024**2)}
    files=manifest['files']
    if not isinstance(files,dict) or 'content' not in files or set(files)-set(expected):raise ValueError('Unsupported assets')
    for role,info in files.items():
        names,limit=expected[role]
        if not isinstance(info,dict) or info['filename'] not in names:raise ValueError('Unexpected asset filename')
        if type(info['bytes']) is not int or not 0<info['bytes']<=limit:raise ValueError('Unexpected asset length')
        if not isinstance(info['sha256'],str) or not re.fullmatch(r'[a-f0-9]{64}',info['sha256']):raise ValueError('Invalid asset hash')
    return files


def verify(envelope,root,key=None,allow_unsigned=False):
    manifest=authenticate_manifest(envelope,key,allow_unsigned)
    for kind,info in asset_specs(manifest).items():
        p=root/info['filename']
        if p.is_symlink() or p.stat().st_size!=info['bytes']:raise ValueError('Asset length mismatch or symlink')
        with p.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
        if digest!=info['sha256']:raise ValueError('Asset hash mismatch')
    return manifest

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('envelope',type=Path);p.add_argument('directory',type=Path);p.add_argument('--public-key',type=Path);p.add_argument('--allow-unsigned',action='store_true');a=p.parse_args()
    try:
        if a.envelope.stat().st_size>65536:raise ValueError('Manifest too large')
        m=verify(json.loads(a.envelope.read_bytes()),a.directory,a.public_key,a.allow_unsigned);print('PASS:',m['id'],m['name'],'(signed)' if a.public_key else '(unsigned allowed)')
    except Exception as e:raise SystemExit('Verification failed: '+(str(e) or type(e).__name__))
