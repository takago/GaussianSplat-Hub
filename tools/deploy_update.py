"""Single-service, image-only updates with durable recovery records.

The checked-out manager and Compose definitions are never switched by update.
Changes to Compose recipes require a separate operator-reviewed migration.
"""
from __future__ import annotations
import ast
import io
import json
from pathlib import Path
import tarfile
import tempfile
import uuid
from . import deploy_backup as backup, deploy_release as release, deploy_state as state


# No credentials or catalogue contents are printed, even on SQL failure.
DB_PROBE = (Path(__file__).resolve().parents[1]/'server'/'ai_schema.py').read_text()+'''
from pathlib import Path
c=sqlite3.connect('file:/data/catalog.sqlite3?mode=ro',uri=True,timeout=10)
c.execute('PRAGMA query_only=ON')
c.execute('BEGIN')
active=c.execute("SELECT count(*) FROM jobs WHERE status IN ('queued','running') OR cleanup<>0").fetchone()[0]
h=hashlib.sha256(normalized_db_hash(c,ignore_generator_registry=True).encode())
p=Path('/data/signing-key.pem')
if p.is_file():h.update(hashlib.sha256(p.read_bytes()).digest())
print(json.dumps({'active':active,'fingerprint':h.hexdigest()}))
'''


def inspect(d,cid):
    return json.loads(d.docker('container','inspect','--format','{{json .}}',cid,capture=True,quiet=True))


def image_id(d,ref):
    value=d.docker('image','inspect','--format','{{.Id}}',ref,capture=True,quiet=True).decode().strip()
    if not state.IMAGE.fullmatch(value):raise d.DeployError('Invalid image ID')
    return value


def owned(d,name,project,*,running=True):
    ids=d.container_ids(name,project)
    if len(ids)!=1:raise d.DeployError(f'{name}: expected exactly one existing managed container')
    cid=ids[0];obj=inspect(d,cid);labels=obj['Config'].get('Labels') or {}
    if labels.get('com.docker.compose.project')!=project or labels.get('com.docker.compose.service')!=name:
        raise d.DeployError('Container ownership mismatch')
    if running and not obj['State']['Running']:raise d.DeployError(f'{name}: start the managed service before updating')
    if not state.IMAGE.fullmatch(obj['Image']):raise d.DeployError('Invalid running image ID')
    return cid,obj


def topology(obj):
    mounts=sorted(tuple(str(m.get(k,'')) for k in ('Type','Name','Source','Destination','RW')) for m in obj['Mounts'])
    ports=obj['HostConfig'].get('PortBindings') or {}
    networks=sorted((obj['NetworkSettings'].get('Networks') or {}).keys())
    return mounts,ports,networks


def config_matches(d,name,project,obj):
    # Compose's own configuration hash detects desired-vs-running drift.
    out=d.compose(name,project,'config','--hash',name,capture=True,quiet=True).decode().split()
    labels=obj['Config'].get('Labels') or {}
    if len(out)!=2 or out[0]!=name or out[1]!=labels.get('com.docker.compose.config-hash'):
        raise d.DeployError('Running Compose configuration differs from managed settings; reconcile manually before update')


def hub_probe(d):
    project=d.project_for('server')
    cid,_=owned(d,'server',project)
    value=json.loads(d.docker('exec',cid,'python','-c',DB_PROBE,capture=True,quiet=True))
    if type(value.get('active')) is not int or value['active']!=0:
        raise d.DeployError('Hub has active jobs or pending remote cleanup; finish them before maintenance')
    if not isinstance(value.get('fingerprint'),str) or len(value['fingerprint'])!=64:raise d.DeployError('Invalid catalogue fingerprint')
    return value['fingerprint']


def known_version(d,name,cid,obj,labels=None):
    if name=='gaussianart':return None  # independent upstream numbering
    try:
        if labels is None:labels=json.loads(d.docker('image','inspect','--format','{{json .Config.Labels}}',obj['Image'],capture=True,quiet=True)) or {}
        value=labels.get('org.opencontainers.image.version')
        if value is None and obj['State']['Running']:
            value='v'+d.docker('exec',cid,'python','-c','from server import __version__; print(__version__)',capture=True,quiet=True).decode().strip()
        if value is not None:release.order(value);return value
    except (d.DeployError,ValueError,TypeError,AttributeError):pass
    return None


