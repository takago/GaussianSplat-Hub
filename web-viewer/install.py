#!/usr/bin/env python3
"""Install the local build into the server's static directory (no Node at runtime)."""
from pathlib import Path
import shutil
from build import build, DIST

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / 'server/web/viewer-dist'
TEMP = TARGET.with_name('viewer-dist.tmp')

def main():
    build()
    if TEMP.exists():
        shutil.rmtree(TEMP)
    try:
        shutil.copytree(DIST, TEMP)
        if TARGET.exists():
            shutil.rmtree(TARGET)
        TEMP.rename(TARGET)
    finally:
        if TEMP.exists():
            shutil.rmtree(TEMP)
    print('Installed:', TARGET)

if __name__ == '__main__':
    main()
