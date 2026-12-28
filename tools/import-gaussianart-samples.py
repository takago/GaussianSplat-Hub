#!/usr/bin/env python3
"""Explicit import of the seven release samples; no automatic downloading.

Default is a local dry-run. --apply uses the normal authenticated Object API.
Only identical existing Object content under the same name is skipped.
"""
import argparse
import getpass
import hashlib
import os
from pathlib import Path
import sys

import httpx

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server.formats import inspect_glb, strict_json
from server.generator_client import validate_origin, validate_key

MANIFEST_SHA256={
    '0.1.3':'1694b13dce59970ed4a5ca85d283f20d16aff8a96a1324170ac9531e62275623',
    '0.1.4':'4091ef168581252d41d7f7070e332952a4daf9dd3e2e1b0ccc019ae228147299',
    '0.1.5':'a8c9bdbf373e4f8470cb3aff410c9549a173ea806a297d0eda40ddb8c4eafedb',
}
SAMPLES=('lotus','summoning','celestial','oriental','cyber','alchemy','lab-logo')


def read_samples(root):
    root=Path(root)
    manifest=root/'manifest.json'
    if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size>64*1024:
        raise ValueError('Missing or invalid GaussianArt release manifest')
    data=manifest.read_bytes()
    version=next((v for v,h in MANIFEST_SHA256.items() if hashlib.sha256(data).hexdigest()==h),None)
    if version is None:raise ValueError('Expected an exact supported GaussianArt release sample manifest')
    items=strict_json(data)['items']
    if tuple(item['id'] for item in items)!=SAMPLES:raise ValueError('Unexpected sample inventory')
    samples=[]
    # Preflight every file before performing any mutation. Fixed names only.
    for item in items:
        name=item['id'];filename=name+'.glb';path=root/filename;desc=item['files'][filename]
        if path.is_symlink() or not path.is_file() or path.stat().st_size!=desc['bytes']:
            raise ValueError(f'{filename}: missing or wrong size')
        body=path.read_bytes()
        if len(body)!=desc['bytes'] or hashlib.sha256(body).hexdigest()!=desc['sha256']:
            raise ValueError(f'{filename}: SHA-256 mismatch')
        meta=inspect_glb(path)
        if not meta['animated'] or meta['gaussian_count']!=item['gaussian_count'] or abs(meta['animation_duration']-item['duration'])>1e-4:
            raise ValueError(f'{filename}: geometry or animation mismatch')
        samples.append((name,body,desc,meta))
    return version,samples


def matching_object(client,name):
    offset=0;matches=[]
    while True:
        response=client.get('/v1/objects',params={'q':name,'limit':100,'offset':offset});response.raise_for_status()
        page=response.json();items=page['items']
        for item in items:
            if item['manifest']['name']==name:matches.append(item['manifest'])
        offset+=len(items)
        if offset>=page['total']:break
        if not items:raise ValueError('Invalid catalogue page')
    if len(matches)>1:raise ValueError('Ambiguous existing sample name')
    return matches[0] if matches else None


def import_samples(client,samples,version):
    for name,body,desc,meta in samples:
        title=f'GaussianArt v{version} / '+name
        existing=matching_object(client,title)
        if existing:
            envelope=client.get('/v1/objects/'+existing['id']);envelope.raise_for_status()
            manifest=envelope.json()['manifest'];content=manifest['files']['content']
            if manifest['format']!='glb' or content['sha256']!=desc['sha256'] or content['bytes']!=desc['bytes']:
                raise ValueError(f'{title}: name conflict; no overwrite performed')
            print(f'SKIP identical: {title}');continue
        response=client.post('/v1/objects',data={'name':title,'description':f'GaussianArt v{version} release sample: '+name,'tags':f'gaussianart,sample,v{version}'},
                             files={'model':(name+'.glb',body,'model/gltf-binary')})
        response.raise_for_status();manifest=response.json()['manifest'];content=manifest['files']['content']
        if manifest['format']!='glb' or content['sha256']!=desc['sha256'] or content['bytes']!=desc['bytes']:
            raise ValueError('Catalogue returned a mismatching content descriptor')
        print(f'IMPORTED: {title} ({manifest["id"]})')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples',required=True,type=Path,help='GaussianArt v0.1.3–v0.1.5 samples directory')
    parser.add_argument('--url',default='http://127.0.0.1:8000')
    parser.add_argument('--apply',action='store_true',help='actually register the verified samples')
    parser.add_argument('--allow-http',action='store_true',help='isolated remote development network only')
    args=parser.parse_args()
    try:
        version,samples=read_samples(args.samples)
        for name,body,desc,meta in samples:print(f'VERIFIED: {name}.glb {meta["gaussian_count"]} Gaussian, {meta["animation_duration"]:.1f}s, {len(body)} bytes')
        if not args.apply:
            print('Dry run: nothing registered. Use --apply to import.');return
        origin=validate_origin(args.url,args.allow_http)
        key=validate_key(os.environ.get('GS_API_KEY') or getpass.getpass('Catalogue API key: '))
        with httpx.Client(base_url=origin,headers={'Authorization':'Bearer '+key},timeout=60,trust_env=False,follow_redirects=False) as client:
            import_samples(client,samples,version)
    except httpx.HTTPStatusError as e:
        # Do not echo remote bodies or secrets; an earlier sample may be committed.
        sys.exit(f'Catalogue HTTP {e.response.status_code}; rerun after resolving the issue (identical samples are skipped).')
    except httpx.HTTPError:
        sys.exit('Catalogue connection failed; check trusted URL and TLS configuration.')
    except (ValueError,OSError,KeyError,TypeError) as e:
        sys.exit(f'Import stopped: {e}')

if __name__=='__main__':main()
