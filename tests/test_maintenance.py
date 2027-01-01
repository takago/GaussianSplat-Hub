"""Host-side maintenance tests: no Docker daemon, network or real catalogue."""
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tarfile
from types import SimpleNamespace
import pytest
from tools import deploy as d
from tools import deploy_backup as b, deploy_release as r, deploy_state as s, deploy_update as u

OLD='sha256:'+'a'*64
NEW='sha256:'+'b'*64
SHA='c'*40

@pytest.fixture(autouse=True)
def isolated(tmp_path,monkeypatch):
    monkeypatch.setattr(d,'ROOT',tmp_path)
    monkeypatch.setattr(d,'STATE',tmp_path/'.hub')
    d.private_dir(d.STATE)
    (tmp_path/'server').mkdir();(tmp_path/'server/__init__.py').write_text('__version__="0.5.1-dev1"\n')
    monkeypatch.setattr(Path,'home',classmethod(lambda cls:tmp_path/'home'))


def test_version_order():
    assert sorted(['v0.5.1','v0.5.1-rc1','v0.5.1-preview10','v0.5.1-preview2','v0.5.1-dev1','v0.4.9'],key=r.order)==['v0.4.9','v0.5.1-dev1','v0.5.1-preview2','v0.5.1-preview10','v0.5.1-rc1','v0.5.1']
    for value in ['main','v1.2.3;rm','v01.2.3','v1.2.3-preview0']:
        with pytest.raises(ValueError):r.order(value)
    assert r.source_version(d.ROOT)=='v0.5.1-dev1'


def test_release_filter(monkeypatch):
    rows=[dict(tag_name=tag,draft=draft,prerelease=pre) for tag,draft,pre in [('v0.5.1-preview2',False,True),('v0.5.1-preview10',False,True),('v0.5.1',True,False),('v0.4.0',False,False),('v0.6.0-dev1',False,True),('bad',False,False)]]
    class Response(io.BytesIO):
        def geturl(self):return 'https://api.github.com/repos/takago/GaussianSplat-Hub/releases?per_page=100'
    monkeypatch.setattr(r.urllib.request,'urlopen',lambda *a,**kw:Response(json.dumps(rows).encode()))
    assert r.releases(d)==['v0.4.0']
    assert r.releases(d,True)==['v0.5.1-preview10','v0.5.1-preview2','v0.4.0']


def test_readonly_plan_no_docker_or_writes(monkeypatch,capsys):
    monkeypatch.setattr(d,'docker',lambda *a,**kw:pytest.fail('Docker invoked'))
    monkeypatch.setattr(r,'releases',lambda *a:['v0.5.1-preview1'])
    d.main(['manage','check-update','--include-preview']);d.main(['manage','update','idol','--target','v0.5.1-preview1'])
    assert not list(d.STATE.iterdir()) and 'v0.5.1-preview1' in capsys.readouterr().out
    with pytest.raises(d.DeployError,match='ack-stop'):d.main(['manage','update','idol','--target','v0.5.1-preview1','--apply'])


def test_lock_nonblocking():
    with s.operation_lock(d):
        with pytest.raises(d.DeployError,match='Another'):
            with s.operation_lock(d):pytest.fail('Lock acquired twice')
    with s.operation_lock(d):pass


def test_pin_scope_and_atomicity(monkeypatch):
    ref='gaussiansplat-hub-local/idol:one';s.pin(d,'idol',ref)
    seen=[];monkeypatch.setattr(d,'docker',lambda *a,**kw:seen.append(a))
    d.compose('idol','p','ps');d.compose('unisharp','q','ps');d.compose('idol','p','build',_ignore_pin=True)
    assert s.pin_path(d,'idol') in seen[0] and all(s.pin_path(d,'idol') not in x for x in seen[1:])
    with pytest.raises(d.DeployError):s.pin(d,'server',ref)
    assert s.pin_path(d,'idol').stat().st_mode&0o777==0o600


