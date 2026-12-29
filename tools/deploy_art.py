"""Independent GaussianArt installation and LLM configuration transactions."""
from pathlib import Path
import getpass
import json
import re
import secrets
import sys
import warnings
from urllib.parse import urlsplit


def prepare_art(d, bind, art_root=None):
    d.private_dir(d.STATE/'upstream')
    source=Path(art_root).expanduser().resolve() if art_root else d.STATE/'upstream'/('GaussianArt-'+d.ART_TAG)
    if not source.exists():
        if art_root:
            raise d.DeployError('--art-root must refer to an existing checkout')
        d.run(['git','clone','--depth','1','--branch',d.ART_TAG,'https://github.com/takago/GaussianArt.git',source])
    sha=d.run(['git','-C',source,'rev-parse',d.ART_TAG+'^{commit}'],capture=True).decode().strip()
    if sha!=d.ART_COMMIT:
        raise d.DeployError('Unexpected GaussianArt release tag')
    art_env=d.STATE/'gaussianart-service.env'
    d.private_write(art_env, '\n'.join(['# Independent GaussianArt settings; offline circles by default.',
        'GS_ART_LLM_BASE_URL=','GS_ART_LLM_MODEL=','GS_ART_LLM_API_KEY=','GS_ART_LLM_ALLOW_HTTP=0','GS_ART_LLM_VERIFY_TLS=1',
        'GS_GENERATOR_KEY='+secrets.token_hex(32),'']))
    d.private_write(d.env_path('gaussianart'),d.config_line('GAUSSIANART_IMAGE',d.ART_IMAGE)+d.config_line('GAUSSIANART_SERVICE_ENV',art_env)+d.config_line('GS_ART_BIND',bind)+'GS_ART_PORT=8103\n')
    return source


def managed_art_env(d):
    path = d.STATE/'gaussianart-service.env'
    if path.is_symlink() or not path.is_file() or d.env_path('gaussianart').is_symlink():
        raise d.DeployError('Managed Art settings not found; edit your independent Art deployment instead')
    # Only edit the generated file, not an arbitrary operator-supplied env_file.
    lines = [line for line in d.env_path('gaussianart').read_text().splitlines()
             if re.match(r'^\s*(?:export\s+)?GAUSSIANART_SERVICE_ENV\s*=',line)]
    if lines != [d.config_line('GAUSSIANART_SERVICE_ENV',path).strip()]:
        raise d.DeployError('Custom Art service env; edit it manually and use manage.sh test-llm gaussianart')
    return path


def managed_art_env_available(d):
    try:d.managed_art_env();return True
    except d.DeployError:return False


def art_settings_text(d, old, updates):
    # Only single-line dotenv assignments are edited. Preserve all unrelated lines
    # and refuse ambiguous/multiline syntax instead of rewriting operator secrets.
    result=[]; seen=set()
    for line in old.splitlines(keepends=True):
        raw=line.rstrip('\r\n')
        if not raw.strip() or raw.lstrip().startswith('#'):
            result.append(line);continue
        match=re.fullmatch(r'([A-Za-z_][A-Za-z0-9_]*)=(?:[^\"\'\\]*|\'[^\'\\]*\'|\"[^\"\\]*\")',raw)
        if not match:
            raise d.DeployError('Complex Art dotenv syntax; edit the service env manually')
        key=match[1]
        if key in seen:raise d.DeployError('Duplicate Art dotenv assignment; edit manually')
        seen.add(key)
        if key not in updates:result.append(line)
    text=''.join(result)
    if text and not text.endswith('\n'):text+='\n'
    return text+''.join(d.config_line(k,v) for k,v in updates.items())


def art_prompt(d, current):
    if not sys.stdin.isatty():raise d.DeployError('Interactive Art configuration requires a terminal; edit service env manually')
    e=current.get('environment',{})
    prefix='GS_ART_LLM_'
    def old(k,default=''):return e.get(prefix+k) or default
    def ask(label,k,default=''):
        # Only show non-secret defaults; URL/model may be viewed by the operator.
        value=old(k,default)
        hint='configured; Enter keeps' if k=='BASE_URL' and value else value
        return input(f'{label} [{hint}]: ').strip() or value
    mode=input('GaussianArt mode: 1 LLM, 2 offline circles, 3 keep settings [3]: ').strip() or '3'
    if mode=='3':return None
    if mode=='2':return {prefix+k:'' for k in ('BASE_URL','MODEL','API_KEY')}
    if mode!='1':raise d.DeployError('Invalid Art mode')
    url=ask('LLM Base URL (including /v1)','BASE_URL')
    model=ask('LLM model ID','MODEL')
    try:
        u=urlsplit(url);_=u.port
        if u.scheme not in ('http','https') or not u.hostname or u.username is not None or u.password is not None or u.query or u.fragment or any(c.isspace() or ord(c)<32 for c in url) or '\\' in url:raise ValueError
        if not model.strip() or len(model)>256 or any(ord(c)<32 for c in model):raise ValueError
    except ValueError:raise d.DeployError('Invalid LLM URL or model') from None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',getpass.GetPassWarning)
            key=getpass.getpass('LLM API key (blank keeps existing; type CLEAR to remove): ')
    except getpass.GetPassWarning:
        raise d.DeployError('Cannot read API key without echo; use a real terminal') from None
    key='' if key=='CLEAR' else key or old('API_KEY')
    if len(key)>4096 or any(not 33<=ord(c)<=126 for c in key):raise d.DeployError('Invalid LLM API key')
    effort=ask('Reasoning effort (auto/none/low/medium/high)','REASONING_EFFORT','auto')
    response=ask('Response mode (json_object/prompt/json_schema)','RESPONSE_MODE','json_object')
    stream=ask('Streaming (1/0)','STREAM','1')
    if effort not in ('auto','none','low','medium','high') or response not in ('json_object','prompt','json_schema') or stream not in ('0','1'):raise d.DeployError('Invalid LLM option')
    verify=ask('TLS certificate and hostname verification (1/0)','VERIFY_TLS','1')
    if verify not in ('0','1'):raise d.DeployError('Invalid TLS verification option')
    if verify=='0' and u.scheme=='https':
        d.confirm(False,'TLS peer identity will not be verified. Isolated development only. Continue?')
    allow='0'
    if u.scheme=='http':
        d.confirm(False,'HTTP sends credentials without TLS. Use only an isolated trusted network. Continue?')
        allow='1'
    return {prefix+k:v for k,v in zip(d.ART_FIELDS,(url,model,key,effort,response,stream,allow,verify))}


