#!/usr/bin/env python3
"""Small release checks; no networking and no service/data mutation."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

# Explicit source-only inventory. A new source file must be reviewed and listed.
EXPECTED = set('''.dockerignore
.env.example
.gitignore
Dockerfile
LICENSE
Makefile
README.ja.md
README.md
RELEASE_NOTES.md
THIRD-PARTY-NOTICES.md
compose.idol.yaml
compose.unisharp.yaml
compose.yaml
docs/API.md
docs/DEVELOPMENT.md
docs/GENERATOR-API.md
docs/GENERATORS.md
docs/IDOL.md
docs/RELEASE-CHECK.md
docs/SECURITY.md
docs/UNISHARP.md
generators/__init__.py
generators/api.py
generators/idol/Dockerfile
generators/idol/__init__.py
generators/idol/export_spz.py
generators/idol/models.py
generators/idol/pipeline.py
generators/idol/prepare.py
generators/idol/requirements.txt
generators/idol/service.py
generators/idol/worker.py
generators/unisharp/Dockerfile
generators/unisharp/__init__.py
generators/unisharp/constraints.txt
generators/unisharp/runner.py
publish.sh
requirements-convert.txt
requirements-dev.txt
requirements-generator-api.txt
requirements.txt
server/__init__.py
server/config.py
server/convert.py
server/formats.py
server/generator_client.py
server/generator_protocol.py
server/http_util.py
server/jobs.py
server/main.py
server/signing.py
server/web/index.html
tests/test_idol.py
tests/test_jobs.py
tests/test_server.py
tests/test_unisharp.py
tools/check-release.py
tools/init-env.sh
tools/verify-download.py'''.splitlines()) | set('''.env.gaussianart.example
compose.gaussianart.yaml
docs/CONTENT-EDIT-DEV3.md
docs/GAUSSIANART-DEV4.md
docs/WEB-VIEWER-DEV1.md
docs/WEB-VIEWER-DEV2.md
server/content_edit.py
server/web/.gitignore
server/web/content-editor.js
server/web/viewer-catalog.js
server/web_viewer.py
tests/test_content_edit.py
tests/test_content_edit_jobs.py
tests/test_gaussianart.py
tests/test_web_viewer.py
web-viewer/.gitignore
web-viewer/build.py
web-viewer/install.py
web-viewer/package-lock.json
web-viewer/package.json
web-viewer/serve.py
web-viewer/src/formats.js
web-viewer/src/index.html
web-viewer/src/main.js
web-viewer/src/viewer.css
web-viewer/tests/browser_smoke.py
web-viewer/tests/catalog.test.mjs
web-viewer/tests/catalog_browser_mock.py
web-viewer/tests/content-edit.test.mjs
web-viewer/tests/formats.test.mjs
web-viewer/tests/test_serve.py
'''.splitlines()) | {'docs/V040-DEV1.md','tests/test_gaussianart_v013.py','tests/test_gaussianart_v015.py','docs/V040-DEV2.md','tools/build-gaussianart-image.sh',
                      'tools/import-gaussianart-samples.py','tools/test-gaussianart-live.py',
                      'web-viewer/tests/generation_form_browser.py','docs/GAUSSIANART.md',
                      'setup.sh','manage.sh','tools/deploy.py','tests/test_deploy.py','docs/DEPLOYMENT.md','CITATION.cff',
                      'tools/art_llm_probe.py','tests/test_art_llm.py','tools/cmake/zstd/zstdConfig.cmake','tests/test_spz_build.py'}
EXPECTED |= {'tools/deploy_art.py','tools/deploy_uninstall.py','tools/deploy_state.py','tools/deploy_release.py','tools/deploy_backup.py','tools/deploy_update.py','tests/test_maintenance.py','docs/MAINTENANCE.md','docs/BACKUP-RESTORE.md'}
EXPECTED |= {'examples/csharp/Program.cs', 'hub_mcp/Dockerfile', 'tests/test_mcp_adapter.py', 'hub_mcp/__init__.py', 'server/api_docs.py', 'examples/javascript/hub.mjs', 'requirements-mcp.txt', 'hub_mcp/client.py', 'hub_mcp/service.py', 'hub_mcp/transport.py', 'compose.mcp.yaml', 'tests/test_api_docs.py', 'examples/cpp/hub.cpp', 'tools/test-mcp-sdk.py', '.env.mcp.example', 'examples/python/hub.py', 'examples/README.md', 'examples/curl/hub.sh', 'examples/csharp/HubExample.csproj', 'docs/MCP.md'}
EXPECTED.add('tools/test-rest-examples.py')
EXPECTED -= {'hub_mcp/Dockerfile','compose.mcp.yaml','.env.mcp.example'}
EXPECTED |= {'server/mcp_integration.py','tools/deploy_mcp.py','tests/test_embedded_mcp.py'}
EXPECTED |= {'tools/mcp-tester.py','tests/test_release_readiness.py','tools/release-env.py','tests/test_release_env.py'}
EXPECTED |= {'server/ai_services.py','server/ai_schema.py','tests/test_ai_services.py','docs/AI-SERVICES.md'}
EXPECTED |= {'server/generator_registry.py','tests/test_generator_registry.py'}
EXPECTED |= {'server/transport.py','compose.ca.yaml','docs/TLS.md','docs/Caddyfile.example','tests/test_transport.py'}
OPTIONAL = {
    ('tests.test_idol', 'test_official_spz_parity'),
    ('tests.test_server', 'test_official_conversion[splat]'),
    ('tests.test_server', 'test_official_conversion[ply]'),
    ('tests.test_unisharp', 'test_official_encoder_roundtrip'),
}


def tree():
    entries = subprocess.check_output(['git', 'ls-files', '--stage', '-z']).decode().split('\0')
    actual = set()
    for entry in filter(None, entries):
        meta, name = entry.split('\t', 1)
        mode, _, stage = meta.split()
        if mode not in ('100644', '100755') or stage != '0' or Path(name).is_symlink():
            raise SystemExit(f'Unexpected source entry: {name}')
        actual.add(name)
    if actual != EXPECTED:
        raise SystemExit('Unexpected/missing tracked files: ' + repr(sorted(actual ^ EXPECTED)))
    print('Source allowlist: PASS')


def version():
    expected = '0.7.8-dev1'
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from server import __version__
    package = json.loads(Path('web-viewer/package.json').read_text())
    lock = json.loads(Path('web-viewer/package-lock.json').read_text())
    if any(v != expected for v in (__version__, package['version'], lock['version'], lock['packages']['']['version'])):
        raise SystemExit('Release version mismatch')
    for name in ('README.md', 'README.ja.md', 'RELEASE_NOTES.md', 'web-viewer/src/index.html'):
        if 'v' + expected not in Path(name).read_text():
            raise SystemExit(f'Release version missing: {name}')
    print('Release version consistency: PASS')


def encoder(allow_missing):
    if importlib.util.find_spec('spz') is None and allow_missing:
        print('Official SPZ encoder absent: development exception explicitly enabled')
        return
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from generators.idol.models import check_spz_revision
    check_spz_revision()
    print('Pinned official SPZ revision: PASS')


def tests(allow_missing, path=Path('test-logs/release-tests.xml')):
    cases = list(ET.parse(path).getroot().iter('testcase'))
    if len(cases) < 399 or any(c.find(x) is not None for c in cases for x in ('failure', 'error')):
        raise SystemExit('Release requires all 399+ cases collected, no failures/errors')
    skipped = {(c.get('classname'), c.get('name')) for c in cases if c.find('skipped') is not None}
    if skipped and (not allow_missing or importlib.util.find_spec('spz') is not None or skipped != OPTIONAL):
        raise SystemExit(f'Unexpected skipped tests: {sorted(skipped)}')
    print(f'Release tests: {len(cases)-len(skipped)} passed, {len(skipped)} explicitly deferred')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('check', choices=('tree', 'version', 'encoder', 'tests'))
    parser.add_argument('--allow-missing-spz', action='store_true')
    args = parser.parse_args()
    if args.check == 'tree':
        tree()
    elif args.check == 'version':
        version()
    elif args.check == 'encoder':
        encoder(args.allow_missing_spz)
    else:
        tests(args.allow_missing_spz)
