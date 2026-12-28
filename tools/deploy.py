#!/usr/bin/env python3
"""Local operator CLI for independent Compose deployments. No third-party modules."""
from __future__ import annotations
import argparse
import hashlib
import getpass
import warnings
import ipaddress
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / '.hub'
NAMES = ('server', 'idol', 'unisharp', 'gaussianart')
PORTS = dict(zip(NAMES, (8000, 8101, 8102, 8103)))
LABELS = dict(zip(NAMES, ('GaussianSplat-Hub', 'Idol', 'UniSHARP', 'GaussianArt')))
PREFIXES = dict(zip(NAMES, ('GS', 'GS_IDOL', 'GS_UNISHARP', 'GS_ART')))
KEYS = dict(zip(NAMES, ('GS_API_KEY', 'GS_IDOL_KEY', 'GS_UNISHARP_KEY', 'GS_GENERATOR_KEY')))
NETWORK = 'gaussiansplat-hub-local'
ART_TAG = 'v0.1.5'
ART_COMMIT = '47cf4455b21c6e8d6fdb554bd2bfcc08ec1adb56'
ART_IMAGE = 'gaussianart:v0.1.5-47cf4455b21c'
CHECKPOINT_SHA = '1ccc570f51f9025431f4a5d672ab1e6f90a70d4b9383ada1d9a9b7a6755dd4f7'
CHECKPOINT_URL = 'https://huggingface.co/Insta360-Research/Unisharp/resolve/main/pretained_model.pt'

class DeployError(Exception):
    pass


def run(args, *, capture=False, input=None, output=None, quiet=False):
    # Do not let a sourced catalogue .env override an independent generator file.
    env = {k:v for k,v in os.environ.items() if not k.startswith(('GS_', 'GAUSSIANART_', 'COMPOSE_', 'ACCEPT_UNISHARP_'))}
    try:
        return subprocess.run([str(x) for x in args], check=True, env=env, cwd=ROOT,
                              input=input, stdout=subprocess.PIPE if capture else output,
                              stderr=subprocess.PIPE if quiet else None).stdout
    except (OSError, subprocess.CalledProcessError) as e:
        # Never print the command, stdin or captured config, which may contain secrets.
        raise DeployError(f'{args[0]} operation failed ({getattr(e,"returncode",None) or type(e).__name__}); inspect the preceding diagnostics') from None


def docker(*args, **kw):
    return run(['docker', *args], **kw)


def private_dir(path):
    if path.is_symlink():
        raise DeployError(f'Refusing symlink directory: {path}')
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.chmod(0o700)


def private_write(path, text):
    """Create only, never replace operator settings. Return whether created."""
    if path.is_symlink():
        raise DeployError(f'Refusing symlink: {path}')
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if not path.is_file():
            raise DeployError(f'Not a regular file: {path}')
        path.chmod(0o600)
        return False
    with os.fdopen(fd, 'w') as f:
        f.write(text)
    return True


def config_line(key, value):
    # Compose single-quoted literal (no interpolation). Avoid multiline/path injection.
    value = str(value)
    if any(c in value for c in ('\n','\r','\x00',"'",'\\')):
        raise DeployError(f'Unsupported character in {key}; configure manually')
    return f"{key}='{value}'\n"


def confirm(flag, message):
    if flag:
        return
    if not sys.stdin.isatty() or input(message + ' [y/N] ').strip().lower() not in ('y','yes'):
        raise DeployError('Explicit acceptance required; no installation performed for this service')


def preflight():
    docker('compose','version')
    # Host port probes and bind mounts must address the same local Linux daemon.
    endpoint = docker('context','inspect','--format','{{.Endpoints.docker.Host}}',capture=True).decode().strip()
    if not endpoint.startswith('unix://') or (os.environ.get('DOCKER_HOST') and not os.environ['DOCKER_HOST'].startswith('unix://')):
        raise DeployError('Use a local Unix-socket Docker context; remote daemons are not supported')
    docker('info', '--format', '{{.ServerVersion}}')


def gpu_preflight():
    if platform.machine() not in ('x86_64','AMD64'):
        raise DeployError('GPU Docker recipes are x86-64 only; ARM64 requires a separately tested recipe')
    run(['nvidia-smi'])
    # A named runtime is only a hint, not a GPU capability test.
    runtimes = json.loads(docker('info','--format','{{json .Runtimes}}',capture=True))
    if 'nvidia' not in runtimes:
        print('WARNING: Docker has no named nvidia runtime; testing GPU access using the service image after build.', file=sys.stderr)


def project_for(name, requested=None, *, setup=False):
    if name != 'server':
        return 'gaussiansplat-' + name
    path = STATE / 'server-project'
    prior = path.read_text().strip() if path.is_file() and not path.is_symlink() else None
    if path.is_symlink():
        raise DeployError('Invalid server project state')
    if not setup and not prior:
        raise DeployError('Server project not initialized by setup.sh; use existing Compose commands or explicitly adopt with setup.sh')
    if requested and prior and requested != prior:
        raise DeployError('Saved server project differs; do not silently switch catalogue volumes')
    project = requested or prior or 'gaussiansplat-server'
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', project):
        raise DeployError('Invalid Compose project name')
    if setup:
        volumes = docker('volume','ls','--filter','label=com.docker.compose.volume=gs_data','--format','{{.Name}}',capture=True).decode().splitlines()
        expected = project + '_gs_data'
        if volumes and expected not in volumes:
            raise DeployError('Existing catalogue volume(s) detected: ' + ', '.join(volumes) + '. Use --server-project with the existing project name; do not create a fresh catalogue.')
        if len(volumes)>1 and not (requested or prior):
            raise DeployError('Multiple catalogue volumes; explicitly choose --server-project')
        if not volumes and requested and not prior:
            raise DeployError('--server-project is for an existing labelled catalogue volume; omit it for a new install')
        if expected in volumes and not env_path('server').is_file():
            raise DeployError('Existing catalogue volume requires its original .env; restore it before setup')
        if expected in volumes and not (requested or prior):
            raise DeployError('Existing catalogue volume detected; explicitly select --server-project '+project+' and retain its original .env')
        if expected not in volumes and (ROOT/'data').is_dir() and any((ROOT/'data').iterdir()):
            raise DeployError('Native data/ detected; migration is manual. Back up native data and use a separate checkout for a deliberately new catalogue.')
        if not path.exists():
            private_write(path, project+'\n')
    return project