def describe(d,names):
    print('Source:',release.source_version(d.ROOT))
    try:print('Git:',release.git(d,'rev-parse','HEAD'), 'dirty' if release.git(d,'status','--porcelain') else 'clean')
    except d.DeployError:print('Git: unknown (not a checkout)')
    # Source-only archives can still report their version without Docker.
    try:d.preflight()
    except d.DeployError:
        print('Docker unavailable; running versions unknown');return
    for name in names:
        if not d.env_path(name).is_file() or (name=='server' and not (d.STATE/'server-project').is_file()):
            print(name+': not managed');continue
        project=d.project_for(name);ids=d.container_ids(name,project)
        if not ids:print(name+': not installed');continue
        cid,obj=owned(d,name,project,running=False)
        labels=json.loads(d.docker('image','inspect','--format','{{json .Config.Labels}}',obj['Image'],capture=True,quiet=True)) or {}
        version=labels.get('org.opencontainers.image.version') or 'unknown'
        rev=labels.get('org.opencontainers.image.revision') or 'unknown'
        if name!='gaussianart':version=known_version(d,name,cid,obj,labels) or 'unknown'
        elif version=='unknown' and obj['Config'].get('Image')==d.ART_IMAGE:
            version=d.ART_TAG+' (configured upstream tag; not independently verified)'
        print(f'{name}: {version} {rev} {obj["Image"]} {"running" if obj["State"]["Running"] else "stopped"} project={project}')


def check_update(d,include_preview):
    current=release.source_version(d.ROOT);tags=release.releases(d,include_preview)
    newer=[tag for tag in tags if release.order(tag)>release.order(current)]
    print('Manager source:',current)
    print('Latest published release in selected channel:',tags[0] if tags else '(none)')
    print('Newer than manager source:',newer[0] if newer else '(none)')
    print('Compare each running image with manage.sh version; source and runtime may differ.')


def safe_archive(blob,dest):
    seen=set()
    # The manager uses umask 077 to protect credentials. Keep the temporary
    # root private, but normalize tracked source directories (including implicit
    # parents) so Docker COPY does not preserve inaccessible root-only modes.
    def source_directory(relative):
        current=dest
        for part in relative.parts:
            current=current/part
            current.mkdir(exist_ok=True)
            current.chmod(0o755)
    with tarfile.open(fileobj=io.BytesIO(blob),mode='r:') as t:
        for m in t:
            p=Path(m.name)
            if p.is_absolute() or '..' in p.parts or p in seen or not (m.isfile() or m.isdir()):raise ValueError('Unsafe Git archive member')
            seen.add(p);out=dest/p
            if m.isdir():source_directory(p);continue
            source_directory(p.parent)
            with t.extractfile(m) as src,out.open('xb') as dst:
                while chunk:=src.read(1024*1024):dst.write(chunk)
            out.chmod(0o755 if m.mode&0o111 else 0o644)


def art_constants(root):
    parsed=ast.parse((root/'tools/deploy.py').read_text())
    result={}
    for n in parsed.body:
        if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and n.targets[0].id in ('ART_TAG','ART_COMMIT','ART_IMAGE'):
            result[n.targets[0].id]=ast.literal_eval(n.value)
    if set(result)!={'ART_TAG','ART_COMMIT','ART_IMAGE'} or not release.TAG.fullmatch(result['ART_TAG']) or not release.SHA.fullmatch(result['ART_COMMIT']):raise ValueError('Invalid reviewed Art pin')
    return result


