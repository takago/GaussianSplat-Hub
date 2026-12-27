import base64
import hashlib
import importlib.util
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('preview_serve', ROOT / 'serve.py')
serve = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serve)

class TestStatic(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dist = Path(self.tmp.name) / 'dist'
        self.dist.mkdir()
        self.map = '{"imports":{}}'
        (self.dist / 'index.html').write_text('<script type="importmap">'+self.map+'</script>')
        (self.dist / 'main.js').write_text('export {};')
        self.outside = Path(self.tmp.name) / 'secret.txt'
        self.outside.write_text('not served')
        (self.dist / 'symlink.txt').symlink_to(self.outside)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), serve.make_handler(self.dist))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.tmp.cleanup()
    def req(self,path,headers=None):
        c=HTTPConnection('127.0.0.1',self.server.server_port,timeout=2)
        try:
            c.request('GET',path,headers=headers or {});r=c.getresponse();return r.status,{k.lower():v for k,v in r.getheaders()},r.read()
        finally:c.close()
    def test_headers(self):
        code,h,_=self.req('/');self.assertEqual(code,200)
        digest=base64.b64encode(hashlib.sha256(self.map.encode()).digest()).decode()
        self.assertIn('sha256-'+digest,h['content-security-policy']);self.assertIn("connect-src 'none'",h['content-security-policy']);self.assertNotIn("'unsafe-eval'",h['content-security-policy']);self.assertEqual(h['x-content-type-options'],'nosniff')
    def test_js(self):
        code,h,_=self.req('/main.js');self.assertEqual(code,200);self.assertEqual(h['content-type'],'text/javascript')
    def test_rebinding(self):self.assertEqual(self.req('/',{'Host':'evil.example'})[0],403)
    def test_traversal(self):
        for p in ['/../secret.txt','/%2e%2e/secret.txt','/symlink.txt','/missing']:
            self.assertEqual(self.req(p)[0],404)

if __name__=='__main__':unittest.main()