def env_path(name):
    return ROOT / ('.env' if name=='server' else '.env.'+name)


def compose_file(name):
    return ROOT / ('compose.yaml' if name=='server' else f'compose.{name}.yaml')


def local_path(name):
    return STATE / f'local-{name}.json'


def port_path(name):
    return STATE / f'port-{name}.env'


def bind_path(name):
    return STATE / f'bind-{name}.env'


def private_path(name):
    return STATE / f'private-{name}.yaml'


def port_number(value):
    try:
        value=int(value)
        if not 1<=value<=65535:raise ValueError
        return value
    except (ValueError,TypeError):
        raise argparse.ArgumentTypeError('port must be 1..65535') from None


def set_override(path, key, value):
    if path.is_symlink():raise DeployError('Refusing symlink endpoint settings')
    fd,tmp=tempfile.mkstemp(prefix='.endpoint-',dir=STATE)
    try:
        with os.fdopen(fd,'w') as f:f.write(f'{key}={value}\n')
        os.replace(tmp,path)
    finally:Path(tmp).unlink(missing_ok=True)


def set_port(name, port):
    set_override(port_path(name), PREFIXES[name]+'_PORT', port)


def set_bind(name, address):
    set_override(bind_path(name), PREFIXES[name]+'_BIND', address)


def hide_ports(name):
    if name=='server' or not local_path(name).is_file():
        raise DeployError('Only local generators may hide their host ports')
    # Compose reset removes the inherited mapping rather than merging arrays.
    content=f'services:\n  {name}:\n    ports: !reset []\n'
    path=private_path(name)
    if not private_write(path,content) and path.read_text()!=content:
        raise DeployError('Unexpected private-port overlay; review manually')


def compose(name, project, *args, **kw):
    cmd = ['compose','--project-directory',ROOT,'--project-name',project,'--env-file',env_path(name),'-f',compose_file(name)]
    if port_path(name).exists():
        cmd += ['--env-file',port_path(name)]
    if bind_path(name).exists():
        cmd += ['--env-file',bind_path(name)]
    if local_path(name).exists():
        cmd += ['-f',local_path(name)]
    if private_path(name).exists():
        cmd += ['-f',private_path(name)]
    return docker(*cmd,*args,**kw)


def container_ids(name, project, running=False):
    args = ['ps','--all','--quiet'] if not running else ['ps','--status','running','--quiet']
    return compose(name,project,*args,name,capture=True).decode().splitlines()


def local_network(name, project, existing):
    path = local_path(name)
    if existing and not path.exists():
        raise DeployError('Existing unmanaged container: stop/backup and plan network migration manually; not attaching automatically')
    ids = docker('network','ls','--filter',f'name=^{NETWORK}$','--format','{{.Name}}',capture=True).decode().splitlines()
    if NETWORK not in ids:
        docker('network','create','--label','org.gaussiansplat.hub=local',NETWORK)
    label = docker('network','inspect','--format','{{index .Labels "org.gaussiansplat.hub"}}',NETWORK,capture=True).decode().strip()
    if label != 'local':
        raise DeployError('Existing network with unexpected ownership label; refusing to adopt it')
    overlay = {'services':{name:{'networks':{'default':{},'hub_local':{'aliases':['gs-hub-'+name]}}}},
               'networks':{'hub_local':{'external':True,'name':NETWORK}}}
    content = json.dumps(overlay, indent=2)+'\n'
    if not private_write(path,content) and path.read_text()!=content:
        raise DeployError('Unexpected local-network overlay; review manually')


def config(name, project):
    # Docker Compose is the parser; do not source dotenv files as shell programs.
    try:
        svc=json.loads(compose(name,project,'config','--format','json',capture=True,quiet=True))['services'][name]
        key=svc['environment'][ 'GS_API_KEY' if name=='server' else 'GS_GENERATOR_KEY']
        if not isinstance(key,str) or not 24<=len(key)<=512 or not key.isascii() or any(not 33<=ord(c)<=126 for c in key):
            raise ValueError
        ports=svc.get('ports',[])
        if private_path(name).exists():
            if name=='server' or not local_path(name).is_file() or ports:raise ValueError
        elif len(ports)!=1 or ports[0]['target']!=PORTS[name] or not 1<=int(ports[0]['published'])<=65535:
            raise ValueError
        return svc,key
    except (KeyError, ValueError, TypeError, DeployError):
        raise DeployError(f'{name}: invalid Compose settings; check private {env_path(name).name}, required variables and Compose v2.24.4+ (private overlay)') from None


def check_port(svc):
    if not svc.get('ports'):return
    port=svc['ports'][0]
    address=port.get('host_ip','0.0.0.0')
    # Catch an existing native service or another deployment before costly build/download.
    try:
        ip=ipaddress.ip_address(address)
        with socket.socket(socket.AF_INET6 if ip.version==6 else socket.AF_INET,socket.SOCK_STREAM) as s:
            s.bind((address,int(port['published'])))
    except (OSError, ValueError, KeyError) as e:
        raise DeployError(f'Host port {address}:{port.get("published")} unavailable; do not overwrite an existing service') from None