def make_catalogue(tmp):
    data=tmp/'data';data.mkdir();(data/'contents/x').mkdir(parents=True)
    asset=b'asset';(data/'contents/x/model.spz').write_bytes(asset)
    desc={'filename':'model.spz','bytes':len(asset),'sha256':hashlib.sha256(asset).hexdigest()}
    with sqlite3.connect(data/'catalog.sqlite3') as c:
        c.execute('CREATE TABLE contents(id,manifest)')
        c.execute('INSERT INTO contents VALUES (?,?)',('x',json.dumps({'id':'x','files':{'content':desc}})))
    return data


def make_tar(path,data):
    with tarfile.open(path,'x:gz') as t:t.add(data,arcname='.')


def test_verified_backup_and_tamper(tmp_path,monkeypatch):
    data=make_catalogue(tmp_path);d.env_path('server').write_text('private key')
    monkeypatch.setattr(b,'inspect_volume',lambda *a:('p_gs_data',OLD))
    monkeypatch.setattr(b,'capture_data',lambda d,v,i,p:make_tar(p,data))
    dest=b.create(d,'p','cid');assert b.verify(dest)['contents']==1
    assert (dest/'COMPLETE').is_file()
    assert 'private key' not in (dest/'metadata.json').read_text()
    assert b.files(dest/'config.tar.gz')['.env'][0]==11
    (dest/'config.tar.gz').write_bytes(b'changed')
    with pytest.raises(ValueError,match='checksum'):b.verify(dest)


def test_corrupt_asset_and_unsafe_tar(tmp_path):
    data=make_catalogue(tmp_path);(data/'contents/x/model.spz').write_bytes(b'wrong')
    path=tmp_path/'data.tar.gz';make_tar(path,data)
    with pytest.raises(ValueError,match='asset hash'):b.verify_data(path)
    path=tmp_path/'bad.tar.gz'
    with tarfile.open(path,'x:gz') as t:
        m=tarfile.TarInfo('../escape');m.size=1;t.addfile(m,io.BytesIO(b'x'))
    with pytest.raises(ValueError,match='Unsafe'):b.files(path)


def test_capture_uses_exact_image_and_readonly_volume(monkeypatch,tmp_path):
    calls=[]
    def docker(*a,**kw):
        calls.append(a)
        if a[0]=='run':kw['output'].write(b'test')
        return b''
    monkeypatch.setattr(d,'docker',docker)
    b.capture_data(d,'p_gs_data',OLD,tmp_path/'data.tar.gz')
    a=calls[-1];assert OLD in a and 'type=volume,src=p_gs_data,dst=/data,readonly' in a and '--network' in a and 'none' in a
    monkeypatch.setattr(d,'docker',lambda *a,**kw:b'other')
    with pytest.raises(d.DeployError,match='running container'):b.capture_data(d,'p_gs_data',OLD,tmp_path/'no.tar.gz')


def test_candidate_recipe_change_refused(tmp_path):
    source=tmp_path/'candidate';source.mkdir();(source/'compose.idol.yaml').write_text('changed')
    d.compose_file('idol').write_text('original')
    with pytest.raises(d.DeployError,match='migration'):u.build(d,'idol','p','v0.5.1-dev1',SHA,source,'image')


