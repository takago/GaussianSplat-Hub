"""Release discovery and exact Git source selection; standard library only."""
from __future__ import annotations
import ast
import json
import re
import urllib.request
from pathlib import Path

REPO = 'takago/GaussianSplat-Hub'
TAG = re.compile(r'v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-(dev|preview|rc)([1-9][0-9]*))?\Z')
SHA = re.compile(r'[0-9a-f]{40}\Z')
ORIGIN = re.compile(r'(?:https://github\.com/|git@github\.com:|ssh://git@(?:github\.com|ssh\.github\.com)(?::443)?/)takago/GaussianSplat-(?:Hub|Server)(?:\.git)?/?\Z', re.I)


def order(tag):
    m = TAG.fullmatch(tag)
    if not m:
        raise ValueError('Unsupported version tag')
    a,b,c,stage,n = m.groups()
    return int(a),int(b),int(c),{'dev':0,'preview':1,'rc':2,None:3}[stage],int(n or 0)


def source_version(root):
    tree = ast.parse((root/'server/__init__.py').read_text())
    for n in tree.body:
        if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='__version__' for t in n.targets):
            v='v'+ast.literal_eval(n.value);order(v);return v
    raise ValueError('Source version missing')


def git(d,*args):
    return d.run(['git','--no-optional-locks','-C',d.ROOT,*args],capture=True,quiet=True).decode().strip()


def clean(d):
    if git(d,'status','--porcelain','--untracked-files=normal'):
        raise d.DeployError('Git worktree is not clean; commit/review changes first')
    for n in ('MERGE_HEAD','CHERRY_PICK_HEAD','REVERT_HEAD','rebase-apply','rebase-merge'):
        path=Path(git(d,'rev-parse','--git-path',n))
        if (d.ROOT/path).exists():raise d.DeployError('Finish the pending Git operation first')


def releases(d, include_preview=False):
    # Bounded, HTTPS, no credentials; GitHub Releases rather than main or draft tags.
    req=urllib.request.Request('https://api.github.com/repos/'+REPO+'/releases?per_page=100',headers={'Accept':'application/vnd.github+json','User-Agent':'GaussianSplat-Hub-maintenance'})
    try:
        with urllib.request.urlopen(req,timeout=15) as r:
            if not r.geturl().startswith('https://api.github.com/repos/'+REPO+'/'):
                raise ValueError('Unexpected release response origin')
            data=r.read(4*1024*1024+1)
        if len(data)>4*1024*1024:raise ValueError('Release list too large')
        rows=json.loads(data)
        if not isinstance(rows,list):raise ValueError('Invalid release list')
        tags=[]
        for row in rows:
            tag=row.get('tag_name','')
            if not isinstance(tag,str) or not TAG.fullmatch(tag) or row.get('draft') is not False:continue
            if not include_preview and (row.get('prerelease') is not False or TAG.fullmatch(tag).group(4)):continue
            if TAG.fullmatch(tag).group(4)=='dev':continue
            tags.append(tag)
        return sorted(set(tags),key=order,reverse=True)
    except (OSError,ValueError,TypeError,AttributeError) as e:
        raise d.DeployError('Could not verify GitHub releases; no update performed') from None


def local_commit(d,tag):
    if not TAG.fullmatch(tag):raise d.DeployError('Specify an exact version tag')
    sha=git(d,'rev-parse','--verify','refs/tags/'+tag+'^{commit}')
    if not SHA.fullmatch(sha):raise d.DeployError('Invalid tag commit')
    return sha


def fetch_target(d,tag,local=False):
    clean(d)
    if local:return local_commit(d,tag)
    if tag not in releases(d,True):raise d.DeployError('Target is not a published release')
    if not ORIGIN.fullmatch(git(d,'remote','get-url','origin')):
        raise d.DeployError('Origin is not the reviewed Hub repository')
    ref='refs/tags/'+tag
    rows=git(d,'ls-remote','origin',ref,ref+'^{}').splitlines()
    refs={r.split()[1]:r.split()[0] for r in rows if len(r.split())==2}
    sha=refs.get(ref+'^{}',refs.get(ref,''))
    if not SHA.fullmatch(sha):raise d.DeployError('Remote tag missing or invalid')
    git(d,'fetch','--no-tags','origin',ref+':'+ref)
    if local_commit(d,tag)!=sha:raise d.DeployError('Tag changed during fetch; inspect manually')
    return sha