def select_port(name, project, svc, automatic=False):
    try:
        check_port(svc)
        return svc
    except DeployError as original:
        if not automatic and not sys.stdin.isatty():raise
        port=svc['ports'][0]
        start=int(port['published'])
        candidates=range(start+1,min(start+101,65536))
        for candidate in candidates:
            test={'ports':[dict(port,published=candidate)]}
            try:check_port(test)
            except DeployError:continue
            print(f'{name}: port {start} unavailable; candidate {candidate}')
            if not automatic:
                answer=input(f'Use port {candidate}? [Y/n or enter port] ').strip()
                if answer.lower() in ('n','no'):raise original
                if answer.lower() not in ('','y','yes'):
                    try:candidate=port_number(answer)
                    except argparse.ArgumentTypeError as e:raise DeployError(str(e)) from None
                    check_port({'ports':[dict(port,published=candidate)]})
            set_port(name,candidate)
            result,_=config(name,project)
            check_port(result)
            return result
        raise original


def show_endpoint(name,svc):
    if not svc.get('ports'):
        print(f'{name}: internal only http://gs-hub-{name}:{PORTS[name]}; no host port')
    else:
        port=svc['ports'][0];ip=port.get('host_ip','0.0.0.0')
        host='127.0.0.1' if ip=='0.0.0.0' else ip
        print(f'{name}: {ip}:{port["published"]}; local URL http://{host}:{port["published"]}')
    print(f'Settings: {env_path(name)}'+(f'; port override: {port_path(name)}' if port_path(name).exists() else '')+(f'; bind override: {bind_path(name)}' if bind_path(name).exists() else ''))


def checkpoint(path=None):
    if path is None:
        private_dir(STATE/'weights')
        path=STATE/'weights'/'pretained_model.pt'
        if not path.exists():
            print('Downloading UniSHARP checkpoint (approximately 4.73 GB); checksum required',flush=True)
            fd,tmp=tempfile.mkstemp(prefix='.checkpoint-',dir=path.parent);os.close(fd)
            try:
                run(['curl','--fail','--location','--proto','=https','--proto-redir','=https','--retry','3','--output',tmp,CHECKPOINT_URL])
                verify_checkpoint(Path(tmp))
                os.chmod(tmp,0o644)
                # Never overwrite a concurrent/operator file.
                os.link(tmp,path)
            finally:
                Path(tmp).unlink(missing_ok=True)
    path=Path(path).expanduser().resolve(strict=True)
    verify_checkpoint(path)
    return path


def verify_checkpoint(path):
    if not path.is_file():
        raise DeployError('UniSHARP checkpoint is not a regular file')
    with path.open('rb') as f:
        digest=hashlib.file_digest(f,'sha256').hexdigest()
    if digest!=CHECKPOINT_SHA:
        raise DeployError('UniSHARP checkpoint SHA-256 mismatch; do not execute it')


def prepare_art(bind, art_root=None):
    private_dir(STATE/'upstream')
    source=Path(art_root).expanduser().resolve() if art_root else STATE/'upstream'/'GaussianArt'
    if not source.exists():
        if art_root:
            raise DeployError('--art-root must refer to an existing checkout')
        run(['git','clone','--depth','1','--branch',ART_TAG,'https://github.com/takago/GaussianArt.git',source])
    sha=run(['git','-C',source,'rev-parse',ART_TAG+'^{commit}'],capture=True).decode().strip()
    if sha!=ART_COMMIT:
        raise DeployError('Unexpected GaussianArt release tag')
    art_env=STATE/'gaussianart-service.env'
    private_write(art_env, '\n'.join(['# Independent GaussianArt settings; offline circles by default.',
        'GS_ART_LLM_BASE_URL=','GS_ART_LLM_MODEL=','GS_ART_LLM_API_KEY=','GS_ART_LLM_ALLOW_HTTP=0',
        'GS_GENERATOR_KEY='+secrets.token_hex(32),'']))
    private_write(env_path('gaussianart'),config_line('GAUSSIANART_IMAGE',ART_IMAGE)+config_line('GAUSSIANART_SERVICE_ENV',art_env)+config_line('GS_ART_BIND',bind)+'GS_ART_PORT=8103\n')
    return source



ART_FIELDS = ('BASE_URL','MODEL','API_KEY','REASONING_EFFORT','RESPONSE_MODE','STREAM','ALLOW_HTTP')


def managed_art_env():
    path = STATE/'gaussianart-service.env'
    if path.is_symlink() or not path.is_file() or env_path('gaussianart').is_symlink():
        raise DeployError('Managed Art settings not found; edit your independent Art deployment instead')
    # Only edit the generated file, not an arbitrary operator-supplied env_file.
    lines = [line for line in env_path('gaussianart').read_text().splitlines()
             if re.match(r'^\s*(?:export\s+)?GAUSSIANART_SERVICE_ENV\s*=',line)]
    if lines != [config_line('GAUSSIANART_SERVICE_ENV',path).strip()]:
        raise DeployError('Custom Art service env; edit it manually and use manage.sh test-llm gaussianart')
    return path


def managed_art_env_available():
    try:managed_art_env();return True
    except DeployError:return False


def art_settings_text(old, updates):
    # Only single-line dotenv assignments are edited. Preserve all unrelated lines
    # and refuse ambiguous/multiline syntax instead of rewriting operator secrets.
    result=[]; seen=set()
    for line in old.splitlines(keepends=True):
        raw=line.rstrip('\r\n')
        if not raw.strip() or raw.lstrip().startswith('#'):
            result.append(line);continue
        match=re.fullmatch(r'([A-Za-z_][A-Za-z0-9_]*)=(?:[^\"\'\\]*|\'[^\'\\]*\'|\"[^\"\\]*\")',raw)
        if not match:
            raise DeployError('Complex Art dotenv syntax; edit the service env manually')
        key=match[1]
        if key in seen:raise DeployError('Duplicate Art dotenv assignment; edit manually')
        seen.add(key)
        if key not in updates:result.append(line)
    text=''.join(result)
    if text and not text.endswith('\n'):text+='\n'
    return text+''.join(config_line(k,v) for k,v in updates.items())


