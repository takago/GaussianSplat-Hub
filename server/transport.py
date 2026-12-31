"""System CA trust for outbound HTTPS; inbound TLS belongs to a reverse proxy."""
import os
import ssl


def trusted_context():
    # Explicit bundle errors fail closed; otherwise use the platform OpenSSL store.
    cafile = os.environ.get('SSL_CERT_FILE') or None
    return ssl.create_default_context(cafile=cafile) if cafile else ssl.create_default_context()