def mock_update(monkeypatch,name='idol',fail=False,active=False):
    calls=[];project='p';obj={'Image':OLD,'State':{'Running':True},'Mounts':[],'HostConfig':{},'NetworkSettings':{}}
    monkeypatch.setattr(d,'preflight',lambda:None);monkeypatch.setattr(r,'clean',lambda *a:None);monkeypatch.setattr(r,'fetch_target',lambda *a:SHA)
    monkeypatch.setattr(d,'project_for',lambda *a:project);monkeypatch.setattr(u,'owned',lambda *a,**kw:('cid',obj))
    monkeypatch.setattr(u,'config_matches',lambda *a:None);monkeypatch.setattr(u,'known_version',lambda *a:None);monkeypatch.setattr(d,'config',lambda *a:({},'x'*64))
    def probe(*a):
        if active:raise d.DeployError('active jobs')
        return 'same'
    monkeypatch.setattr(u,'hub_probe',probe)
    monkeypatch.setattr(d,'run',lambda *a,**kw:b'archive');monkeypatch.setattr(u,'safe_archive',lambda *a:None)
    monkeypatch.setattr(u,'build',lambda *a:NEW);monkeypatch.setattr(d,'docker',lambda *a,**kw:calls.append(a))
    monkeypatch.setattr(u,'image_id',lambda d,tag:OLD if 'rollback-' in tag else NEW)
    monkeypatch.setattr(b,'create',lambda *a,**kw:d.STATE/'backups'/'saved');monkeypatch.setattr(b,'inspect_volume',lambda *a:('p_gs_data',OLD))
    monkeypatch.setattr(u,'backup_server',lambda *a:d.STATE/'backups'/'saved')
    def switch(d,n,p,tag,image,key,expected):
        calls.append(('switch',n,image))
        if fail and image==NEW:raise d.DeployError('candidate failed')
    monkeypatch.setattr(u,'switch',switch);monkeypatch.setattr(u,'stop_candidate',lambda d,n,p:calls.append(('stop',n)))
    return calls


def test_update_selected_service_and_retained_image(monkeypatch):
    calls=mock_update(monkeypatch);u.update(d,'idol','v0.5.1-dev1',True,True,True)
    j=u.recover_record(d,'idol');assert j['status']=='committed' and j['old_image']==OLD
    assert ('switch','idol',NEW) in calls and not any('server' in a for a in calls)


def test_generator_failure_rolls_back_only_selected(monkeypatch):
    calls=mock_update(monkeypatch,fail=True)
    with pytest.raises(d.DeployError,match='candidate failed'):u.update(d,'idol','v0.5.1-dev1',True,True,True)
    assert calls[-2:]==[('stop','idol'),('switch','idol',OLD)] and u.recover_record(d,'idol')['status']=='rolled-back'


def test_server_failure_changed_data_never_automatic_restore(monkeypatch):
    calls=mock_update(monkeypatch,name='server',fail=True);monkeypatch.setattr(u,'unchanged_data',lambda *a:False)
    with pytest.raises(d.DeployError,match='candidate failed'):u.update(d,'server','v0.5.1-dev1',True,True,True)
    assert ('switch','server',OLD) not in calls and u.recover_record(d,'server')['status']=='recovery-required'


def test_active_jobs_refuse_before_image_change(monkeypatch):
    calls=mock_update(monkeypatch,active=True)
    with pytest.raises(d.DeployError,match='active jobs'):u.update(d,'idol','v0.5.1-dev1',True,True,True)
    assert not calls and not u.journal_path(d,'idol').exists()


def test_switch_pins_only_target_and_disables_pull(monkeypatch):
    ref='gaussiansplat-hub-local/idol:target';calls=[]
    obj={'Image':NEW,'Mounts':[],'HostConfig':{},'NetworkSettings':{}}
    monkeypatch.setattr(u,'image_id',lambda *a:NEW)
    monkeypatch.setattr(u,'owned',lambda *a,**kw:('new-id',obj))
    monkeypatch.setattr(d,'compose',lambda *a,**kw:calls.append(a))
    monkeypatch.setattr(d,'ready',lambda *a,**kw:calls.append(('ready',a[0])))
    u.switch(d,'idol','p',ref,NEW,'secret',u.topology(obj))
    assert calls==[('idol','p','up','-d','--no-deps','--force-recreate','--no-build','--pull','never','idol'),('ready','idol')]
    assert s.pin_file(d,'idol').is_file() and s.pin_file(d,'server') is None


def test_build_failure_never_stops_or_changes_pin(monkeypatch):
    calls=mock_update(monkeypatch)
    def fail(*a):raise d.DeployError('build failed')
    monkeypatch.setattr(u,'build',fail)
    with pytest.raises(d.DeployError,match='build failed'):u.update(d,'idol','v0.5.1-dev1',True,True,True)
    assert not calls and not u.journal_path(d,'idol').exists() and s.pin_file(d,'idol') is None