def atomic_art_write(path, text):
    fd,tmp=tempfile.mkstemp(prefix='.art-env-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as f:f.write(text)
        os.replace(tmp,path)
    finally:Path(tmp).unlink(missing_ok=True)


def art_prompt(current):
    if not sys.stdin.isatty():raise DeployError('Interactive Art configuration requires a terminal; edit service env manually')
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
    if mode!='1':raise DeployError('Invalid Art mode')
    url=ask('LLM Base URL (including /v1)','BASE_URL')
    model=ask('LLM model ID','MODEL')
    try:
        u=urlsplit(url);_=u.port
        if u.scheme not in ('http','https') or not u.hostname or u.username is not None or u.password is not None or u.query or u.fragment or any(c.isspace() or ord(c)<32 for c in url) or '\\' in url:raise ValueError
        if not model.strip() or len(model)>256 or any(ord(c)<32 for c in model):raise ValueError
    except ValueError:raise DeployError('Invalid LLM URL or model') from None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',getpass.GetPassWarning)
            key=getpass.getpass('LLM API key (blank keeps existing; type CLEAR to remove): ')
    except getpass.GetPassWarning:
        raise DeployError('Cannot read API key without echo; use a real terminal') from None
    key='' if key=='CLEAR' else key or old('API_KEY')
    if len(key)>4096 or any(not 33<=ord(c)<=126 for c in key):raise DeployError('Invalid LLM API key')
    effort=ask('Reasoning effort (auto/none/low/medium/high)','REASONING_EFFORT','auto')
    response=ask('Response mode (json_object/prompt/json_schema)','RESPONSE_MODE','json_object')
    stream=ask('Streaming (1/0)','STREAM','1')
    if effort not in ('auto','none','low','medium','high') or response not in ('json_object','prompt','json_schema') or stream not in ('0','1'):raise DeployError('Invalid LLM option')
    allow='0'
    if u.scheme=='http':
        confirm(False,'HTTP sends credentials without TLS. Use only an isolated trusted network. Continue?')
        allow='1'
    return {prefix+k:v for k,v in zip(ART_FIELDS,(url,model,key,effort,response,stream,allow))}


def test_art_llm(project, *, running=True):
    code=(ROOT/'tools'/'art_llm_probe.py').read_text()
    cmd=('exec','-T','gaussianart') if running else ('run','--rm','--no-deps','-T','--entrypoint','python','gaussianart')
    if running:cmd+=('python',)
    # No credentials in argv; upstream planner reads the container's environment.
    print('Testing configured LLM with one completion request (provider charges may apply)...',flush=True)
    compose('gaussianart',project,*cmd,'-c',code,quiet=True)


def configure_art(project, *, initial=False, ack=False):
    path=managed_art_env()
    current,key=config('gaussianart',project)
    updates=art_prompt(current)
    if updates is None:return False
    old=path.read_text();new=art_settings_text(old,updates)
    if new==old:return False
    if not initial:confirm(ack,'Apply Art settings and recreate the container? Finish active jobs first.')
    # Test proposed settings in a disposable container, without publishing ports.
    # Keep the existing service running if the connection test fails.
    atomic_art_write(path,new)
    try:
        proposed,new_key=config('gaussianart',project)
        if new_key!=key or any(proposed.get('environment',{}).get(k,'')!=v for k,v in updates.items()):
            raise DeployError('Effective Art settings differ; refusing to apply')
        if updates.get('GS_ART_LLM_BASE_URL'):
            test_art_llm(project,running=False)
    except BaseException:
        atomic_art_write(path,old)
        raise
    if not initial:
        compose('gaussianart',project,'up','-d','--force-recreate','--no-build','gaussianart')
        ready('gaussianart',project,key)
        print('Art settings applied. Refresh the service in Hub WebUI (Services > Test); local registration can also be refreshed with manage.sh register gaussianart.')
    return True


def setup_env(name, bind, args):
    p=env_path(name)
    if name=='gaussianart':
        return prepare_art(bind,args.art_root) if not p.exists() else None
    if p.exists():
        private_write(p,'')  # Validate and restrict permissions without reading/sourcing.
        return None
    prefix=PREFIXES[name]
    content=config_line(KEYS[name],secrets.token_hex(32))+config_line(prefix+'_BIND',bind)+f'{prefix}_PORT={PORTS[name]}\n'
    if name=='server':
        content+='GS_SIGNING=1\nGS_PUBLIC_READ=0\n'
    if name=='unisharp':
        path=checkpoint(args.checkpoint)
        content+='ACCEPT_UNISHARP_NC=1\n'+config_line('GS_UNISHARP_CHECKPOINT',path)
    private_write(p,content)
    return None


PROBE = '''import json,os,sys,urllib.request
open_local=urllib.request.build_opener(urllib.request.ProxyHandler({})).open
port=int(sys.argv[1]); server=port==8000
expected=sys.stdin.read().strip()
key=os.environ.get('GS_API_KEY' if server else 'GS_GENERATOR_KEY','')
if key!=expected: raise SystemExit('Running container key differs from configured key; review/recreate explicitly')
base=f'http://127.0.0.1:{port}'
with open_local(base+'/health',timeout=4) as r: json.load(r)
req=urllib.request.Request(base+'/v1/info',headers={'Authorization':'Bearer '+key})
with open_local(req,timeout=4) as r: info=json.load(r)
if not server and (info.get('api')!='gaussiansplat.generator.v1' or not info.get('models')): raise SystemExit('No compatible generator models')
print('Authenticated API ready' + ('' if server else ': '+', '.join(m['id'] for m in info['models'])))
'''
GPU_CHECK = "import torch; assert torch.cuda.is_available(), 'CUDA unavailable'; assert torch.cuda.is_bf16_supported(), 'BF16 unavailable'; x=torch.ones(1,device='cuda',dtype=torch.bfloat16); assert (x+x).item()==2; print(torch.__version__, torch.version.cuda, torch.cuda.get_device_name(0))"


def probe_gpu(name, project):
    # Use only the just-built service image; never pull a diagnostic image.
    try:
        compose(name,project,'run','--rm','--no-deps','-T','--entrypoint','python','--pull','never',name,'-c',GPU_CHECK)
    except DeployError:
        print('GPU check failed in the service image. Check the preceding Docker/PyTorch error, driver, NVIDIA Container Toolkit and BF16 support. No diagnostic image was pulled.', file=sys.stderr)
        print('On a rootful Linux Docker installation, if Toolkit is installed but not configured: sudo nvidia-ctk runtime configure --runtime=docker; sudo systemctl restart docker (interrupts running containers). See https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html . No system changes were made automatically.', file=sys.stderr)
        raise



def ready(name, project, key, attempts=30):
    for attempt in range(attempts):
        try:
            out=compose(name,project,'exec','-T',name,'python','-c',PROBE,str(PORTS[name]),input=key.encode(),capture=True,quiet=True)
        except DeployError:
            if attempt+1<attempts:time.sleep(2)
            continue
        if private_path(name).exists():
            # Desired Compose config alone is insufficient for an old/no-recreate container.
            ids=container_ids(name,project,running=True)
            if len(ids)!=1:raise DeployError('Expected one running local generator')
            bindings=json.loads(docker('inspect','--format','{{json .HostConfig.PortBindings}}',ids[0],capture=True,quiet=True))
            if bindings and any(bindings.values()):
                raise DeployError('Running container still publishes a host port; use manage.sh hide')
        print(f'{name}: {out.decode().strip()}');return
    raise DeployError(f'{name}: authenticated API did not become ready; inspect manage.sh logs {name}. A changed .env may require restart.')


REGISTER = '''import json,os,sys,urllib.request
open_local=urllib.request.build_opener(urllib.request.ProxyHandler({})).open
payload=json.load(sys.stdin); base='http://127.0.0.1:8000'; headers={'Authorization':'Bearer '+os.environ['GS_API_KEY'],'Content-Type':'application/json'}
def api(method,path,data=None):
    req=urllib.request.Request(base+path,headers=headers,method=method,data=json.dumps(data).encode() if data is not None else None)
    with open_local(req,timeout=40) as r:return json.load(r)
items=api('GET','/v1/services')['items']
existing=[x for x in items if x['url']==payload['url']]
if existing:
    # Never overwrite or consolidate operator registrations implicitly.
    if len(existing)!=1 or existing[0]['model'] is not None:raise SystemExit('Existing legacy registrations; review Services manually')
    result=api('POST','/v1/services/'+existing[0]['id']+'/test',{})
    if not result.get('available'):raise SystemExit('Existing registration not available; review key/connection manually')
    print('Existing registration verified: '+result['name'])
else:
    result=api('POST','/v1/services',payload);print('Registered: '+result['name'])
'''


def register_local(name, server_project):
    if not local_path('server').is_file() or not local_path(name).is_file():
        raise DeployError('Both services must be installed with --local; existing external registrations use WebUI')
    project=project_for(name)
    _,key=config(name,project)
    ready(name,project,key,attempts=1)
    payload={'name':LABELS[name],'url':f'http://gs-hub-{name}:{PORTS[name]}','api_key':key,'allow_http':True,'accept_noncommercial':name=='unisharp'}
    compose('server',server_project,'exec','-T','server','python','-c',REGISTER,input=json.dumps(payload).encode())


def owns_published_port(name, project, port):
    ids=container_ids(name,project,running=True)
    if not ids:return False
    if len(ids)!=1:raise DeployError('Expected one running container')
    bindings=json.loads(docker('inspect','--format','{{json .NetworkSettings.Ports}}',ids[0],capture=True,quiet=True)) or {}
    return any(str(p.get('HostPort'))==str(port) for p in (bindings.get(f'{PORTS[name]}/tcp') or []))


def auto_register(name):
    # A generator-only install can join a previously managed local Hub.
    if not local_path(name).is_file():
        return
    if not local_path('server').is_file() or not env_path('server').is_file() or not (STATE/'server-project').is_file():
        print(f'{name}: no managed local Hub yet; registration pending. Run setup.sh server --local or manage.sh register {name} after Hub is ready.')
        return
    server_project=project_for('server')
    if not container_ids('server',server_project,running=True):
        print(f'{name}: local Hub is stopped; registration pending. Start Hub and run manage.sh register {name}.')
        return
    _,server_key=config('server',server_project)
    ready('server',server_project,server_key)
    register_local(name,server_project)


def install(name,args):
    project=project_for(name,args.server_project,setup=True)
    if name=='idol':
        confirm(args.accept_idol_licenses,'Review Idol code/weights licenses in docs/IDOL.md and accept local execution?')
        gpu_preflight()
    if name=='unisharp':
        confirm(args.accept_unisharp_nc,'Review docs/UNISHARP.md; accept CC BY-NC 4.0 and non-commercial use?')
        gpu_preflight()
    # Missing credentials must not trigger a fresh key for an already installed container.
    if not env_path(name).exists():
        ids=docker('ps','-a','--filter',f'label=com.docker.compose.project={project}',
                   '--filter',f'label=com.docker.compose.service={name}','--format','{{.ID}}',capture=True).decode().splitlines()
        if ids:
            raise DeployError(f'{name}: existing container requires original {env_path(name).name}; restore it first')
    source=setup_env(name,args.bind,args)
    existing=container_ids(name,project)
    requested=getattr(args,'port',None)
    if requested is not None and (private_path(name).exists() or (args.local and name!='server')):
        raise DeployError('Local-only generator has no host port; omit --port')
    if requested is not None:
        if existing:raise DeployError('Existing container: use manage.sh port SERVICE --port NUMBER --ack-stop')
        set_port(name,requested)
    if args.local:
        local_network(name,project,existing)
        if name!='server' and not existing:hide_ports(name)
        elif name!='server' and not private_path(name).exists():
            print(f'{name}: existing published port retained; use manage.sh hide {name} --ack-stop')
    svc,key=config(name,project)
    if not existing:
        svc=select_port(name,project,svc,getattr(args,'auto_port',False))
        if name=='unisharp':
            # Validate even an existing operator-supplied env. Compose mount source is authoritative.
            mounts=[v for v in svc['volumes'] if v['target']=='/weights/pretained_model.pt']
            if len(mounts)!=1 or not mounts[0].get('read_only'):
                raise DeployError('Expected read-only UniSHARP checkpoint mount')
            verify_checkpoint(Path(mounts[0]['source']))
        if name=='gaussianart':
            if svc['image']!=ART_IMAGE:
                raise DeployError('Custom Art image: use upstream/manual deployment rather than automatic build')
            if source is None:
                source=prepare_art(args.bind,args.art_root)
            run(['bash',ROOT/'tools/build-gaussianart-image.sh',source])
            changed=False
            if sys.stdin.isatty() and managed_art_env_available():
                changed=configure_art(project,initial=True)
            if not changed and (svc.get('environment',{}).get('GS_ART_LLM_BASE_URL') or svc.get('environment',{}).get('GS_ART_LLM_MODEL')):
                test_art_llm(project,running=False)
        else:
            compose(name,project,'build',name)
        if name in ('idol','unisharp'):
            probe_gpu(name,project)
        if name=='idol':
            compose(name,project,'run','--rm','--no-deps','-T',name,'download','--accept-model-licenses')
        if name=='unisharp':
            compose(name,project,'run','--rm','--no-deps','-T','--entrypoint','python',name,'-c',"import os; assert os.access('/weights/pretained_model.pt',os.R_OK)")
    else:
        print(f'{name}: existing container; not rebuilding or replacing')
    compose(name,project,'up','-d','--no-recreate',name)
    ready(name,project,key)
    show_endpoint(name,svc)
    return project


def backup(project, ack):
    confirm(ack,'Backup stops the catalogue; finish active jobs and remote cleanup first. Continue?')
    if not container_ids('server',project):
        raise DeployError('No existing catalogue container; refusing to back up an uninitialized volume')
    private_dir(STATE/'backups')
    dest=Path(tempfile.mkdtemp(prefix=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-'),dir=STATE/'backups'))
    running=bool(container_ids('server',project,running=True))
    if running:compose('server',project,'stop','server')
    try:
        with (dest/'data.tar.gz').open('xb') as f:
            compose('server',project,'run','--rm','--no-deps','-T','--entrypoint','tar','server','-C','/data','-czf','-','.',output=f)
        archive=dest/'data.tar.gz'
        archive.chmod(0o600)
        if not archive.stat().st_size:
            raise DeployError('Empty backup archive')
        with archive.open('rb') as f:
            digest=hashlib.file_digest(f,'sha256').hexdigest()
        private_write(dest/'server.env',env_path('server').read_text())
        private_write(dest/'SHA256SUMS',digest+'  data.tar.gz\n')
        private_write(dest/'COMPLETE',f'project={project}\n')
        print(f'Backup created: {dest} (contains secrets; protect it)')
    finally:
        if running:compose('server',project,'start','server')


# Uninstall deliberately does not invoke Compose interpolation. A failed install
# or missing .env must not make it impossible to remove known Docker resources.
VOLUME_KEYS = {'server': ('gs_data',), 'idol': ('idol_cache',),
               'unisharp': ('unisharp_cache', 'unisharp_torchhub', 'unik3d_cache'),
               'gaussianart': ()}


def uninstall_project(name):
    if name == 'server':
        path = STATE/'server-project'
        if path.is_symlink():
            raise DeployError('Invalid server project state')
        if not path.exists():
            return 'gaussiansplat-server'
    return project_for(name)


def docker_lines(*args):
    return [line for line in docker(*args,capture=True).decode().splitlines() if line.strip()]


def uninstall_plan(names, purge):
    plan = {'containers': [], 'images': [], 'networks': [], 'volumes': []}
    # Capture image IDs before removing containers. Delete only our standard
    # image tags or dangling images with matching project/service provenance.
    rows = [json.loads(x) for x in docker_lines('image','ls','--no-trunc','--format','{{json .}}')]
    images = {}
    for row in rows:
        images.setdefault(row['ID'], []).append((row['Repository'],row['Tag']))
    for name in names:
        project = uninstall_project(name)
        filters = ('--filter',f'label=com.docker.compose.project={project}',
                   '--filter',f'label=com.docker.compose.service={name}')
        ids = docker_lines('ps','-aq','--no-trunc',*filters)
        attached = set()
        for cid in ids:
            labels=json.loads(docker('container','inspect','--format','{{json .Config.Labels}}',cid,capture=True)) or {}
            if labels.get('com.docker.compose.project')!=project or labels.get('com.docker.compose.service')!=name:continue
            plan['containers'].append(cid)
            attached.update(docker_lines('container','inspect','--format','{{.Image}}',cid))
        labelled = set(docker_lines('image','ls','--no-trunc','--filter',f'label=com.docker.compose.project={project}',
                         '--filter',f'label=com.docker.compose.service={name}','--format','{{.ID}}'))
        expected = {ART_IMAGE} if name=='gaussianart' else {f'{project}-{name}:latest'}
        for image_id,tags in images.items():
            if all(pair==('<none>','<none>') for pair in tags):
                if image_id in attached:
                    plan['images'].append((image_id,image_id))
                elif image_id in labelled:
                    labels=json.loads(docker('image','inspect','--format','{{json .Config.Labels}}',image_id,capture=True)) or {}
                    if labels.get('com.docker.compose.project')==project and labels.get('com.docker.compose.service')==name:
                        plan['images'].append((image_id,image_id))
            else:
                for repo,tag in tags:
                    ref=f'{repo}:{tag}'
                    if ref in expected:
                        plan['images'].append((ref,image_id))
        networks = docker_lines('network','ls','--filter',f'label=com.docker.compose.project={project}',
                                '--filter','label=com.docker.compose.network=default','--format','{{.Name}}')
        if project+'_default' in networks:
            labels=json.loads(docker('network','inspect','--format','{{json .Labels}}',project+'_default',capture=True)) or {}
            if labels.get('com.docker.compose.project')==project and labels.get('com.docker.compose.network')=='default':
                plan['networks'].append(project+'_default')
        if purge:
            for key in VOLUME_KEYS[name]:
                candidates = docker_lines('volume','ls','--filter',f'label=com.docker.compose.project={project}',
                              '--filter',f'label=com.docker.compose.volume={key}','--format','{{.Name}}')
                if project+'_'+key in candidates:
                    labels=json.loads(docker('volume','inspect','--format','{{json .Labels}}',project+'_'+key,capture=True)) or {}
                    if labels.get('com.docker.compose.project')==project and labels.get('com.docker.compose.volume')==key:
                        plan['volumes'].append(project+'_'+key)
    if set(names)==set(NAMES):
        local = docker_lines('network','ls','--filter','label=org.gaussiansplat.hub=local','--format','{{.Name}}')
        if NETWORK in local:
            labels=json.loads(docker('network','inspect','--format','{{json .Labels}}',NETWORK,capture=True)) or {}
            if labels.get('org.gaussiansplat.hub')=='local':plan['networks'].append(NETWORK)
    return {key:list(dict.fromkeys(values)) for key,values in plan.items()}


def uninstall(names, *, purge=False, dry_run=False, ack=False):
    plan = uninstall_plan(names,purge)
    for kind,values in plan.items():
        print(f'{kind}: '+(', '.join(x[0] if kind=='images' else x for x in values) or '(none)'))
    print('Preserved: host .env / .hub settings, backups, upstream checkout and bind-mounted checkpoints.')
    print('Catalogue registrations are not changed; removed generators appear offline until reinstalled or removed in WebUI.')
    if not purge:print('Named data/model volumes are preserved.')
    else:print('WARNING: listed volumes contain irreplaceable catalogue data/signing keys or model caches; deletion is permanent.')
    if dry_run or not any(plan.values()):return
    confirm(ack,'Uninstall listed Docker resources? Active jobs may be interrupted. Continue?')
    # No force, no global prune, no -v on container removal. Docker refuses
    # resources still in use. Re-check images/networks after container removal.
    for cid in plan['containers']:
        docker('stop',cid)
        docker('rm',cid)
    for ref,image_id in plan['images']:
        if docker_lines('ps','-aq','--filter',f'ancestor={image_id}'):
            print(f'Keeping image {ref}: referenced by another container.');continue
        # Avoid deleting a tag that was changed since planning.
        current=[json.loads(row) for row in docker_lines('image','ls','--no-trunc','--format','{{json .}}')]
        matching=[row for row in current if row['ID']==image_id]
        if ref==image_id:
            if not matching or any((r['Repository'],r['Tag'])!=('<none>','<none>') for r in matching):
                print(f'Keeping image {ref}: no longer dangling or absent.');continue
        elif not any(f"{r['Repository']}:{r['Tag']}"==ref for r in matching):
            print(f'Keeping image {ref}: tag changed or absent.');continue
        docker('image','rm',ref)
    for name in plan['networks']:
        if docker_lines('network','inspect','--format','{{range .Containers}}{{println .Name}}{{end}}',name):
            print(f'Keeping network {name}: connected containers remain.');continue
        docker('network','rm',name)
    for name in plan['volumes']:
        if docker_lines('ps','-aq','--filter',f'volume={name}'):
            print(f'Keeping volume {name}: referenced by another container.');continue
        docker('volume','rm',name)
    print('Uninstall finished. Re-run with --dry-run to inspect remaining matching resources.')


def select():
    if not sys.stdin.isatty():raise DeployError('Specify services when not running interactively')
    print('Select services (space-separated numbers): 1 Server, 2 Idol, 3 UniSHARP, 4 GaussianArt')
    value=input('Selection [1]: ').strip() or '1'
    if any(x not in ('1','2','3','4') for x in value.split()):raise DeployError('Invalid selection')
    return [NAMES[int(x)-1] for x in value.split()]


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='mode',required=True)
    s=sub.add_parser('setup');s.add_argument('services',nargs='*',metavar='SERVICE')
    s.add_argument('--bind',default='127.0.0.1',help='Host IP for new env files only; LAN requires explicit bind and firewall')
    s.add_argument('--local',action='store_true',help='Shared Docker network; new generators have no host port')
    s.add_argument('--port',type=port_number,help='Published host port (one service, new container)')
    s.add_argument('--auto-port',action='store_true',help='Allow next free host port when occupied (new containers only)')
    s.add_argument('--server-project',help='Existing Compose project name, to preserve its volume')
    s.add_argument('--accept-idol-licenses',action='store_true');s.add_argument('--accept-unisharp-nc',action='store_true')
    s.add_argument('--checkpoint',help='Existing verified UniSHARP checkpoint; otherwise download')
    s.add_argument('--art-root',help='Existing GaussianArt checkout containing pinned tag')
    m=sub.add_parser('manage');m.add_argument('action',choices=('status','start','stop','restart','logs','register','backup','port','bind','hide','config','test-llm','uninstall'))
    m.add_argument('services',nargs='*',metavar='SERVICE');m.add_argument('--ack-stop',action='store_true',help='Acknowledge interruption of active jobs for restart/backup')
    m.add_argument('--port',type=port_number,help='New published host port for port action')
    m.add_argument('--bind',help='New IPv4 host address for bind action')
    m.add_argument('--purge-data',action='store_true',help='Uninstall: permanently delete selected labelled Docker data/model volumes')
    m.add_argument('--dry-run',action='store_true',help='Uninstall: list targets without deleting them')
    return p


def main(argv=None):
    os.umask(0o077)
    args=parser().parse_args(argv)
    names=args.services or (select() if args.mode=='setup' else list(NAMES) if args.action=='status' else ['server'] if args.action=='backup' else [])
    if args.mode=='manage' and args.action=='uninstall' and names==['all']:names=list(NAMES)
    if not names or any(x not in NAMES for x in names):raise DeployError('Choose server, idol, unisharp or gaussianart')
    names=[x for x in NAMES if x in names]
    if args.mode=='setup':
        try:ipaddress.IPv4Address(args.bind)
        except ValueError:raise DeployError('--bind must be an IPv4 address') from None
        if args.port is not None and len(names)!=1:raise DeployError('--port requires exactly one service')
        if args.port is not None and args.local and names[0]!='server':raise DeployError('Local-only generator has no host port; omit --port')
        if args.server_project and 'server' not in names:raise DeployError('--server-project requires server')
        if args.bind!='127.0.0.1':print('WARNING: non-loopback HTTP bind; use trusted HTTPS/firewall, private development only')
    if args.mode=='manage':
        if args.action!='uninstall' and (args.purge_data or args.dry_run):raise DeployError('--purge-data and --dry-run require uninstall')
        if args.action=='port' and (len(names)!=1 or args.port is None):raise DeployError('Specify one service and --port NUMBER')
        if args.action!='port' and args.port is not None:raise DeployError('--port requires the port action')
        if args.action=='bind':
            if len(names)!=1 or args.bind is None:raise DeployError('Specify one service and --bind IPv4_ADDRESS')
            try:ipaddress.IPv4Address(args.bind)
            except ValueError:raise DeployError('--bind must be an IPv4 address') from None
            if args.bind!='127.0.0.1':print('WARNING: non-loopback HTTP bind; use trusted HTTPS/firewall, private development only')
        elif args.bind is not None:raise DeployError('--bind requires the bind action')
        if args.action=='hide' and (len(names)!=1 or names[0]=='server'):raise DeployError('Choose one local generator to hide')
        if args.action in ('config','test-llm') and names!=['gaussianart']:raise DeployError('Choose gaussianart for LLM configuration/test')
    if args.mode=='manage' and args.action=='uninstall':
        if STATE.is_symlink():raise DeployError('Invalid state directory')
        preflight()
        uninstall(names,purge=args.purge_data,dry_run=args.dry_run,ack=args.ack_stop)
        return
    private_dir(STATE)
    preflight()
    if args.mode=='setup':
        # Sequential, fail-fast; never tear down successful earlier services on error.
        for name in names:
            install(name,args)
            if name!='server':
                auto_register(name)
            elif local_path('server').is_file():
                # Hub added later: register previously installed, running local generators.
                for generator in NAMES[1:]:
                    if generator not in names and local_path(generator).is_file() and env_path(generator).is_file():
                        if container_ids(generator,project_for(generator),running=True):auto_register(generator)
        print('Setup complete. Health/API checks are not GPU inference or rendering tests.')
        if 'gaussianart' in names:print('LLM configuration: manage.sh config gaussianart; test running settings: manage.sh test-llm gaussianart.')
        return
    if args.action=='register':
        if 'server' in names:raise DeployError('Select generator(s) to register')
        for name in names:register_local(name,project_for('server'))
        return
    if args.action=='backup':
        if names!=['server']:raise DeployError('Only catalogue backups are supported')
        backup(project_for('server'),args.ack_stop);return
    if args.action=='logs' and len(names)!=1:raise DeployError('Choose one service for logs')
    if args.action in ('restart','port','bind','hide'):confirm(args.ack_stop,'Recreate containers and lose ephemeral generator jobs; finish active jobs first. Continue?')
    for name in names:
        if not env_path(name).is_file():
            if args.action=='status':print(f'{name}: not configured');continue
            raise DeployError(f'{name}: not configured')
        if args.action=='status' and name=='server' and not (STATE/'server-project').is_file():
            print('server: not managed; use existing Compose commands');continue
        project=project_for(name)
        if args.action=='status':compose(name,project,'ps','--all',name);continue
        if not container_ids(name,project):raise DeployError(f'{name}: no existing container; run setup.sh first')
        if args.action=='config':configure_art(project,ack=args.ack_stop)
        elif args.action=='test-llm':test_art_llm(project)
        elif args.action=='logs':compose(name,project,'logs','-f',name)
        elif args.action=='stop':compose(name,project,'stop',name)
        elif args.action=='start':
            _,key=config(name,project);compose(name,project,'start',name);ready(name,project,key)
        elif args.action in ('restart','port','bind','hide'):
            svc,key=config(name,project)
            if args.action=='port':
                if not svc.get('ports'):raise DeployError('Local-only generator has no host port')
                old=svc['ports'][0]
                if int(old['published'])!=args.port:
                    check_port({'ports':[dict(old,published=args.port)]})
                    set_port(name,args.port)
                else:
                    print('Configured port already matches; recreating explicitly')
            elif args.action=='bind':
                if not svc.get('ports'):raise DeployError('Local-only generator has no host port')
                old=svc['ports'][0]
                if old.get('host_ip','0.0.0.0')!=args.bind:
                    # The running service may itself own this port (e.g. loopback -> wildcard).
                    # Docker is authoritative when replacing it; do not mistake its socket for another service.
                    if not owns_published_port(name,project,int(old['published'])):
                        check_port({'ports':[dict(old,host_ip=args.bind)]})
                    else:
                        print('Current container owns this port; Docker will check the new address on recreation.')
                    set_bind(name,args.bind)
                else:print('Configured bind already matches; recreating explicitly')
            elif args.action=='hide':
                hide_ports(name)
            svc,key=config(name,project)
            # Persist desired settings for retry if Docker fails. No unrelated container is stopped.
            compose(name,project,'up','-d','--force-recreate','--no-build',name)
            ready(name,project,key);show_endpoint(name,svc)


if __name__=='__main__':
    try:main()
    except (DeployError,OSError,ValueError) as e:
        print('ERROR: '+str(e),file=sys.stderr);sys.exit(1)
    except KeyboardInterrupt:
        print('\nInterrupted; existing services and volumes retained.',file=sys.stderr);sys.exit(130)
