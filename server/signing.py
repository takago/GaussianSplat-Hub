"""JWS compact serialization (RFC 7515 / ES256). Sign immutable manifest bytes."""
import base64, hashlib, json, os
from pathlib import Path
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec,utils

def b64(b):return base64.urlsafe_b64encode(b).rstrip(b'=').decode('ascii')
def unb64(s):return base64.urlsafe_b64decode(s+'='*(-len(s)%4))
def json_bytes(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')

class Signer:
    def __init__(self,path:Path,enabled=True,*,retain_public=False):
        self.key=None;self.kid=None;self.pem=None
        if not enabled and not (retain_public and path.exists()):return
        if not path.exists():
            key=ec.generate_private_key(ec.SECP256R1());data=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())
            # exclusive creation: do not silently replace an existing signing identity
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        if path.stat().st_mode&0o077:raise RuntimeError('Signing key must have mode 0600 or stricter')
        self.key=serialization.load_pem_private_key(path.read_bytes(),password=None)
        if not isinstance(self.key,ec.EllipticCurvePrivateKey) or not isinstance(self.key.curve,ec.SECP256R1):raise RuntimeError('Expected P-256 private key')
        pub=self.key.public_key();der=pub.public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
        self.kid=hashlib.sha256(der).hexdigest();self.pem=pub.public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo).decode('ascii')
        if not enabled:self.key=None
    def sign(self,manifest):
        if self.key is None:return None
        header=b64(json_bytes({'alg':'ES256','kid':self.kid,'typ':'JWS'}));payload=b64(json_bytes(manifest));message=f'{header}.{payload}'
        r,s=utils.decode_dss_signature(self.key.sign(message.encode('ascii'),ec.ECDSA(hashes.SHA256())))
        return message+'.'+b64(r.to_bytes(32,'big')+s.to_bytes(32,'big'))
