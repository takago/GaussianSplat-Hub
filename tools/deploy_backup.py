"""Consistent, private archive verification. Never restores into a live volume."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import sqlite3
import tarfile
import tempfile
from datetime import datetime, timezone
from contextlib import closing
from . import deploy_state as state, deploy_release as release


def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def config_files(d):
    paths=[d.env_path(n) for n in d.NAMES]+[d.STATE/'server-project',d.STATE/'gaussianart-service.env',d.STATE/'mcp-server.json',d.STATE/'ca-server.yaml']
    for n in d.NAMES:
        paths.extend([d.port_path(n),d.bind_path(n),d.local_path(n),d.private_path(n),state.pin_path(d,n)])
    return paths


def archive_config(d,path):
    with tarfile.open(path,'x:gz') as t:
        for p in config_files(d):
            if p.is_symlink():raise d.DeployError('Refusing symlink configuration file')
            if p.exists():
                if not p.is_file():raise d.DeployError('Invalid configuration file')
                t.add(p,arcname=p.relative_to(d.ROOT).as_posix(),recursive=False)
    path.chmod(0o600)


def files(path,db_dir=None):
    """Validate member paths/types and return file content fingerprints (no extraction of assets)."""
    result={};seen=set()
    with tarfile.open(path,'r:gz') as t:
        for m in t:
            p=PurePosixPath(m.name)
            if p.is_absolute() or '..' in p.parts or str(p) in seen or not (m.isfile() or m.isdir()):
                raise ValueError('Unsafe or duplicate archive member')
            seen.add(str(p))
            if m.isdir():continue
            with t.extractfile(m) as f:
                h=hashlib.sha256();n=0
                out=(db_dir/str(p)).open('xb') if db_dir is not None and str(p) in ('catalog.sqlite3','catalog.sqlite3-wal','catalog.sqlite3-shm') else None
                try:
                    while chunk:=f.read(1024*1024):
                        n+=len(chunk);h.update(chunk)
                        if out:out.write(chunk)
                finally:
                    if out:out.close()
                if n!=m.size:raise ValueError('Truncated archive member')
                result[str(p)]=(n,h.hexdigest())
    return result


def verify_data(path):
    with tempfile.TemporaryDirectory(prefix='hub-db-verify-') as tmp:
        root=Path(tmp);entries=files(path,root)
        if 'catalog.sqlite3' not in entries:raise ValueError('Catalogue database missing')
        with closing(sqlite3.connect(root/'catalog.sqlite3')) as c:
            if c.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:raise ValueError('SQLite integrity check failed')
            count=0
            for id,raw,jws in c.execute('SELECT id,manifest,jws FROM contents'):
                m=json.loads(raw);count+=1
                if m['id']!=id:raise ValueError('Manifest identity mismatch')
                if jws is not None and 'signing-key.pem' not in entries:raise ValueError('Signing key missing')
                for role,desc in m['files'].items():
                    base='contents/'+id+'/'
                    candidates=[base+desc['filename']]
                    if role=='thumbnail':candidates.insert(0,base+'thumbnail-'+desc['sha256']+'.png')
                    # If versioned thumbnail exists it is the authoritative file.
                    actual=next((entries[x] for x in candidates if x in entries),None)
                    if actual!=(desc['bytes'],desc['sha256']):raise ValueError('Catalogue asset hash/length mismatch')
    return entries,count


def same_catalogue(first,second):
    """Exact assets/config data; allow only logically identical DB after known additive migration."""
    from server.ai_schema import normalized_db_hash
    a,_=verify_data(first);b,_=verify_data(second)
    if a==b:return True
    names=('catalog.sqlite3','catalog.sqlite3-wal','catalog.sqlite3-shm')
    if {k:v for k,v in a.items() if k not in names}!={k:v for k,v in b.items() if k not in names}:return False
    with tempfile.TemporaryDirectory(prefix='hub-db-compare-') as tmp:
        root=Path(tmp);x=root/'a';y=root/'b';x.mkdir();y.mkdir()
        files(first,x);files(second,y)
        with closing(sqlite3.connect(x/'catalog.sqlite3')) as ca, closing(sqlite3.connect(y/'catalog.sqlite3')) as cb:
            return normalized_db_hash(ca)==normalized_db_hash(cb)


def inspect_volume(d,project,cid):
    obj=json.loads(d.docker('container','inspect','--format','{{json .}}',cid,capture=True,quiet=True))
    mounts=[m for m in obj['Mounts'] if m.get('Destination')=='/data']
    volume=project+'_gs_data'
    if len(mounts)!=1 or mounts[0].get('Type')!='volume' or mounts[0].get('Name')!=volume:
        raise d.DeployError('Unexpected catalogue data mount; refusing backup/update')
    labels=json.loads(d.docker('volume','inspect','--format','{{json .Labels}}',volume,capture=True,quiet=True)) or {}
    if labels.get('com.docker.compose.project')!=project or labels.get('com.docker.compose.volume')!='gs_data':
        raise d.DeployError('Catalogue volume ownership mismatch')
    image=obj['Image']
    if not state.IMAGE.fullmatch(image):raise d.DeployError('Invalid running image ID')
    return volume,image


def capture_data(d,volume,image,path):
    # Never use a mutable Compose tag or attach another service/network.
    if d.docker('ps','-q','--filter','volume='+volume,capture=True,quiet=True).strip():
        raise d.DeployError('Catalogue volume still has running container(s)')
    d.docker('volume','inspect',volume,capture=True,quiet=True)
    with path.open('xb') as f:
        d.docker('run','--rm','--pull','never','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user','10001:10001','--mount',f'type=volume,src={volume},dst=/data,readonly','--entrypoint','tar',image,'-C','/data','-czf','-','.',output=f,quiet=True)
        f.flush();os.fsync(f.fileno())
    path.chmod(0o600)


def create(d,project,cid,*,with_data=True,service="server",old_image=None):
    """Caller must stop Hub before with_data; no restart or mutation here."""
    d.private_dir(d.STATE/'backups')
    dest=Path(tempfile.mkdtemp(prefix=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-'),dir=d.STATE/'backups'))
    archive_config(d,dest/'config.tar.gz')
    if with_data:
        volume,image=inspect_volume(d,project,cid)
        capture_data(d,volume,image,dest/'data.tar.gz')
        _,count=verify_data(dest/'data.tar.gz')
    else:volume=None;image=old_image;count=None
    try:source_commit=release.git(d,'rev-parse','HEAD')
    except d.DeployError:source_commit=None
    if not source_commit or not release.SHA.fullmatch(source_commit):source_commit=None
    meta={'format':1,'project':project,'volume':volume,'image':image,'service':service,'source_version':release.source_version(d.ROOT),'source_commit':source_commit,'contents':count,'created':datetime.now(timezone.utc).isoformat()}
    state.write_json(dest/'metadata.json',meta)
    names=['config.tar.gz','metadata.json']+(['data.tar.gz'] if with_data else [])
    state.atomic(dest/'SHA256SUMS',''.join(digest(dest/n)+'  '+n+'\n' for n in names).encode())
    files(dest/'config.tar.gz')
    state.atomic(dest/'COMPLETE',b'format=1\n')
    print(f'Backup verified: {dest} (private; copy securely off-host)')
    return dest


def verify(path):
    path=Path(path)
    if path.is_symlink() or not path.is_dir() or (path/'COMPLETE').is_symlink() or (path/'COMPLETE').read_bytes()!=b'format=1\n':raise ValueError('Incomplete/unsupported backup')
    for n in ('SHA256SUMS','metadata.json','config.tar.gz','data.tar.gz'):
        if (path/n).is_symlink():raise ValueError('Refusing symlink backup file')
    meta=json.loads((path/'metadata.json').read_text())
    names={'config.tar.gz','metadata.json'}|({'data.tar.gz'} if meta.get('volume') else set())
    lines=(path/'SHA256SUMS').read_text().splitlines();found=set()
    for line in lines:
        h,n=line.split('  ',1)
        if n not in names or n in found or digest(path/n)!=h:raise ValueError('Backup checksum mismatch')
        found.add(n)
    if found!=names or meta.get('format')!=1:raise ValueError('Incomplete backup checksums')
    files(path/'config.tar.gz')
    if 'data.tar.gz' in names:
        _,count=verify_data(path/'data.tar.gz')
        if meta.get('contents')!=count:raise ValueError('Backup catalogue count mismatch')
    return meta