def test_art_llm(d, project, *, running=True):
    code=(d.ROOT/'tools'/'art_llm_probe.py').read_text()
    cmd=('exec','-T','gaussianart') if running else ('run','--rm','--no-deps','-T','--entrypoint','python','gaussianart')
    if running:cmd+=('python',)
    # No credentials in argv; upstream planner reads the container's environment.
    print('Testing configured LLM with one completion request (provider charges may apply)...',flush=True)
    d.compose('gaussianart',project,*cmd,'-c',code,quiet=True)


def configure_art(d, project, *, initial=False, ack=False, overrides=None):
    path=d.managed_art_env()
    current,key=d.config('gaussianart',project)
    updates=d.art_prompt(current) if overrides is None else overrides
    if updates is None:return False
    old=path.read_text();new=d.art_settings_text(old,updates)
    if new==old:
        # Older Art versions can silently ignore an unknown environment key.
        if not initial and updates.get('GS_ART_LLM_VERIFY_TLS')=='0':
            d.test_art_llm(project)
        return False
    if not initial:d.confirm(ack,'Apply Art settings and recreate the container? Finish active jobs first.')
    # Test proposed settings in a disposable container, without publishing ports.
    # Keep the existing service running if the connection test fails.
    d.atomic_art_write(path,new)
    try:
        proposed,new_key=d.config('gaussianart',project)
        if new_key!=key or any(proposed.get('environment',{}).get(k,'')!=v for k,v in updates.items()):
            raise d.DeployError('Effective Art settings differ; refusing to apply')
        if updates.get('GS_ART_LLM_BASE_URL'):
            d.test_art_llm(project,running=False)
    except BaseException:
        d.atomic_art_write(path,old)
        raise
    if not initial:
        try:
            d.compose('gaussianart',project,'up','-d','--force-recreate','--no-build','gaussianart')
            d.ready('gaussianart',project,key)
        except BaseException:
            d.atomic_art_write(path,old)
            try:
                d.compose('gaussianart',project,'up','-d','--force-recreate','--no-build','gaussianart')
                d.ready('gaussianart',project,key)
            except BaseException:
                print('Previous Art settings restored; container recovery needs manual inspection.',file=sys.stderr)
            raise
        print('Art settings applied. Refresh the service in Hub WebUI (Services > Test); local registration can also be refreshed with manage.sh register gaussianart.')
    return True


# The Hub database and private Art env are the only places holding the external
# secret. Docker exec output is captured in memory, never printed or passed in argv.
ART_ASSIGNMENT = """import json, sqlite3
c=sqlite3.connect('file:/data/catalog.sqlite3?mode=ro',uri=True,timeout=5)
c.row_factory=sqlite3.Row
s=c.execute("SELECT s.* FROM ai_services s JOIN ai_roles r ON s.id=r.service_id WHERE r.role='art_llm' AND s.kind='llm'").fetchone()
print(json.dumps(dict(s) if s else None))
"""


def sync_ai(d, project, ack):
    from tools import deploy_update
    if not ack:raise d.DeployError('Finish all jobs and remote cleanup, pause clients, then use --ack-stop')
    # Enforce quiescence; do not apply to remote/unmanaged Art deployments.
    d.managed_art_env()
    server=d.project_for('server')
    cid,_=deploy_update.owned(d,'server',server)
    deploy_update.hub_probe(d)
    try:
        row=json.loads(d.docker('exec',cid,'python','-c',ART_ASSIGNMENT,capture=True,quiet=True))
        if row is None:raise d.DeployError('Assign a Hub AI service to art_llm first; existing Art settings unchanged')
        if row['kind']!='llm':raise ValueError
        verify=row.get('verify_tls',1)
        if type(verify) not in (int,bool) or verify not in (0,1):raise ValueError
        updates={'GS_ART_LLM_BASE_URL':row['base_url'],'GS_ART_LLM_MODEL':row['model'],
                 'GS_ART_LLM_API_KEY':row['api_key'],'GS_ART_LLM_ALLOW_HTTP':str(int(row['allow_http'])),
                 'GS_ART_LLM_TIMEOUT':str(int(row['timeout_seconds'])),
                 'GS_ART_LLM_VERIFY_TLS':str(int(verify))}
        if 'reasoning_effort' in row:
            if row['reasoning_effort'] not in ('auto','none','low','medium','high'):raise ValueError
            updates['GS_ART_LLM_REASONING_EFFORT']=row['reasoning_effort']
    except (ValueError,TypeError,KeyError):raise d.DeployError('Invalid Hub Art LLM assignment') from None
    # Preserve planner-specific response/stream/TLS CA settings. Test the
    # actual pinned Art planner before recreating it; existing transaction restores on failure.
    changed=configure_art(d,project,ack=True,overrides=updates)
    print('Hub Art LLM settings synchronized.' if changed else 'Art LLM settings already match.')
    return changed