def build(d,name,project,target,sha,root,tag):
    # Compare exact recipes; no implicit network/volume/env migration.
    if (root/d.compose_file(name).name).read_bytes()!=d.compose_file(name).read_bytes():
        raise d.DeployError('Target Compose definition changed; explicit migration required')
    if name=='server' and (d.STATE/'mcp-server.json').exists() and not (root/'server/mcp_integration.py').is_file():
        raise d.DeployError('Target does not support embedded MCP; disable it before a reviewed migration')
    if release.source_version(root)!=target:raise d.DeployError('Target source version does not match tag')
    if name=='gaussianart':
        art=art_constants(root)
        # Use the reviewed manager's pin, not arbitrary upstream refs from a
        # target release. Always check the actual candidate, not source version.
        if art!={'ART_TAG':d.ART_TAG,'ART_COMMIT':d.ART_COMMIT,'ART_IMAGE':d.ART_IMAGE}:
            raise d.DeployError('Switch to the reviewed target manager before updating GaussianArt')
        d.managed_art_env()
        with tempfile.TemporaryDirectory(prefix='hub-art-source-') as tmp:
            source=Path(tmp)/'GaussianArt'
            d.run(['git','clone','--depth','1','--branch',art['ART_TAG'],
                   'https://github.com/takago/GaussianArt.git',source])
            actual=d.run(['git','-C',source,'rev-parse','refs/tags/'+art['ART_TAG']+'^{commit}'],capture=True).decode().strip()
            if actual!=art['ART_COMMIT']:
                raise d.DeployError('Unexpected GaussianArt release tag; no build performed')
            archive=d.run(['git','-C',source,'archive','--format=tar',actual],capture=True)
            d.docker('build','--tag',tag,'--label','org.opencontainers.image.version='+art['ART_TAG'],
                     '--label','org.opencontainers.image.revision='+actual,'-',input=archive)
        built=image_id(d,tag)
        # Offline candidate smoke test: correct package and explicit TLS option.
        code=("from gaussianart import __version__, LLMConfig; "
              "assert 'v'+__version__ == "+repr(art['ART_TAG'])+"; "
              "base={'GS_ART_LLM_BASE_URL':'https://localhost/v1','GS_ART_LLM_MODEL':'probe'}; "
              "assert LLMConfig.from_env(base).verify_tls is True; "
              "assert LLMConfig.from_env(dict(base,GS_ART_LLM_VERIFY_TLS='0')).verify_tls is False")
        d.docker('run','--rm','--pull','never','--network','none','--entrypoint','python',tag,'-c',code,quiet=True)
        if image_id(d,tag)!=built:raise d.DeployError('Candidate Art image changed during probe')
        return built
    overlay=root/'.candidate-image.json'
    state.write_json(overlay,{'services':{name:{'image':tag,'build':{'labels':{'org.opencontainers.image.version':target,'org.opencontainers.image.revision':sha}}}}})
    d.compose(name,project,'build',name,_source=root,_overlay=overlay,_ignore_pin=True)
    built=image_id(d,tag)
    if name in ('idol','unisharp'):
        # A small GPU/BF16 probe uses the candidate itself; no pull, ports or dependency startup.
        d.compose(name,project,'run','--rm','--no-deps','-T','--entrypoint','python','--pull','never',name,'-c',d.GPU_CHECK,_source=root,_overlay=overlay,_ignore_pin=True)
        if image_id(d,tag)!=built:raise d.DeployError('Candidate image changed during GPU probe')
    return built


def journal_path(d,name):return d.STATE/f'update-{name}.json'


def record(d,name,data):state.write_json(journal_path(d,name),data)


def recover_record(d,name):
    p=journal_path(d,name)
    if p.is_symlink():raise d.DeployError('Invalid update recovery record')
    if not p.exists():return None
    j=json.loads(p.read_text())
    if (j.get('format')!=1 or j.get('service')!=name or j.get('status') not in ('prepared','switching','committed','recovery-required','rolled-back')
            or not isinstance(j.get('backup'),str) or Path(j['backup']).name!=j['backup'] or j['backup'] in ('.','..','')
            or not isinstance(j.get('project'),str) or not isinstance(j.get('topology'),list)):
        raise d.DeployError('Invalid update recovery record')
    for k in ('old_tag','new_tag'):
        if not state.PIN.fullmatch(j[k]) or not j[k].startswith('gaussiansplat-hub-local/'+name+':'):raise d.DeployError('Invalid recovery image tag')
    for k in ('old_image','new_image'):
        if not state.IMAGE.fullmatch(j[k]):raise d.DeployError('Invalid recovery image ID')
    return j


