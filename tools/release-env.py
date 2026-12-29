#!/usr/bin/env python3
"""Read-only release prerequisite diagnostics, independent of Hub dependencies."""
import argparse
import importlib
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APT = 'sudo apt install git python3-venv python3-dev build-essential pkg-config libcurl4-openssl-dev cmake ninja-build zlib1g-dev libzstd-dev libzstd1 curl openssl'


def run(args):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=30)
        return p.stdout.strip() if p.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def host_problems():
    errors = []
    if sys.version_info < (3, 11):
        errors.append('Python >= 3.11 required (3.12/3.13 recommended).')
    for cmd in ('git', 'make', 'curl', 'pkg-config', 'cmake', 'node', 'npm', 'dotnet', 'openssl'):
        if not shutil.which(cmd):
            errors.append(f'Missing command: {cmd}')
    import os
    cxx = shlex.split(os.environ.get('CXX', 'g++'))
    if not cxx or not shutil.which(cxx[0]):
        errors.append('Missing C++ compiler (CXX or g++).')
    if shutil.which('pkg-config'):
        for package in ('libcurl', 'libzstd', 'zlib'):
            if run(['pkg-config', '--exists', package]) is None:
                errors.append(f'Missing development package: {package} (pkg-config)')
        if cxx and shutil.which(cxx[0]):
            flags = run(['pkg-config', '--cflags', '--libs', 'libcurl'])
            if flags is not None:
                # Compile and link a real header probe without leaving a build artifact.
                import tempfile
                with tempfile.TemporaryDirectory(prefix='hub-release-probe-') as td:
                    src = Path(td) / 'probe.cpp'
                    src.write_text('#include <curl/curl.h>\nint main(){return curl_global_init(CURL_GLOBAL_DEFAULT);}\n')
                    if run([*cxx, '-std=c++17', str(src), *shlex.split(flags), '-o', str(Path(td)/'probe')]) is None:
                        errors.append('libcurl C++ header/link probe failed (install libcurl4-openssl-dev).')
    if shutil.which('node'):
        version = run(['node', '--version']) or ''
        m = re.match(r'v(\d+)\.', version)
        if not m or int(m[1]) < 22:
            errors.append(f'Node.js >= 22 required; found {version or "unknown"}.')
    if shutil.which('dotnet'):
        sdks = run(['dotnet', '--list-sdks']) or ''
        if not re.search(r'^10\.', sdks, re.M):
            errors.append('.NET 10 SDK required (runtime alone is insufficient).')
    return errors


def python_problems():
    errors = []
    for mod in ('pytest', 'fastapi', 'uvicorn', 'multipart', 'cryptography', 'numpy', 'PIL', 'httpx', 'httpx2', 'mcp', 'spz'):
        try:
            importlib.import_module(mod)
        except Exception as exc:
            errors.append(f'Python import failed: {mod} ({type(exc).__name__})')
    if run([sys.executable, '-m', 'pip', 'check']) is None:
        errors.append('pip check failed; run it with the selected interpreter for details.')
    sys.path.insert(0, str(ROOT))
    try:
        from generators.idol.models import check_spz_revision
        check_spz_revision()
    except Exception as exc:
        errors.append(f'SPZ pin: {exc}')
    return errors


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host-only', action='store_true')
    args = p.parse_args()
    print(f'Release interpreter: {sys.executable} ({sys.version.split()[0]})', flush=True)
    errors = host_problems()
    if not args.host_only:
        errors += python_problems()
    if not shutil.which('gh'):
        print('NOTE: GitHub CLI (gh) is required for publish, not local preparation.')
    if errors:
        for e in errors:
            print('FAIL:', e)
        print('Debian/Ubuntu/Mint system prerequisites (review before running):\n  ' + APT)
        print('Install Node.js 22+ and .NET 10 SDK separately if missing; ensure PATH includes them.')
        if not args.host_only:
            print('Install Python dependencies: bash publish.sh bootstrap (or preserve explicit PYTHON).')
        return 1
    print('Release prerequisite check: PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
