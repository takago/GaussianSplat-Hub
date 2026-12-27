import base64
import hashlib
from fastapi import FastAPI
from fastapi.testclient import TestClient
from server.web_viewer import install_web_viewer


def client(dist):
    app = FastAPI()
    install_web_viewer(app, dist)
    return TestClient(app)


def fixture(dist):
    vendor = dist / 'vendor/three/build'
    vendor.mkdir(parents=True)
    (vendor / 'three.webgpu.js').write_text('export {};')
    (dist / 'main.js').write_text('export {};')
    (dist / 'index.html').write_text('<script type="importmap">{"imports":{}}</script>')


def test_unbuilt(tmp_path):
    c = client(tmp_path / 'missing')
    assert c.get('/viewer/available').json() == {'available': False}
    assert c.get('/viewer/').status_code == 503
    assert c.get('/viewer/main.js').status_code == 404
    assert c.get('/viewer/catalog.js').status_code == 200


def test_static_csp(tmp_path):
    fixture(tmp_path)
    c = client(tmp_path)
    assert c.get('/viewer/available').json() == {'available': True}
    r = c.get('/viewer/')
    assert r.status_code == 200
    csp = r.headers['Content-Security-Policy']
    digest = base64.b64encode(hashlib.sha256(b'{"imports":{}}').digest()).decode()
    assert 'sha256-'+digest in csp
    assert "connect-src 'none'" in csp
    assert "frame-ancestors 'self'" in csp
    assert "'unsafe-eval'" not in csp
    assert r.headers['X-Content-Type-Options'] == 'nosniff'
    assert c.get('/viewer/main.js').headers['Content-Type'].startswith('text/javascript')


def test_no_traversal(tmp_path):
    dist = tmp_path / 'dist'
    fixture(dist)
    outside = tmp_path / 'secret.js'
    outside.write_text('secret')
    (dist / 'escape.js').symlink_to(outside)
    (dist / 'private.pem').write_text('secret')
    c = client(dist)
    for path in ('escape.js', '%2e%2e/secret.js', 'private.pem', 'missing.js', 'vendor/three/build/'):
        assert c.get('/viewer/'+path).status_code == 404


def test_bad_build(tmp_path):
    fixture(tmp_path)
    (tmp_path / 'index.html').write_text('no map')
    assert client(tmp_path).get('/viewer/').status_code == 503