def test_compose_drift_refused(monkeypatch):
    monkeypatch.setattr(d,'compose',lambda *a,**kw:b'idol newhash\n')
    with pytest.raises(d.DeployError,match='configuration differs'):
        u.config_matches(d,'idol','p',{'Config':{'Labels':{'com.docker.compose.config-hash':'oldhash'}}})


def test_backup_config_only_and_rollback(monkeypatch):
    d.env_path('idol').write_text('key=private')
    dest=b.create(d,'p','cid',with_data=False,service='idol',old_image=OLD)
    assert b.verify(dest)['image']==OLD
    calls=mock_update(monkeypatch)
    obj={'Image':NEW,'State':{'Running':True},'Mounts':[],'HostConfig':{},'NetworkSettings':{}}
    monkeypatch.setattr(u,'owned',lambda *a,**kw:('cid',obj))
    j={'format':1,'service':'idol','project':'p','status':'committed','old_image':OLD,'new_image':NEW,
       'old_tag':'gaussiansplat-hub-local/idol:rollback-test','new_tag':'gaussiansplat-hub-local/idol:new',
       'backup':dest.name,'topology':json.loads(json.dumps(u.topology(obj)))}
    u.record(d,'idol',j);u.rollback(d,'idol',False,False);assert not calls
    u.rollback(d,'idol',True,True);assert ('switch','idol',OLD) in calls
    assert u.recover_record(d,'idol')['status']=='rolled-back'


def test_art_recreate_failure_restores_old_configuration(monkeypatch):
    p=d.STATE/'gaussianart-service.env';p.write_text('GS_GENERATOR_KEY='+'x'*64+'\nGS_ART_LLM_MODEL=old\n')
    d.env_path('gaussianart').write_text(d.config_line('GAUSSIANART_SERVICE_ENV',p))
    old=p.read_bytes();calls=[]
    def config(*a):return {'environment':{'GS_ART_LLM_MODEL':'new' if b"'new'" in p.read_bytes() else 'old'}},'x'*64
    monkeypatch.setattr(d,'config',config);monkeypatch.setattr(d,'art_prompt',lambda _: {'GS_ART_LLM_MODEL':'new'})
    monkeypatch.setattr(d,'compose',lambda *a,**kw:calls.append(a))
    def ready(*a):
        if len(calls)==1:raise d.DeployError('candidate failed')
    monkeypatch.setattr(d,'ready',ready)
    with pytest.raises(d.DeployError,match='candidate failed'):d.configure_art('p',ack=True)
    assert p.read_bytes()==old and len(calls)==2


def test_candidate_gpu_probe_targets_candidate_only(monkeypatch,tmp_path):
    root=tmp_path/'candidate';root.mkdir();(root/'server').mkdir();(root/'server/__init__.py').write_text('__version__="0.5.1-dev1"\n')
    d.compose_file('idol').write_text('same');(root/'compose.idol.yaml').write_text('same')
    calls=[];monkeypatch.setattr(d,'compose',lambda *a,**kw:calls.append((a,kw)))
    monkeypatch.setattr(u,'image_id',lambda *a:NEW)
    tag='gaussiansplat-hub-local/idol:candidate';assert u.build(d,'idol','p','v0.5.1-dev1',SHA,root,tag)==NEW
    assert calls[0][0]==('idol','p','build','idol')
    assert calls[1][0][:9]==('idol','p','run','--rm','--no-deps','-T','--entrypoint','python','--pull')
    assert all(kw['_ignore_pin'] and kw['_source']==root for _,kw in calls)
    assert json.loads((root/'.candidate-image.json').read_text())['services']['idol']['image']==tag


