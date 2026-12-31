"""Durable validated discovery snapshots, independent of connection freshness.

The Hub runs one process. Striped locks bound memory and serialize probes; SQL
transactions never span network calls. A settings revision rejects late probes.
"""
from contextlib import closing
import json
import threading
import time
import httpx
from .generator_client import ProtocolError, ModelUnavailable, TLSConfigError, connection_error
from .generator_protocol import model_info

HEALTH_TTL = 60
DISCOVERY_TTL = 300
RETRY_DELAY = 10


def invalidate(c, service_id):
    c.execute('DELETE FROM generation_service_registry WHERE service_id=?', (service_id,))


class Registry:
    def __init__(self, connect, client, allowed_models):
        self.connect = connect
        self.client = client
        self.allowed_models = allowed_models
        self.locks = [threading.RLock() for _ in range(32)]
        self.started = time.time()

    def lock(self, s):
        return self.locks[hash(s['id']) % len(self.locks)]

    def read(self, s):
        with closing(self.connect()) as c:
            r = c.execute('SELECT * FROM generation_service_registry WHERE service_id=? AND config_revision=?',
                          (s['id'], s['config_revision'])).fetchone()
        models = json.loads(r['models_json']) if r and r['models_json'] is not None else None
        if models is not None:
            models = self.allowed_models(s, models)
        checked = r['checked_at'] if r else None
        discovered = r['discovered_at'] if r else None
        status = r['connection'] if r else 'unknown'
        now = time.time()
        if checked is None or checked < self.started or not 0 <= now-checked <= HEALTH_TTL:
            status = 'unknown'
        stale = discovered is None or not 0 <= now-discovered <= DISCOVERY_TTL or status != 'online'
        return models, dict(connection=status, online=status=='online', last_checked_at=checked,
                            last_discovered_at=discovered, model_info_stale=stale,
                            last_error=r['last_error'] if r else None)

    def record(self, s, status, *, models=None, error=None, checked=None):
        now = time.time() if checked is None else checked
        with closing(self.connect()) as c:
            c.execute('BEGIN IMMEDIATE')
            current = c.execute('SELECT config_revision FROM generation_services WHERE id=?', (s['id'],)).fetchone()
            if current is None or current[0] != s['config_revision']:
                return False
            c.execute('''INSERT INTO generation_service_registry
                (service_id,config_revision,models_json,discovered_at,connection,checked_at,last_error)
                VALUES (?,?,?,?,?,?,?) ON CONFLICT(service_id) DO UPDATE SET
                config_revision=excluded.config_revision,
                models_json=COALESCE(excluded.models_json, generation_service_registry.models_json),
                discovered_at=COALESCE(excluded.discovered_at, generation_service_registry.discovered_at),
                connection=excluded.connection,checked_at=excluded.checked_at,last_error=excluded.last_error''',
                (s['id'],s['config_revision'],json.dumps(models,allow_nan=False) if models is not None else None,
                 now if models is not None else None,status,now,error))
            c.commit()
            return True

    def due(self, s, *, admission=False):
        models, state = self.read(s)
        checked = state['last_checked_at']
        if checked is not None and checked >= self.started and state['connection'] in ('offline','error'):
            if 0 <= time.time()-checked < RETRY_DELAY:
                return False
        return state['model_info_stale'] or (admission and state['connection']!='online')

    def discover(self, s, remote):
        if s['model']=='*':
            return self.allowed_models(s, remote.discover())
        try:
            schema = remote.probe(s['model'])
        except ModelUnavailable:
            return {}
        desc = model_info(s['model'])
        if schema is not None:
            desc['parameters'] = schema
        return self.allowed_models(s, {s['model']:desc})

    def refresh(self, s, *, force=False):
        requested = time.time()
        with self.lock(s):
            # Requests that overlapped a completed probe reuse its result.
            _, state = self.read(s)
            checked = state['last_checked_at']
            if checked is not None and checked >= requested:
                return self.read(s)
            if not force and not self.due(s):
                return self.read(s)
            with closing(self.connect()) as c:
                current = c.execute('SELECT config_revision FROM generation_services WHERE id=?',(s['id'],)).fetchone()
            if current is None or current[0]!=s['config_revision']:
                return self.read(s)
            try:
                with self.client(s) as remote:
                    models = self.discover(s, remote)
                self.record(s,'online',models=models)
            except httpx.HTTPStatusError as e:
                self.record(s,'error',error='generator_http_'+str(e.response.status_code))
            except httpx.HTTPError as e:
                status,error=connection_error(e);self.record(s,status,error=error)
            except TLSConfigError:
                self.record(s,'error',error='generator_tls_trust_failed')
            except (ProtocolError,ValueError):
                self.record(s,'error',error='incompatible_generator_api')
            return self.read(s)
