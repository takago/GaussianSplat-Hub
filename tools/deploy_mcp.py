"""Configure only the embedded MCP interface of a managed Hub.

The optional private overlay keeps the original Compose recipe unchanged,
so upgrading an existing Hub image remains an image-only operation.
"""
import getpass
import json
import re
import secrets
import sys
import warnings
from . import deploy_state as state, deploy_update as update, deploy_backup as backup
from hub_mcp.transport import mcp_hosts, HubError


def path(d):
    return d.STATE/'mcp-server.json'


def valid_key(secret):
    # Managed keys are hex so Compose cannot interpret interpolation, quotes,
    # shell syntax, or control characters. Native Config accepts printable keys.
    return isinstance(secret,str) and re.fullmatch(r'[0-9a-fA-F]{64}',secret) is not None


def read(d):
    p=path(d)
    if p.is_symlink():raise d.DeployError('Invalid MCP state file')
    if not p.exists():return None
    try:
        if not p.is_file() or p.stat().st_mode & 0o077:raise ValueError
        obj=json.loads(p.read_text());env=obj['services']['server']['environment']
        if (set(env)-{'GS_MCP_ALLOWED_HOSTS'}!={'GS_MCP_ENABLED','GS_MCP_HTTP_KEY','GS_MCP_ENABLE_GENERATION'}
            or env['GS_MCP_ENABLED']!='1' or env['GS_MCP_ENABLE_GENERATION'] not in ('0','1')
            or not valid_key(env['GS_MCP_HTTP_KEY']) or obj!={'services':{'server':{'environment':env}}}):raise ValueError
        if 'GS_MCP_ALLOWED_HOSTS' in env and env['GS_MCP_ALLOWED_HOSTS']!=','.join(mcp_hosts(env['GS_MCP_ALLOWED_HOSTS'])):raise ValueError
        return env
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        raise d.DeployError('Invalid private MCP configuration; inspect it locally without sharing secrets') from None


def overlay(d):
    return path(d) if read(d) is not None else None


def choose_key(d,old,hub_key):
    if old:return old['GS_MCP_HTTP_KEY']
    if not sys.stdin.isatty():raise d.DeployError('First MCP enablement needs an interactive terminal')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error',getpass.GetPassWarning)
            secret=getpass.getpass('Existing 64-hex MCP key (Enter generates a new private key): ')
    except getpass.GetPassWarning:raise d.DeployError('Cannot read MCP key without echo') from None
    secret=secret or secrets.token_hex(32)
    if not valid_key(secret) or secret==hub_key:raise d.DeployError('Use a separate 64-hex MCP key, not the Hub API key')
    return secret


# Check the actual endpoint from inside the current container, not a host URL.
# Secret remains in its environment; never appears in process arguments/output.
PROBE='''import os,urllib.request,urllib.error,json,sys
base='http://127.0.0.1:8000/mcp'
mode=sys.argv[1]
def call(key=None,origin=None,host=None):
    h={'Content-Type':'application/json','Accept':'application/json, text/event-stream'}
    if key:h['Authorization']='Bearer '+key
    if origin:h['Origin']=origin
    if host:h['Host']=host
    body=json.dumps({'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-11-25','capabilities':{},'clientInfo':{'name':'hub-maintenance','version':'1'}}}).encode()
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(base,body,h),timeout=10) as r:
            return r.status,r.read(1024*1024)
    except urllib.error.HTTPError as e:return e.code,b''
if mode=='off':
    # The original REST BodyLimit can return 401 before routing unknown POSTs.
    assert call(os.environ['GS_API_KEY'])[0]==404
else:
    key=os.environ['GS_MCP_HTTP_KEY']
    assert call()[0]==401 and call(os.environ['GS_API_KEY'])[0]==401
    assert call(key,'http://example.invalid')[0]==403
    status,data=call(key)
    assert status==200 and 'result' in json.loads(data) and 'serverInfo' in json.loads(data)['result']
    from hub_mcp.transport import mcp_hosts
    for host in mcp_hosts(os.environ.get('GS_MCP_ALLOWED_HOSTS','')):
        assert call(host=host)[0]==401 and call(key,'https://evil.invalid',host)[0]==403
        status,data=call(key,host=host)
        assert status==200 and 'serverInfo' in json.loads(data)['result']
print('Embedded MCP '+mode+': verified')
'''