@pytest.mark.parametrize('actual', [d.ART_COMMIT, 'f'*40])
def test_art_update_builds_exact_upstream_and_probes(monkeypatch,tmp_path,actual):
    root=tmp_path/'candidate';root.mkdir();(root/'server').mkdir();(root/'server/__init__.py').write_text('__version__="0.7.1"\n')
    d.compose_file('gaussianart').write_text('same');(root/'compose.gaussianart.yaml').write_text('same')
    (root/'tools').mkdir();(root/'tools/deploy.py').write_text(f'ART_TAG={d.ART_TAG!r}\nART_COMMIT={d.ART_COMMIT!r}\nART_IMAGE={d.ART_IMAGE!r}\n')
    commands=[];docker=[]
    def run(a,**kw):
        commands.append(a)
        return (actual+'\n').encode() if 'rev-parse' in a else b'tracked archive'
    monkeypatch.setattr(d,'managed_art_env',lambda:None)
    monkeypatch.setattr(d,'run',run)
    monkeypatch.setattr(d,'docker',lambda *a,**kw:docker.append((a,kw)))
    monkeypatch.setattr(u,'image_id',lambda *a:NEW)
    tag='gaussiansplat-hub-local/gaussianart:candidate'
    if actual!=d.ART_COMMIT:
        with pytest.raises(d.DeployError,match='Unexpected GaussianArt'):
            u.build(d,'gaussianart','p','v0.7.1',SHA,root,tag)
        assert not docker
        return
    assert u.build(d,'gaussianart','p','v0.7.1',SHA,root,tag)==NEW
    assert d.ART_TAG in commands[0] and commands[-1][-1]==d.ART_COMMIT
    assert docker[0][0][0]=='build' and docker[0][1]['input']==b'tracked archive'
    assert 'org.opencontainers.image.revision='+d.ART_COMMIT in docker[0][0]
    assert docker[1][0][:8]==('run','--rm','--pull','never','--network','none','--entrypoint','python')
    assert tag in docker[1][0] and 'GS_ART_LLM_VERIFY_TLS' in docker[1][0][-1]


def test_art_update_uses_independent_rollback(monkeypatch):
    calls=mock_update(monkeypatch,name='gaussianart',fail=True)
    with pytest.raises(d.DeployError,match='candidate failed'):
        u.update(d,'gaussianart','v0.7.1',True,True,True)
    assert calls[-2:]==[('stop','gaussianart'),('switch','gaussianart',OLD)]
    assert u.recover_record(d,'gaussianart')['status']=='rolled-back'


@pytest.mark.parametrize('legacy', [True, False])
def test_actual_update_probe(tmp_path, legacy):
    """Execute the same probe source sent to Docker, without Docker."""
    import subprocess
    import sys
    db = tmp_path / 'catalog.sqlite3'
    with sqlite3.connect(db) as c:
        c.execute('CREATE TABLE jobs (id TEXT PRIMARY KEY, status TEXT, cleanup INTEGER)')
        c.execute('CREATE TABLE contents (id TEXT PRIMARY KEY, manifest TEXT NOT NULL' + (', jws TEXT' if legacy else '') + ')')
        c.execute("INSERT INTO contents (id,manifest) VALUES ('x','{}')")
        c.execute("INSERT INTO jobs VALUES ('job','queued',0)")
    probe = u.DB_PROBE.replace('file:/data/catalog.sqlite3?mode=ro', db.as_uri()+'?mode=ro')
    assert probe != u.DB_PROBE
    def run_probe():
        result = subprocess.run([sys.executable, '-c', probe], check=True, capture_output=True, text=True, timeout=10)
        return json.loads(result.stdout)
    before = run_probe()
    assert before['active'] == 1 and len(before['fingerprint']) == 64
    with sqlite3.connect(db) as c:
        c.execute("UPDATE jobs SET status='succeeded' WHERE id='job'")
    idle = run_probe()
    assert idle['active'] == 0 and idle['fingerprint'] != before['fingerprint']
    if legacy:
        with sqlite3.connect(db) as c:
            c.execute('ALTER TABLE contents DROP COLUMN jws')
        assert run_probe() == idle
    assert run_probe() == idle
