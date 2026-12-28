"""Private files, locking, and image selection. No Docker or network side effects on import."""
from __future__ import annotations
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile

IMAGE = re.compile(r'sha256:[0-9a-f]{64}\Z')
PIN = re.compile(r'gaussiansplat-hub-local/(server|idol|unisharp|gaussianart):[a-z0-9][a-z0-9_.-]{0,127}\Z')


def atomic(path, data):
    if path.is_symlink():raise ValueError('Refusing symlink state file')
    fd,tmp=tempfile.mkstemp(prefix='.write-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
        parent=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(parent)
        finally:os.close(parent)
    finally:Path(tmp).unlink(missing_ok=True)


def write_json(path,data):
    atomic(path,(json.dumps(data,indent=2,sort_keys=True)+'\n').encode())


def pin_path(d,name):return d.STATE/f'image-{name}.json'


def pin(d,name,image):
    if not PIN.fullmatch(image) or not image.startswith('gaussiansplat-hub-local/'+name+':'):
        raise d.DeployError('Invalid managed image reference')
    write_json(pin_path(d,name),{'services':{name:{'image':image,'pull_policy':'never'}}})


def pin_file(d,name):
    p=pin_path(d,name)
    if p.is_symlink():raise d.DeployError('Invalid managed image state')
    if p.exists():
        try:
            obj=json.loads(p.read_text());image=obj['services'][name]['image']
            if obj!={'services':{name:{'image':image,'pull_policy':'never'}}} or not PIN.fullmatch(image) or not image.startswith('gaussiansplat-hub-local/'+name+':'):raise ValueError
        except (OSError,ValueError,TypeError,KeyError):raise d.DeployError('Invalid managed image state') from None
        return p
    return None


@contextmanager
def operation_lock(d):
    # Per Unix account, shared across checkouts. Other Docker users/manual CLI
    # are outside this advisory lock; do not operate them concurrently.
    root=Path.home()/'.cache'/'gaussiansplat-hub'
    d.private_dir(root)
    fd=os.open(root/'operation.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise d.DeployError('Another Hub management operation is active') from None
        yield
    finally:os.close(fd)