def switch(d,name,project,tag,image,key,expected):
    if image_id(d,tag)!=image:raise d.DeployError('Retained image reference changed')
    state.pin(d,name,tag)
    d.compose(name,project,'up','-d','--no-deps','--force-recreate','--no-build','--pull','never',name)
    _,obj=owned(d,name,project)
    if obj['Image']!=image or topology(obj)!=expected:
        raise d.DeployError('Recreated container image or resource topology mismatch')
    d.ready(name,project,key)


def stop_candidate(d,name,project):
    # Stop only the selected managed service; do not remove anything.
    d.compose(name,project,'stop',name)


def backup_server(d,project,cid):
    d.compose('server',project,'stop','server')
    try:return backup.create(d,project,cid)
    except BaseException:
        d.compose('server',project,'start','server');raise


def unchanged_data(d,project,j):
    path=d.STATE/'backups'/j['backup']
    meta=backup.verify(path)
    if meta['project']!=project:raise d.DeployError('Backup project mismatch')
    cid,obj=owned(d,'server',project,running=False)
    volume,_=backup.inspect_volume(d,project,cid)
    if meta['volume']!=volume:raise d.DeployError('Backup volume mismatch')
    with tempfile.TemporaryDirectory(prefix='compare-',dir=d.STATE) as tmp:
        p=Path(tmp)/'data.tar.gz';backup.capture_data(d,volume,j['old_image'],p)
        return backup.same_catalogue(p,path/'data.tar.gz')


def update(d,name,target,apply,ack,local):
    if target is not None and not release.TAG.fullmatch(target):raise d.DeployError('Specify an exact version tag')
    if target is None:
        if local or apply:raise d.DeployError('Update apply requires an explicit --target')
        tags=[t for t in release.releases(d,True) if release.order(t)>release.order(release.source_version(d.ROOT))];target=tags[0] if tags else None
    print(f'Update plan: {name} -> {target or "no published release"}; only selected service, existing data/config retained')
    if not apply:
        print('Plan only: target provenance, actual image, jobs and Compose compatibility are verified on apply.');return
    if not ack:raise d.DeployError('Pause all submissions/edits and direct generator clients, finish jobs, then use --ack-stop')
    d.preflight();release.clean(d)
    prior=recover_record(d,name)
    if prior and prior['status'] not in ('committed','rolled-back'):
        raise d.DeployError('Unfinished update record; inspect and recover before retry')
    project=d.project_for(name);cid,obj=owned(d,name,project)
    config_matches(d,name,project,obj);_,key=d.config(name,project)
    # Explicit updates must not silently downgrade a version we can identify.
    running_version=known_version(d,name,cid,obj)
    if running_version is not None and release.order(target)<release.order(running_version):
        raise d.DeployError('Target is older than the running version; use reviewed rollback instead')
    expected=topology(obj);old=obj['Image']
    if name=='server':backup.inspect_volume(d,project,cid)
    before=hub_probe(d)
    sha=release.fetch_target(d,target,local)
    # Build from immutable tracked source, no operational secrets in context.
    nonce=uuid.uuid4().hex[:12];prefix='gaussiansplat-hub-local/'+name+':'
    new_tag=prefix+sha[:12]+'-'+nonce;old_tag=prefix+'rollback-'+nonce
    with tempfile.TemporaryDirectory(prefix='hub-build-') as tmp:
        root=Path(tmp);blob=d.run(['git','-C',d.ROOT,'archive','--format=tar',sha],capture=True,quiet=True)
        safe_archive(blob,root)
        new=build(d,name,project,target,sha,root,new_tag)
    if new is None:return
    # Retain immutable identity before altering a container. No global prune.
    d.docker('image','tag',old,old_tag,quiet=True)
    if image_id(d,old_tag)!=old:raise d.DeployError('Failed to retain previous image')
    current,obj2=owned(d,name,project)
    if current!=cid or obj2['Image']!=old or topology(obj2)!=expected:raise d.DeployError('Container changed during build')
    config_matches(d,name,project,obj2)
    if hub_probe(d)!=before:raise d.DeployError('Catalogue changed during preparation; keep clients quiesced and retry')
    # Preserve config for all selected updates; data archive only for Hub.
    dest=backup_server(d,project,cid) if name=='server' else backup.create(d,project,cid,with_data=False,service=name,old_image=old)
    j={'format':1,'service':name,'project':project,'status':'prepared','target':target,'commit':sha,'old_image':old,'new_image':new,'old_tag':old_tag,'new_tag':new_tag,'backup':dest.name,'topology':json.loads(json.dumps(expected))}
    try:record(d,name,j)
    except BaseException:
        if name=='server':d.compose(name,project,'start',name)
        raise
    attempted=False
    try:
        j['status']='switching';record(d,name,j)
        if name!='server':
            if hub_probe(d)!=before:raise d.DeployError('Catalogue changed during backup; aborting candidate switch')
        attempted=True
        switch(d,name,project,new_tag,new,key,expected)
        if name=='server' and hub_probe(d)!=before:raise d.DeployError('Catalogue changed during candidate startup')
        j['status']='committed';record(d,name,j)
    except BaseException:
        j['status']='recovery-required';record(d,name,j)
        if not attempted:
            if name=='server':d.compose(name,project,'start',name)
            j['status']='rolled-back';record(d,name,j)
            raise
        try:
            stop_candidate(d,name,project)
            if name=='server' and not unchanged_data(d,project,j):
                raise d.DeployError('Catalogue differs from backup; automatic rollback refused; keep Hub stopped')
            switch(d,name,project,old_tag,old,key,expected)
            j['status']='rolled-back';record(d,name,j)
            print('Previous image restored after failure')
        except BaseException:
            print('Automatic rollback incomplete; inspect recovery record and backup; no data overwritten')
        raise
    print(f'{name}: update committed; previous image retained as {old_tag}')