def probe(d,project,mode):
    d.compose('server',project,'exec','-T','server','python','-c',PROBE,mode,quiet=True)


def configure(d,mode,ack,hosts=None):
    if not ack:raise d.DeployError('Pause all clients/edits, finish jobs, then use --ack-stop')
    if hosts is not None:
        if mode=='off':raise d.DeployError('--mcp-hosts requires read or generate mode')
        try:hosts=','.join(mcp_hosts(hosts))
        except HubError as exc:raise d.DeployError(str(exc)) from None
    d.preflight();project=d.project_for('server');cid,obj=update.owned(d,'server',project)
    update.config_matches(d,'server',project,obj)
    _,hub_key=d.config('server',project)
    old=read(d)
    if mode=='off' and old is None:
        print('Embedded MCP already disabled');return
    if mode!='off':
        # Verify actual current image includes the integration and dependency;
        # never silently configure a dev1/old Hub image.
        d.compose('server',project,'exec','-T','server','python','-c','from server.mcp_integration import install_mcp; from mcp.server import MCPServer',quiet=True)
        secret=choose_key(d,old,hub_key)
        if secret==hub_key:raise d.DeployError('Use a separate MCP key')
        new={'GS_MCP_ENABLED':'1','GS_MCP_HTTP_KEY':secret,'GS_MCP_ENABLE_GENERATION':'1' if mode=='generate' else '0'}
        hosts=hosts if hosts is not None else (old or {}).get('GS_MCP_ALLOWED_HOSTS','')
        if hosts:new['GS_MCP_ALLOWED_HOSTS']=hosts
    else:new=None
    if new==old:
        probe(d,project,mode);return
    expected=update.topology(obj);image=obj['Image']
    # Do not recreate against a mutable tag that no longer denotes this image.
    image_ref=obj['Config']['Image']
    if update.image_id(d,image_ref)!=image:raise d.DeployError('Running image reference changed; reconcile before configuring MCP')
    update.hub_probe(d)
    # Config-only backup: same image and schema; no data is overwritten.
    backup.create(d,project,cid,with_data=False,service='server',old_image=image)
    p=path(d)
    old_bytes=p.read_bytes() if old is not None else None
    def write(value):
        if value is None:p.unlink(missing_ok=True)
        else:state.atomic(p,value)
    def recreate():
        if update.image_id(d,image_ref)!=image:raise d.DeployError('Image reference changed')
        d.compose('server',project,'up','-d','--no-deps','--force-recreate','--no-build','--pull','never','server')
        _,current=update.owned(d,'server',project)
        if current['Image']!=image or update.topology(current)!=expected:
            raise d.DeployError('Hub image or topology changed during MCP configuration')
        d.ready('server',project,hub_key)
    attempted=False
    try:
        if new is None:write(None)
        else:state.write_json(p,{'services':{'server':{'environment':new}}})
        configured,_=d.config('server',project)
        effective=configured.get('environment',{})
        if new is None:
            if effective.get('GS_MCP_ENABLED')=='1':raise d.DeployError('Unexpected external MCP settings; review Compose manually')
        elif any(effective.get(k)!=v for k,v in new.items()):raise d.DeployError('Effective MCP configuration differs')
        attempted=True
        recreate();probe(d,project,mode)
    except BaseException:
        write(old_bytes)
        try:
            if attempted:recreate()
        except BaseException:print('MCP configuration restored on disk but service recovery failed; inspect Hub status and logs',file=sys.stderr)
        raise
    print('MCP configuration applied. Only Hub recreated; data and generator services retained.')
    if new is not None:print('MCP key is stored in private .hub/mcp-server.json; do not paste it into logs or chat.')
