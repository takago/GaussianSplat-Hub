"""Configuration transaction and sanitized probe tests (no Docker daemon)."""
import io
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import pytest
from tools import deploy as d, art_llm_probe as probe


@pytest.fixture
def managed(tmp_path,monkeypatch):
    monkeypatch.setattr(d,'ROOT',tmp_path);monkeypatch.setattr(d,'STATE',tmp_path/'.hub')
    d.private_dir(d.STATE)
    path=d.STATE/'gaussianart-service.env'
    path.write_text('GS_GENERATOR_KEY='+'a'*64+'\nGS_ART_LLM_BASE_URL=\nGS_ART_LLM_MODEL=\nGS_ART_LLM_CA_FILE=/custom/ca.pem\n')
    d.env_path('gaussianart').write_text(d.config_line('GAUSSIANART_SERVICE_ENV',path))
    updates={'GS_ART_LLM_BASE_URL':'https://gateway.example/v1','GS_ART_LLM_MODEL':'test','GS_ART_LLM_API_KEY':'private-key'}
    monkeypatch.setattr(d,'art_prompt',lambda _:updates)
    def config(*_):
        env={k:v.strip("'") for k,v in (line.split('=',1) for line in path.read_text().splitlines() if line)}
        return {'environment':env},env['GS_GENERATOR_KEY']
    monkeypatch.setattr(d,'config',config)
    return path,updates


def test_config_tests_before_recreation_and_preserves_key(managed,monkeypatch):
    path,updates=managed;calls=[]
    def test(project,*,running):
        assert not running and updates['GS_ART_LLM_API_KEY'] in path.read_text();calls.append('test')
    monkeypatch.setattr(d,'test_art_llm',test)
    monkeypatch.setattr(d,'compose',lambda *a,**kw:calls.append('recreate'))
    monkeypatch.setattr(d,'ready',lambda *a:calls.append('ready'))
    assert d.configure_art('p',ack=True)
    assert calls==['test','recreate','ready']
    assert 'GS_GENERATOR_KEY='+'a'*64 in path.read_text() and 'GS_ART_LLM_CA_FILE=/custom/ca.pem' in path.read_text()
    assert path.stat().st_mode&0o777==0o600


@pytest.mark.parametrize('error',[d.DeployError('test failed'),KeyboardInterrupt()])
def test_failed_probe_restores_original_no_recreate(managed,monkeypatch,error):
    path,_=managed;before=path.read_bytes()
    def fail(*a,**kw):raise error
    monkeypatch.setattr(d,'test_art_llm',fail)
    monkeypatch.setattr(d,'compose',lambda *a,**kw:pytest.fail('recreated failed configuration'))
    with pytest.raises(type(error)):d.configure_art('p',ack=True)
    assert path.read_bytes()==before


def test_custom_env_never_edited(managed,monkeypatch,tmp_path):
    path,_=managed;other=tmp_path/'custom';other.write_text('key=original')
    d.env_path('gaussianart').write_text(d.config_line('GAUSSIANART_SERVICE_ENV',other))
    with pytest.raises(d.DeployError,match='Custom'):d.configure_art('p',ack=True)
    assert other.read_text()=='key=original'


@pytest.mark.parametrize('text',["X='multi\nline'\n",'X=1\nX=2\n','export X=3\n'])
def test_refuse_ambiguous_dotenv(text):
    with pytest.raises(d.DeployError):d.art_settings_text(text,{'X':'new'})


def test_offline_mode_clears_llm_key_not_generator(managed,monkeypatch):
    path,_=managed
    monkeypatch.setattr(d,'art_prompt',lambda _:{'GS_ART_LLM_BASE_URL':'','GS_ART_LLM_MODEL':'','GS_ART_LLM_API_KEY':''})
    monkeypatch.setattr(d,'test_art_llm',lambda *a,**kw:pytest.fail('offline request'))
    assert d.configure_art('p',initial=True)
    assert 'GS_GENERATOR_KEY='+'a'*64 in path.read_text()


def test_running_and_candidate_probe_commands(monkeypatch):
    calls=[];monkeypatch.setattr(d,'compose',lambda *a,**kw:calls.append((a,kw)))
    d.test_art_llm('p');d.test_art_llm('p',running=False)
    assert calls[0][0][:6]==('gaussianart','p','exec','-T','gaussianart','python')
    assert calls[1][0][2:9]==('run','--rm','--no-deps','-T','--entrypoint','python','gaussianart')
    for a,kw in calls:assert kw['quiet'] and 'GS_ART_LLM_API_KEY=' not in str(a)


def test_prompt_hidden_key_and_http_explicit(monkeypatch,capsys):
    monkeypatch.setattr(d.sys,'stdin',SimpleNamespace(isatty=lambda:True))
    responses=iter(['1','http://gateway:8000/v1','model','auto','json_object','1','1','y'])
    monkeypatch.setattr('builtins.input',lambda _:next(responses))
    monkeypatch.setattr(d.getpass,'getpass',lambda _:'private-key')
    out=d.art_prompt({'environment':{}})
    assert out['GS_ART_LLM_API_KEY']=='private-key' and out['GS_ART_LLM_ALLOW_HTTP']=='1'
    assert out['GS_ART_LLM_VERIFY_TLS']=='1'
    assert 'private-key' not in capsys.readouterr().out


@pytest.mark.parametrize('response,expected',[("{\"ok\":true}",0),("{\"ok\":1}",1),("raw PRIVATE RESPONSE",1)])
def test_probe_checks_json_and_never_prints_response(monkeypatch,capsys,response,expected):
    install_fake_art(monkeypatch,response=response)
    assert probe.main()==expected
    assert 'PRIVATE RESPONSE' not in capsys.readouterr().out


