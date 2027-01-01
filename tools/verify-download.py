#!/usr/bin/env python3
"""Offline verification: verify a saved API envelope and its downloaded assets."""
import argparse, hashlib, json, re
from pathlib import Path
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


def verify(envelope,root):
    if len(json.dumps(envelope,ensure_ascii=False).encode())>65536:raise ValueError("Manifest envelope too large")
    manifest=envelope["manifest"]
    if manifest["schema"]!="gaussiansplat.manifest.v1":raise ValueError("Unsupported manifest")
    for kind,info in asset_specs(manifest).items():
        p=root/info['filename']
        if p.is_symlink() or p.stat().st_size!=info['bytes']:raise ValueError('Asset length mismatch or symlink')
        with p.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
        if digest!=info['sha256']:raise ValueError('Asset hash mismatch')
    return manifest

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('envelope',type=Path);p.add_argument('directory',type=Path);a=p.parse_args()
    try:
        if a.envelope.stat().st_size>65536:raise ValueError('Manifest too large')
        m=verify(json.loads(a.envelope.read_bytes()),a.directory);print('PASS:',m['id'],m['name'])
    except Exception as e:raise SystemExit('Verification failed: '+(str(e) or type(e).__name__))