def rollback(d,name,apply,ack):
    j=recover_record(d,name)
    if not j:raise d.DeployError('No recorded update for this service')
    print(f'Rollback plan: {name} {j["status"]} -> {j["old_tag"]}; never overwrite live data')
    if not apply:return
    if not ack:raise d.DeployError('Pause all clients and use --ack-stop')
    if j['status']=='rolled-back':raise d.DeployError('Already rolled back')
    d.preflight();project=d.project_for(name)
    if project!=j['project']:raise d.DeployError('Recovery project mismatch')
    cid,obj=owned(d,name,project,running=False)
    expected=topology(obj)
    if json.loads(json.dumps(expected))!=j['topology'] or obj['Image'] not in (j['old_image'],j['new_image']):raise d.DeployError('Container resources changed since update; manual recovery required')
    # Refuse to recreate against modified operator settings.
    path=d.STATE/'backups'/j['backup'];backup.verify(path)
    with tempfile.TemporaryDirectory(dir=d.STATE) as tmp:
        p=Path(tmp)/'config.tar.gz';backup.archive_config(d,p)
        old=backup.files(path/'config.tar.gz');current=backup.files(p)
        pin=str(state.pin_path(d,name).relative_to(d.ROOT));old.pop(pin,None);current.pop(pin,None)
        if old!=current:raise d.DeployError('Operator settings changed since update; manual recovery required')
    _,key=d.config(name,project)
    if name!='server' or obj['State']['Running']:hub_probe(d)
    if name=='server':
        stop_candidate(d,name,project)
        try:
            if not unchanged_data(d,project,j):
                raise d.DeployError('Catalogue has changed; refusing automatic rollback without data compatibility review')
        except BaseException:
            if obj['State']['Running']:d.compose(name,project,'start',name)
            raise
    j['status']='recovery-required';record(d,name,j)
    switch(d,name,project,j['old_tag'],j['old_image'],key,expected)
    j['status']='rolled-back';record(d,name,j)
    print('Rollback complete; data retained')