def test_probe_offline_no_request(monkeypatch,capsys):
    install_fake_art(monkeypatch,offline=True)
    assert probe.main()==2
    assert 'offline mode' in capsys.readouterr().out


def test_probe_http_status_redacted(monkeypatch,capsys):
    install_fake_art(monkeypatch,error='LLM HTTP 401; PRIVATE RESPONSE')
    assert probe.main()==1
    out=capsys.readouterr().out
    assert 'HTTP 401' in out and 'PRIVATE RESPONSE' not in out


def install_fake_art(monkeypatch,*,response=None,error=None,offline=False):
    package=ModuleType('gaussianart');package.__path__=[]
    settings=ModuleType('gaussianart.settings');planner=ModuleType('gaussianart.planner')
    settings.read_settings=lambda **kw:{} if offline else {'GS_ART_LLM_BASE_URL':'https://gateway.example/v1','GS_ART_LLM_MODEL':'model'}
    class PlannerError(RuntimeError):pass
    class Config:
        @classmethod
        def from_env(cls,env):return SimpleNamespace(timeout=1,stream=True,response_mode='json_object')
    class Planner:
        def __init__(self,cfg):assert not offline
        def complete(self,messages,*,schema):
            assert schema['properties']['ok']['type']=='boolean'
            if error:raise PlannerError(error)
            return response
    planner.LLMConfig=Config;planner.OpenAIPlanner=Planner;planner.PlannerError=PlannerError
    for name,module in [('gaussianart',package),('gaussianart.settings',settings),('gaussianart.planner',planner)]:monkeypatch.setitem(sys.modules,name,module)


@pytest.mark.parametrize('verify', [None, 0, 1])
def test_sync_hub_ai_assignment(managed,monkeypatch,capsys,verify):
    from tools import deploy_art, deploy_update
    import json
    path,_=managed;calls=[]
    monkeypatch.setattr(d,'project_for',lambda n:n)
    monkeypatch.setattr(deploy_update,'owned',lambda *a:('hub-cid',{}))
    monkeypatch.setattr(deploy_update,'hub_probe',lambda *a:calls.append('idle'))
    record={'kind':'llm','base_url':'https://llm.example/v1','model':'model','api_key':'private-llm-key','allow_http':0,'timeout_seconds':90,'reasoning_effort':'medium'}
    if verify is not None:record['verify_tls']=verify
    monkeypatch.setattr(d,'docker',lambda *a,**kw:json.dumps(record).encode())
    monkeypatch.setattr(d,'test_art_llm',lambda *a,**kw:calls.append('test'))
    monkeypatch.setattr(d,'compose',lambda *a,**kw:calls.append('recreate'))
    monkeypatch.setattr(d,'ready',lambda *a:calls.append('ready'))
    with pytest.raises(d.DeployError,match='ack-stop'):deploy_art.sync_ai(d,'art',False)
    assert deploy_art.sync_ai(d,'art',True)
    assert calls==['idle','test','recreate','ready'];assert 'GS_ART_LLM_TIMEOUT=\'90\'' in path.read_text()
    assert 'private-llm-key' not in capsys.readouterr().out
    assert 'GS_ART_LLM_CA_FILE=/custom/ca.pem' in path.read_text()
    assert "GS_ART_LLM_REASONING_EFFORT='medium'" in path.read_text()
    assert f"GS_ART_LLM_VERIFY_TLS='{1 if verify is None else verify}'" in path.read_text()


def test_sync_invalid_tls_rejected(managed,monkeypatch):
    from tools import deploy_art, deploy_update
    import json
    path,_=managed;old=path.read_text()
    monkeypatch.setattr(d,'project_for',lambda n:n)
    monkeypatch.setattr(deploy_update,'owned',lambda *a:('hub-cid',{}))
    monkeypatch.setattr(deploy_update,'hub_probe',lambda *a:None)
    monkeypatch.setattr(d,'docker',lambda *a,**kw:json.dumps({'kind':'llm','base_url':'https://llm.example/v1','verify_tls':'false'}).encode())
    with pytest.raises(d.DeployError,match='Invalid Hub Art LLM assignment'):deploy_art.sync_ai(d,'art',True)
    assert path.read_text()==old


def test_probe_rejects_ignored_opt_out(monkeypatch,capsys):
    install_fake_art(monkeypatch,response='{"ok":true}')
    monkeypatch.setenv('GS_ART_LLM_VERIFY_TLS','0')
    assert probe.main()==1
    assert 'update GaussianArt to v0.1.6+' in capsys.readouterr().out


def test_probe_accepts_supported_opt_out(monkeypatch,capsys):
    install_fake_art(monkeypatch,response='{"ok":true}')
    monkeypatch.setenv('GS_ART_LLM_VERIFY_TLS','0')
    config=sys.modules['gaussianart.planner'].LLMConfig
    monkeypatch.setattr(config,'from_env',lambda env:SimpleNamespace(timeout=1,stream=True,response_mode='json_object',verify_tls=False))
    assert probe.main()==0
    assert 'TLS verification=0' in capsys.readouterr().out


def test_opt_out_failed_probe_restores_config(managed,monkeypatch):
    from tools import deploy_art
    path,updates=managed;old=path.read_bytes()
    monkeypatch.setattr(d,'test_art_llm',lambda *a,**kw: (_ for _ in ()).throw(d.DeployError('unsupported TLS setting')))
    monkeypatch.setattr(d,'compose',lambda *a,**kw:pytest.fail('unexpected recreation'))
    with pytest.raises(d.DeployError,match='unsupported'):
        deploy_art.configure_art(d,'p',ack=True,overrides={**updates,'GS_ART_LLM_VERIFY_TLS':'0'})
    assert path.read_bytes()==old
