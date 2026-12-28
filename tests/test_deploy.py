"""Local deployment orchestration tests; no Docker daemon, network or model downloads."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import pytest
from tools import deploy as d


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(d,'ROOT',tmp_path)
    monkeypatch.setattr(d,'STATE',tmp_path/'.hub')
    d.private_dir(d.STATE)


def args(**kw):
    return SimpleNamespace(**dict(dict(bind='127.0.0.1',local=False,server_project=None,accept_idol_licenses=True,accept_unisharp_nc=True,checkpoint=None,art_root=None),**kw))


def svc(name, key='x'*64, **kw):
    return dict(dict(environment={'GS_API_KEY' if name=='server' else 'GS_GENERATOR_KEY':key},ports=[dict(target=d.PORTS[name],published=str(d.PORTS[name]),host_ip='127.0.0.1')]),**kw)


def test_private_env_repeated_and_distinct():
    for name in ('server','idol'):
        d.setup_env(name,'127.0.0.1',args())
    a,b=[d.env_path(x).read_text() for x in ('server','idol')]
    assert a.split("'")[1]!=b.split("'")[1]
    d.setup_env('idol','0.0.0.0',args())
    assert d.env_path('idol').read_text()==b
    assert d.env_path('idol').stat().st_mode&0o777==0o600
    assert d.STATE.stat().st_mode&0o777==0o700


def test_private_file_symlink(tmp_path):
    target=tmp_path/'target';target.write_text('keep')
    d.env_path('server').symlink_to(target)
    with pytest.raises(d.DeployError,match='symlink'):d.setup_env('server','127.0.0.1',args())
    assert target.read_text()=='keep'


def test_no_shell_interpretation_and_env_precedence(monkeypatch):
    monkeypatch.setenv('GS_IDOL_KEY','do-not-pass');monkeypatch.setenv('GS_API_KEY','do-not-pass');monkeypatch.setenv('COMPOSE_PROJECT_NAME','wrong');monkeypatch.setenv('ACCEPT_UNISHARP_NC','1');monkeypatch.setenv('DOCKER_HOST','unix:///test')
    def run(cmd,**kw):
        assert not any(k.startswith(('GS_','COMPOSE_','ACCEPT_UNISHARP_')) for k in kw['env'])
        assert kw['env']['DOCKER_HOST']=='unix:///test'
        assert cmd==['docker','test'];assert kw['input']==b'private'
        return SimpleNamespace(stdout=b'ok')
    monkeypatch.setattr(subprocess,'run',run)
    assert d.docker('test',capture=True,input=b'private')==b'ok'


def test_subprocess_failure_does_not_echo_secret(monkeypatch):
    def fail(*a,**kw):raise subprocess.CalledProcessError(1,['secret'],stderr=b'private')
    monkeypatch.setattr(subprocess,'run',fail)
    with pytest.raises(d.DeployError) as e:d.run(['docker','secret'],input=b'private',quiet=True)
    assert 'private' not in str(e.value) and 'secret' not in str(e.value)


def test_config_uses_explicit_project_and_env(monkeypatch):
    seen=[]
    def docker(*cmd,**kw):
        seen.extend(cmd);return json.dumps({'services':{'idol':svc('idol')}}).encode()
    monkeypatch.setattr(d,'docker',docker)
    _,key=d.config('idol','gaussiansplat-idol')
    assert key=='x'*64 and seen[0]=='compose' and 'gaussiansplat-idol' in seen and d.env_path('idol') in seen
    assert '--env-file' in seen and '--project-directory' in seen


@pytest.mark.parametrize('key',['short','x '*30,None,'猫'*32])
def test_config_invalid_key(monkeypatch,key):
    monkeypatch.setattr(d,'compose',lambda *a,**kw:json.dumps({'services':{'server':svc('server',key)}}).encode())
    with pytest.raises(d.DeployError,match='invalid Compose'):d.config('server','p')


def test_native_data_not_migrated(monkeypatch,tmp_path):
    monkeypatch.setattr(d,'docker',lambda *a,**kw:b'')
    (tmp_path/'data').mkdir();(tmp_path/'data'/'catalog.sqlite3').touch()
    with pytest.raises(d.DeployError,match='Native data'):d.project_for('server',setup=True)
    assert not (d.STATE/'server-project').exists()


def test_existing_volume_requires_explicit_project_and_original_env(monkeypatch):
    monkeypatch.setattr(d,'docker',lambda *a,**kw:b'old_gs_data\n')
    with pytest.raises(d.DeployError,match='Existing catalogue volume'):d.project_for('server',setup=True)
    with pytest.raises(d.DeployError,match='original .env'):d.project_for('server','old',setup=True)
    d.env_path('server').write_text('GS_API_KEY='+'x'*64)
    assert d.project_for('server','old',setup=True)=='old'
    assert d.project_for('server')=='old'
    with pytest.raises(d.DeployError,match='Saved server project'):d.project_for('server','other',setup=True)


def test_fresh_project_stable(monkeypatch):
    monkeypatch.setattr(d,'docker',lambda *a,**kw:b'')
    assert d.project_for('server',setup=True)=='gaussiansplat-server'
    assert d.project_for('server')=='gaussiansplat-server'


def test_network_ownership_and_existing_unmanaged(monkeypatch):
    def docker(*a,**kw):
        if a[:2]==('network','ls'):return (d.NETWORK+'\n').encode()
        if a[:2]==('network','inspect'):return b'foreign\n'
        pytest.fail('Should not mutate existing foreign network')
    monkeypatch.setattr(d,'docker',docker)
    with pytest.raises(d.DeployError,match='ownership'):d.local_network('idol','p',[])
    with pytest.raises(d.DeployError,match='unmanaged'):d.local_network('idol','p',['id'])
    assert not d.local_path('idol').exists()


def test_local_overlay(monkeypatch):
    def docker(*a,**kw):
        if a[:2]==('network','ls'):return (d.NETWORK+'\n').encode()
        if a[:2]==('network','inspect'):return b'local\n'
        pytest.fail('Unexpected mutation')
    monkeypatch.setattr(d,'docker',docker)
    d.local_network('idol','p',[]);d.local_network('idol','p',['id'])
    x=json.loads(d.local_path('idol').read_text())
    assert x['services']['idol']['networks']['hub_local']['aliases']==['gs-hub-idol']
    assert x['networks']['hub_local']['external'] is True


def test_checkpoint_pin_and_no_overwrite(tmp_path,monkeypatch):
    import hashlib
    p=tmp_path/'reviewed.pt';p.write_bytes(b'example')
    with pytest.raises(d.DeployError,match='SHA-256 mismatch'):d.checkpoint(p)
    monkeypatch.setattr(d,'CHECKPOINT_SHA',hashlib.sha256(b'example').hexdigest())
    assert d.checkpoint(p)==p
    assert p.read_bytes()==b'example'


def test_checkpoint_download_hash_failure_removes_partial(monkeypatch):
    def run(cmd,**kw):Path(cmd[cmd.index('--output')+1]).write_bytes(b'corrupt')
    monkeypatch.setattr(d,'run',run)
    with pytest.raises(d.DeployError,match='SHA-256 mismatch'):d.checkpoint()
    assert list((d.STATE/'weights').iterdir())==[]


def test_licenses_before_gpu_or_download(monkeypatch):
    monkeypatch.setattr(d.sys,'stdin',io.StringIO())
    monkeypatch.setattr(d,'gpu_preflight',lambda:pytest.fail('GPU check before acceptance'))
    for name in ('idol','unisharp'):
        with pytest.raises(d.DeployError,match='Explicit acceptance'):d.install(name,args(accept_idol_licenses=False,accept_unisharp_nc=False))
        assert not d.env_path(name).exists()


def test_art_pinned_offline_and_private(monkeypatch,tmp_path):
    source=tmp_path/'Art';source.mkdir()
    monkeypatch.setattr(d,'run',lambda *a,**kw:(d.ART_COMMIT+'\n').encode())
    assert d.prepare_art('127.0.0.1',source)==source
    art=d.STATE/'gaussianart-service.env';env=art.read_text()
    assert 'GS_ART_LLM_BASE_URL=\n' in env and 'GS_ART_LLM_MODEL=\n' in env
    assert 'GS_API_KEY' not in env
    d.prepare_art('0.0.0.0',source);assert art.read_text()==env
    monkeypatch.setattr(d,'run',lambda *a,**kw:b'wrong')
    with pytest.raises(d.DeployError,match='Unexpected GaussianArt'):d.prepare_art('127.0.0.1',source)


def test_install_idol_command_order_and_idempotence(monkeypatch):
    calls=[]
    monkeypatch.setattr(d,'gpu_preflight',lambda:calls.append('gpu-preflight'))
    monkeypatch.setattr(d,'docker',lambda *a,**kw:b'')
    monkeypatch.setattr(d,'config',lambda *a:(svc('idol'),'x'*64))
    monkeypatch.setattr(d,'check_port',lambda *a:calls.append('port'))
    monkeypatch.setattr(d,'container_ids',lambda *a,**kw:[])
    monkeypatch.setattr(d,'compose',lambda name,project,*a,**kw:calls.append(a))
    monkeypatch.setattr(d,'ready',lambda *a,**kw:calls.append('ready'))
    d.install('idol',args())
    assert calls[0:3]==['gpu-preflight','port',('build','idol')]
    assert calls[3][:6]==('run','--rm','--no-deps','-T','--entrypoint','python')
    assert calls[4]==('run','--rm','--no-deps','-T','idol','download','--accept-model-licenses')
    assert calls[5:]==[('up','-d','--no-recreate','idol'),'ready']
    calls.clear();monkeypatch.setattr(d,'container_ids',lambda *a,**kw:['existing'])
    before=d.env_path('idol').read_text();d.install('idol',args())
    assert calls==['gpu-preflight',('up','-d','--no-recreate','idol'),'ready']
    assert d.env_path('idol').read_text()==before


def test_failed_gpu_check_never_starts_service(monkeypatch):
    calls=[]
    monkeypatch.setattr(d,'gpu_preflight',lambda:None);monkeypatch.setattr(d,'docker',lambda *a,**kw:b'');monkeypatch.setattr(d,'config',lambda *a:(svc('idol'),'x'*64))
    monkeypatch.setattr(d,'check_port',lambda *a:None);monkeypatch.setattr(d,'container_ids',lambda *a,**kw:[])
    def compose(name,project,*a,**kw):
        calls.append(a)
        if a[0]=='run':raise d.DeployError('no GPU')
    monkeypatch.setattr(d,'compose',compose)
    with pytest.raises(d.DeployError,match='no GPU'):d.install('idol',args())
    assert not any(x[0]=='up' for x in calls)


def test_registration_uses_stdin_not_argv(monkeypatch):
    for n in ('server','gaussianart'):d.local_path(n).write_text('{}')
    monkeypatch.setattr(d,'config',lambda *a:(svc('gaussianart'),'s'*64));monkeypatch.setattr(d,'ready',lambda *a,**kw:None)
    def compose(name,project,*a,**kw):
        assert name=='server' and project=='catalogue' and 's'*64 not in str(a)
        payload=json.loads(kw['input']);assert payload['api_key']=='s'*64
        assert payload['url']=='http://gs-hub-gaussianart:8103' and payload['allow_http'] and not payload['accept_noncommercial']
    monkeypatch.setattr(d,'compose',compose);d.register_local('gaussianart','catalogue')


def test_registration_rejects_unmanaged_network():
    with pytest.raises(d.DeployError,match='Both services'):d.register_local('idol','p')


def test_backup_success_and_failure_restart(monkeypatch):
    d.env_path('server').write_text('GS_API_KEY=secret')
    calls=[];monkeypatch.setattr(d,'container_ids',lambda *a,**kw:['one'])
    def compose(name,project,*a,**kw):
        calls.append(a)
        if a[0]=='run':kw['output'].write(b'archive')
    monkeypatch.setattr(d,'compose',compose);d.backup('p',True)
    dest=next((d.STATE/'backups').iterdir());assert (dest/'COMPLETE').is_file()
    assert (dest/'server.env').read_text()=='GS_API_KEY=secret' and (dest/'data.tar.gz').read_bytes()==b'archive'
    assert calls[-1]==('start','server') and calls[0]==('stop','server')
    def fail(name,project,*a,**kw):
        calls.append(a)
        if a[0]=='run':raise d.DeployError('disk failure')
    monkeypatch.setattr(d,'compose',fail)
    with pytest.raises(d.DeployError,match='disk failure'):d.backup('p',True)
    assert calls[-1]==('start','server')
    assert sum((x/'COMPLETE').exists() for x in (d.STATE/'backups').iterdir())==1


def test_port_conflict():
    import socket
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0));listener.listen()
        port=listener.getsockname()[1]
        with pytest.raises(d.DeployError,match='unavailable'):d.check_port({'ports':[dict(host_ip='127.0.0.1',published=port)]})


def test_missing_generator_env_refuses_existing_container(monkeypatch):
    monkeypatch.setattr(d,'gpu_preflight',lambda:None)
    monkeypatch.setattr(d,'docker',lambda *a,**kw:b'existing\n')
    with pytest.raises(d.DeployError,match='requires original'):
        d.install('idol',args())
    assert not d.env_path('idol').exists()


def test_remote_docker_context_refused(monkeypatch):
    monkeypatch.delenv('DOCKER_HOST',raising=False)
    def docker(*a,**kw):
        if a[:2]==('compose','version'):return None
        if a[:2]==('context','inspect'):return b'ssh://other-host\n'
        pytest.fail('Remote daemon should not be used')
    monkeypatch.setattr(d,'docker',docker)
    with pytest.raises(d.DeployError,match='local Unix-socket'):d.preflight()


def test_port_override_is_private_and_passed_to_compose(monkeypatch):
    d.setup_env('server','127.0.0.1',args());original=d.env_path('server').read_bytes()
    d.set_port('server',8080);d.set_port('server',8081)
    assert d.port_path('server').read_text()=='GS_PORT=8081\n'
    assert d.port_path('server').stat().st_mode&0o777==0o600
    assert d.env_path('server').read_bytes()==original
    seen=[];monkeypatch.setattr(d,'docker',lambda *a,**kw:seen.extend(a))
    d.compose('server','p','ps')
    assert seen.index(d.port_path('server'))>seen.index(d.env_path('server'))


@pytest.mark.parametrize('value',['0','65536','abc','-1'])
def test_invalid_port(value):
    import argparse
    with pytest.raises(argparse.ArgumentTypeError):d.port_number(value)


def test_auto_port_conflict(monkeypatch):
    monkeypatch.setattr(d,'check_port',lambda cfg: (_ for _ in ()).throw(d.DeployError('unavailable')) if int(cfg['ports'][0]['published'])<8002 else None)
    monkeypatch.setattr(d,'config',lambda *a:(svc('server',ports=[dict(target=8000,published=8002,host_ip='127.0.0.1')]),'x'*64))
    result=d.select_port('server','p',svc('server'),True)
    assert result['ports'][0]['published']==8002
    assert d.port_path('server').read_text()=='GS_PORT=8002\n'


def test_noninteractive_conflict_without_optin(monkeypatch):
    monkeypatch.setattr(d.sys,'stdin',io.StringIO())
    monkeypatch.setattr(d,'check_port',lambda cfg: (_ for _ in ()).throw(d.DeployError('unavailable')))
    with pytest.raises(d.DeployError,match='unavailable'):d.select_port('server','p',svc('server'))
    assert not d.port_path('server').exists()


def test_local_private_overlay_and_config_rejects_published_port(monkeypatch):
    d.local_path('idol').write_text('{}');d.hide_ports('idol')
    assert 'ports: !reset []' in d.private_path('idol').read_text()
    monkeypatch.setattr(d,'compose',lambda *a,**kw:json.dumps({'services':{'idol':svc('idol')}}).encode())
    with pytest.raises(d.DeployError,match='invalid Compose'):d.config('idol','p')
    monkeypatch.setattr(d,'compose',lambda *a,**kw:json.dumps({'services':{'idol':svc('idol',ports=[])}}).encode())
    result,_=d.config('idol','p');d.check_port(result)
    with pytest.raises(d.DeployError):d.hide_ports('server')
    with pytest.raises(d.DeployError):d.hide_ports('unisharp')


def test_new_local_install_checks_effective_private_config_before_build(monkeypatch):
    calls=[];monkeypatch.setattr(d,'gpu_preflight',lambda:None)
    monkeypatch.setattr(d,'docker',lambda *a,**kw:b'')
    monkeypatch.setattr(d,'container_ids',lambda *a,**kw:[])
    monkeypatch.setattr(d,'local_network',lambda n,*a:d.local_path(n).write_text('{}'))
    def config(*a):
        assert d.private_path('idol').exists()
        return svc('idol',ports=[]),'x'*64
    monkeypatch.setattr(d,'config',config);monkeypatch.setattr(d,'compose',lambda *a,**kw:calls.append(a));monkeypatch.setattr(d,'ready',lambda *a,**kw:None)
    d.install('idol',args(local=True));assert any('build' in x for x in calls)


def test_existing_local_public_not_silently_hidden(monkeypatch):
    d.env_path('idol').write_text('GS_IDOL_KEY='+'x'*64);d.local_path('idol').write_text('{}')
    monkeypatch.setattr(d,'gpu_preflight',lambda:None);monkeypatch.setattr(d,'local_network',lambda *a:None)
    monkeypatch.setattr(d,'container_ids',lambda *a,**kw:['id']);monkeypatch.setattr(d,'config',lambda *a:(svc('idol'),'x'*64));monkeypatch.setattr(d,'compose',lambda *a,**kw:None);monkeypatch.setattr(d,'ready',lambda *a,**kw:None)
    d.install('idol',args(local=True));assert not d.private_path('idol').exists()
    with pytest.raises(d.DeployError,match='Existing container'):d.install('idol',args(port=8123))
    assert not d.port_path('idol').exists()


def test_manage_port_conflict_preserves_state_and_does_not_recreate(monkeypatch):
    d.env_path('idol').write_text('GS_IDOL_KEY='+'x'*64)
    monkeypatch.setattr(d,'preflight',lambda:None);monkeypatch.setattr(d,'container_ids',lambda *a,**kw:['id']);monkeypatch.setattr(d,'config',lambda *a:(svc('idol'),'x'*64))
    monkeypatch.setattr(d,'check_port',lambda cfg: (_ for _ in ()).throw(d.DeployError('unavailable')))
    monkeypatch.setattr(d,'compose',lambda *a,**kw:pytest.fail('Recreate before port check'))
    with pytest.raises(d.DeployError,match='unavailable'):d.main(['manage','port','idol','--port','8123','--ack-stop'])
    assert not d.port_path('idol').exists()


def test_manage_port_recreates_only_named_service(monkeypatch):
    d.env_path('idol').write_text('GS_IDOL_KEY='+'x'*64)
    monkeypatch.setattr(d,'preflight',lambda:None);monkeypatch.setattr(d,'container_ids',lambda *a,**kw:['id'])
    def config(*a):
        port=8123 if d.port_path('idol').exists() else 8101
        return svc('idol',ports=[dict(target=8101,published=port,host_ip='127.0.0.1')]),'x'*64
    monkeypatch.setattr(d,'config',config);monkeypatch.setattr(d,'check_port',lambda cfg:None);monkeypatch.setattr(d,'ready',lambda *a,**kw:None)
    calls=[];monkeypatch.setattr(d,'compose',lambda *a,**kw:calls.append(a))
    d.main(['manage','port','idol','--port','8123','--ack-stop'])
    assert d.port_path('idol').read_text()=='GS_IDOL_PORT=8123\n'
    assert calls==[('idol','gaussiansplat-idol','up','-d','--force-recreate','--no-build','idol')]


def test_private_running_mapping_verified(monkeypatch):
    d.local_path('idol').write_text('{}');d.hide_ports('idol')
    monkeypatch.setattr(d,'compose',lambda *a,**kw:b'Authenticated API ready')
    monkeypatch.setattr(d,'container_ids',lambda *a,**kw:['id'])
    monkeypatch.setattr(d,'docker',lambda *a,**kw:b'{"8101/tcp":[{"HostPort":"8101"}]}')
    with pytest.raises(d.DeployError,match='still publishes'):d.ready('idol','p','x'*64,attempts=1)
    monkeypatch.setattr(d,'docker',lambda *a,**kw:b'{}')
    d.ready('idol','p','x'*64,attempts=1)


def test_gpu_runtime_name_not_a_gate(monkeypatch,capsys):
    monkeypatch.setattr(d.platform,'machine',lambda:'x86_64')
    seen=[]
    monkeypatch.setattr(d,'run',lambda cmd:seen.append(cmd))
    monkeypatch.setattr(d,'docker',lambda *a,**kw:b'{"runc":{}}')
    d.gpu_preflight()
    assert seen==[['nvidia-smi']]
    assert 'no named nvidia runtime' in capsys.readouterr().err


@pytest.mark.parametrize('name',['idol','unisharp'])
def test_gpu_probe_uses_own_image_no_pull(monkeypatch,name):
    calls=[]
    monkeypatch.setattr(d,'compose',lambda *a,**kw:calls.append(a))
    d.probe_gpu(name,'project')
    assert calls==[(name,'project','run','--rm','--no-deps','-T','--entrypoint','python','--pull','never',name,'-c',d.GPU_CHECK)]
    assert "device='cuda'" in d.GPU_CHECK


def test_gpu_failure_diagnostics_no_system_mutation(monkeypatch,capsys):
    monkeypatch.setattr(d,'compose',lambda *a,**kw: (_ for _ in ()).throw(d.DeployError('no GPU')))
    monkeypatch.setattr(d,'run',lambda *a,**kw:pytest.fail('Do not mutate system'))
    with pytest.raises(d.DeployError,match='no GPU'):d.probe_gpu('idol','p')
    assert 'nvidia-ctk runtime configure' in capsys.readouterr().err


def local_hub_state():
    for name in ('server','idol','gaussianart'):
        d.local_path(name).write_text('{}')
        d.env_path(name).write_text('dummy')
    (d.STATE/'server-project').write_text('catalogue\n')


@pytest.mark.parametrize('name',['idol','gaussianart'])
def test_later_generator_setup_registers_with_running_hub(monkeypatch,name):
    local_hub_state(); calls=[]
    monkeypatch.setattr(d,'preflight',lambda:None)
    monkeypatch.setattr(d,'install',lambda n,a:calls.append(('install',n)))
    monkeypatch.setattr(d,'container_ids',lambda *a,**kw:['id'] if kw.get('running') else [])
    monkeypatch.setattr(d,'config',lambda n,p:(svc(n),'x'*64))
    monkeypatch.setattr(d,'ready',lambda n,p,k:calls.append(('ready',n)))
    monkeypatch.setattr(d,'register_local',lambda n,p:calls.append(('register',n,p)))
    d.main(['setup',name,'--local'])
    assert calls==[('install',name),('ready','server'),('register',name,'catalogue')]


def test_local_generator_without_hub_reports_pending(monkeypatch,capsys):
    d.local_path('idol').write_text('{}')
    monkeypatch.setattr(d,'register_local',lambda *a:pytest.fail('No local hub'))
    d.auto_register('idol')
    assert 'registration pending' in capsys.readouterr().out


def test_stopped_hub_not_started_implicitly(monkeypatch,capsys):
    local_hub_state()
    monkeypatch.setattr(d,'container_ids',lambda *a,**kw:[])
    monkeypatch.setattr(d,'register_local',lambda *a:pytest.fail('Hub stopped'))
    d.auto_register('idol')
    assert 'local Hub is stopped' in capsys.readouterr().out


def test_hub_added_later_registers_running_local_generators(monkeypatch):
    local_hub_state();calls=[]
    monkeypatch.setattr(d,'preflight',lambda:None)
    monkeypatch.setattr(d,'install',lambda n,a:calls.append(('install',n)))
    monkeypatch.setattr(d,'container_ids',lambda n,p,**kw:['id'] if n=='idol' else [])
    monkeypatch.setattr(d,'auto_register',lambda n:calls.append(('register',n)))
    d.main(['setup','server','--local'])
    assert calls==[('install','server'),('register','idol')]


def test_bind_existing_hub_own_port(monkeypatch):
    local_hub_state();original=d.env_path('server').read_bytes();calls=[]
    d.set_port('server',27750)
    monkeypatch.setattr(d,'preflight',lambda:None)
    monkeypatch.setattr(d,'container_ids',lambda *a,**kw:['id'])
    monkeypatch.setattr(d,'docker',lambda *a,**kw:b'{"8000/tcp":[{"HostIp":"127.0.0.1","HostPort":"27750"}]}')
    monkeypatch.setattr(d,'config',lambda n,p:(svc(n,ports=[dict(target=8000,published=27750,host_ip='0.0.0.0' if d.bind_path(n).exists() else '127.0.0.1')]),'x'*64))
    monkeypatch.setattr(d,'check_port',lambda *a:pytest.fail('Do not reject own port'))
    monkeypatch.setattr(d,'ready',lambda *a:None)
    monkeypatch.setattr(d,'compose',lambda *a,**kw:calls.append(a))
    d.main(['manage','bind','server','--bind','0.0.0.0','--ack-stop'])
    assert d.env_path('server').read_bytes()==original
    assert d.port_path('server').read_text()=='GS_PORT=27750\n'
    assert d.bind_path('server').read_text()=='GS_BIND=0.0.0.0\n'
    assert d.bind_path('server').stat().st_mode&0o777==0o600
    assert calls==[('server','catalogue','up','-d','--force-recreate','--no-build','server')]


def test_bind_conflict_other_container_no_change(monkeypatch):
    local_hub_state()
    monkeypatch.setattr(d,'preflight',lambda:None)
    monkeypatch.setattr(d,'container_ids',lambda *a,**kw:[] if kw.get('running') else ['id'])
    monkeypatch.setattr(d,'config',lambda n,p:(svc(n),'x'*64))
    monkeypatch.setattr(d,'check_port',lambda *a: (_ for _ in ()).throw(d.DeployError('unavailable')))
    monkeypatch.setattr(d,'compose',lambda *a,**kw:pytest.fail('Must not recreate'))
    with pytest.raises(d.DeployError,match='unavailable'):d.main(['manage','bind','server','--bind','0.0.0.0','--ack-stop'])
    assert not d.bind_path('server').exists()


def test_bind_override_in_compose(monkeypatch):
    d.set_port('server',27750);d.set_bind('server','0.0.0.0')
    seen=[];monkeypatch.setattr(d,'docker',lambda *a,**kw:seen.extend(a))
    d.compose('server','p','ps')
    assert seen.index(d.bind_path('server'))>seen.index(d.port_path('server'))>seen.index(d.env_path('server'))


def test_bind_private_generator_rejected(monkeypatch):
    d.env_path('idol').write_text('dummy')
    monkeypatch.setattr(d,'preflight',lambda:None)
    monkeypatch.setattr(d,'container_ids',lambda *a,**kw:['id'])
    monkeypatch.setattr(d,'config',lambda n,p:(svc(n,ports=[]),'x'*64))
    with pytest.raises(d.DeployError,match='no host port'):d.main(['manage','bind','idol','--bind','0.0.0.0','--ack-stop'])
    assert not d.bind_path('idol').exists()


class UninstallDocker:
    """Mock Docker inventory, deliberately over-broad list filters to exercise label validation."""
    def __init__(self):
        self.calls=[];self.removed=[];self.busy_images=set();self.busy_networks=set();self.busy_volumes=set()
        self.projects={'server':'gaussiansplat-server','idol':'gaussiansplat-idol','unisharp':'gaussiansplat-unisharp','gaussianart':'gaussiansplat-gaussianart'}
        self.containers={'hub':('gaussiansplat-server','server','sha256:old'), 'art':('gaussiansplat-gaussianart','gaussianart','sha256:art'), 'foreign':('other','idol','sha256:foreign'), 'sameproject':('gaussiansplat-server','other','sha256:foreign')}
        self.rows=[dict(ID=i,Repository=r,Tag=t) for i,r,t in [('sha256:hub','gaussiansplat-server-server','latest'),('sha256:old','<none>','<none>'),('sha256:art',*d.ART_IMAGE.rsplit(':',1)),('sha256:idol','gaussiansplat-idol-idol','latest'),('sha256:stale','<none>','<none>'),('sha256:foreign','<none>','<none>'),('sha256:custom','my-custom-idol','latest')]]
        self.networks={p+'_default':{'com.docker.compose.project':p,'com.docker.compose.network':'default'} for p in self.projects.values()}
        self.networks[d.NETWORK]={'org.gaussiansplat.hub':'local'}
        self.networks['other_default']={'com.docker.compose.project':'other','com.docker.compose.network':'default'}
        self.volumes={self.projects[n]+'_'+k:{'com.docker.compose.project':self.projects[n],'com.docker.compose.volume':k} for n in d.NAMES for k in d.VOLUME_KEYS[n]}
        self.volumes['other_gs_data']={'com.docker.compose.project':'other','com.docker.compose.volume':'gs_data'}
    def __call__(self,*a,**kw):
        self.calls.append(a)
        def out(values):return ('\n'.join(values)+'\n').encode() if values else b''
        def js(v):return json.dumps(v).encode()
        if a[:2]==('ps','-aq'):
            if len(a)>3 and a[-1].startswith('ancestor='):
                return b'foreign\n' if a[-1].split('=',1)[1] in self.busy_images else b''
            if len(a)>3 and a[-1].startswith('volume='):
                return b'foreign\n' if a[-1].split('=',1)[1] in self.busy_volumes else b''
            return out(list(self.containers))
        if a[:2]==('container','inspect'):
            p,s,i=self.containers[a[-1]]
            return js({'com.docker.compose.project':p,'com.docker.compose.service':s}) if 'Labels' in a[-2] else out([i])
        if a[:2]==('image','ls'):
            return out([json.dumps(r) for r in self.rows]) if a[-1]=='{{json .}}' else out(['sha256:stale','sha256:foreign'])
        if a[:2]==('image','inspect'):
            return js({'com.docker.compose.project':'gaussiansplat-idol' if a[-1]=='sha256:stale' else 'other','com.docker.compose.service':'idol'})
        if a[:2]==('network','ls'):return out(list(self.networks))
        if a[:2]==('network','inspect'):
            return js(self.networks[a[-1]]) if 'Labels' in a[-2] else (b'foreign\n' if a[-1] in self.busy_networks else b'\n')
        if a[:2]==('volume','ls'):return out(list(self.volumes))
        if a[:2]==('volume','inspect'):return js(self.volumes[a[-1]])
        if a[0]=='stop':self.removed.append(a);return b''
        if a[0]=='rm':self.removed.append(a);self.containers.pop(a[-1]);return b''
        if a[:2] in (('image','rm'),('network','rm'),('volume','rm')):
            self.removed.append(a)
            if a[0]=='image':self.rows=[r for r in self.rows if a[-1] not in (r['ID'],r['Repository']+':'+r['Tag'])]
            elif a[0]=='network':self.networks.pop(a[-1])
            else:self.volumes.pop(a[-1])
            return b''
        pytest.fail(f'Unexpected Docker operation: {a}')


def test_uninstall_all_preview_no_env_or_mutation(monkeypatch,capsys):
    mock=UninstallDocker();monkeypatch.setattr(d,'docker',mock)
    d.uninstall(d.NAMES,dry_run=True)
    assert not mock.removed
    result=capsys.readouterr().out
    assert 'gaussiansplat-idol-idol:latest' in result and d.NETWORK in result
    assert 'sha256:stale' in result and 'sha256:old' in result
    assert 'sha256:foreign' not in result and 'other_default' not in result and 'my-custom-idol' not in result
    assert 'volumes: (none)' in result
    assert not any(a[0]=='compose' for a in mock.calls)


def test_uninstall_all_preserves_data_and_settings(monkeypatch,tmp_path):
    mock=UninstallDocker();monkeypatch.setattr(d,'docker',mock)
    d.env_path('server').write_text('secret');(d.STATE/'gaussianart-service.env').write_text('another secret')
    d.uninstall(d.NAMES,ack=True)
    assert set(mock.containers)=={'foreign','sameproject'}
    assert ('image','rm','sha256:old') in mock.removed and ('image','rm','gaussiansplat-idol-idol:latest') in mock.removed
    assert ('network','rm',d.NETWORK) in mock.removed
    assert len(mock.volumes)==6 and not any(a[0]=='volume' for a in mock.removed)
    assert d.env_path('server').read_text()=='secret' and (d.STATE/'gaussianart-service.env').read_text()=='another secret'
    assert all('-f' not in a and '-v' not in a for a in mock.removed)


def test_uninstall_idol_failed_setup_only(monkeypatch):
    mock=UninstallDocker();monkeypatch.setattr(d,'docker',mock)
    d.uninstall(['idol'],ack=True)
    assert ('image','rm','gaussiansplat-idol-idol:latest') in mock.removed
    assert ('image','rm','sha256:stale') in mock.removed
    assert not any(a[0] in ('stop','rm') for a in mock.removed)
    assert d.NETWORK in mock.networks and 'gaussiansplat-server_default' in mock.networks
    assert 'gaussiansplat-idol_idol_cache' in mock.volumes


def test_uninstall_purge_only_known_volumes_and_preserves_in_use(monkeypatch):
    mock=UninstallDocker();monkeypatch.setattr(d,'docker',mock)
    mock.busy_volumes.add('gaussiansplat-idol_idol_cache');mock.busy_images.add('sha256:art');mock.busy_networks.add(d.NETWORK)
    d.uninstall(d.NAMES,purge=True,ack=True)
    assert set(mock.volumes)=={'other_gs_data','gaussiansplat-idol_idol_cache'}
    assert d.NETWORK in mock.networks and any(r['ID']=='sha256:art' for r in mock.rows)


def test_uninstall_requires_confirmation(monkeypatch):
    mock=UninstallDocker();monkeypatch.setattr(d,'docker',mock);monkeypatch.setattr(d.sys,'stdin',io.StringIO())
    with pytest.raises(d.DeployError,match='Explicit acceptance'):d.uninstall(d.NAMES,purge=True)
    assert not mock.removed


def test_uninstall_saved_custom_server_project(monkeypatch):
    mock=UninstallDocker();monkeypatch.setattr(d,'docker',mock)
    (d.STATE/'server-project').write_text('my-catalogue\n')
    mock.containers['custom']=('my-catalogue','server','sha256:custom')
    d.uninstall(['server'],ack=True)
    assert 'hub' in mock.containers and 'custom' not in mock.containers
    assert not any(a==('image','rm','my-custom-idol:latest') for a in mock.removed)


def test_uninstall_wrong_network_volume_labels_not_selected(monkeypatch):
    mock=UninstallDocker();monkeypatch.setattr(d,'docker',mock)
    mock.networks[d.NETWORK]={'org.gaussiansplat.hub':'foreign'}
    mock.volumes['gaussiansplat-server_gs_data']={'com.docker.compose.project':'other','com.docker.compose.volume':'gs_data'}
    plan=d.uninstall_plan(d.NAMES,True)
    assert d.NETWORK not in plan['networks'] and 'gaussiansplat-server_gs_data' not in plan['volumes']


def test_uninstall_cli_all_and_flags(monkeypatch):
    calls=[];monkeypatch.setattr(d,'preflight',lambda:None)
    monkeypatch.setattr(d,'uninstall',lambda names,**kw:calls.append((names,kw)))
    d.main(['manage','uninstall','all','--dry-run','--purge-data'])
    assert calls==[(list(d.NAMES),dict(purge=True,dry_run=True,ack=False))]
    with pytest.raises(d.DeployError,match='require uninstall'):d.main(['manage','status','--purge-data'])
    with pytest.raises(d.DeployError,match='Choose'):d.main(['manage','uninstall','all','idol'])
