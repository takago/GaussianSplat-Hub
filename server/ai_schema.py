"""Additive AI and generator registry schema migration; stdlib only, also used by the update verifier.

Fingerprint a normalized *copy* of an old catalogue, not the live database.
This accepts precisely these known additions, not arbitrary schema/data drift.
"""
import hashlib
import json
import sqlite3
from contextlib import closing

AI_COLUMNS=('ai_state','ai_service_id','ai_llm_id','source_prompt','image_prompt')


def upgrade(c):
    cols={r[1] for r in c.execute('PRAGMA table_info(jobs)')}
    if not cols:raise ValueError('Missing jobs table')
    for name in AI_COLUMNS:
        if name not in cols:c.execute(f'ALTER TABLE jobs ADD COLUMN {name} TEXT')
    c.execute('''CREATE TABLE IF NOT EXISTS ai_services (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, base_url TEXT NOT NULL,
      model TEXT NOT NULL, api_key TEXT NOT NULL, allow_http INTEGER NOT NULL,
      timeout_seconds INTEGER NOT NULL, size TEXT NOT NULL, response_format TEXT NOT NULL)''')
    if 'reasoning_effort' not in {r[1] for r in c.execute('PRAGMA table_info(ai_services)')}:
        c.execute("ALTER TABLE ai_services ADD COLUMN reasoning_effort TEXT NOT NULL DEFAULT 'auto'")
    if 'verify_tls' not in {r[1] for r in c.execute('PRAGMA table_info(ai_services)')}:
        c.execute('ALTER TABLE ai_services ADD COLUMN verify_tls INTEGER NOT NULL DEFAULT 1')
    c.execute('CREATE TABLE IF NOT EXISTS ai_roles (role TEXT PRIMARY KEY, service_id TEXT NOT NULL)')
    c.commit()


def upgrade_generator_registry(c):
    cols = {r[1] for r in c.execute('PRAGMA table_info(generation_services)')}
    if not cols:return
    if 'config_revision' not in cols:
        c.execute('ALTER TABLE generation_services ADD COLUMN config_revision INTEGER NOT NULL DEFAULT 0')
    if 'verify_tls' not in cols:
        c.execute('ALTER TABLE generation_services ADD COLUMN verify_tls INTEGER NOT NULL DEFAULT 1')
    c.execute('''CREATE TABLE IF NOT EXISTS generation_service_registry (
        service_id TEXT PRIMARY KEY, config_revision INTEGER NOT NULL,
        models_json TEXT, discovered_at REAL, connection TEXT NOT NULL,
        checked_at REAL NOT NULL, last_error TEXT)''')


def remove_legacy_signature_column(c):
    if 'jws' not in {r[1] for r in c.execute('PRAGMA table_info(contents)')}:
        return
    if c.execute('SELECT 1 FROM contents WHERE jws IS NOT NULL LIMIT 1').fetchone():
        raise RuntimeError('Legacy signed catalogue: back up and remove old signatures with v0.7.8 before upgrading')
    c.execute('ALTER TABLE contents DROP COLUMN jws')


def normalized_db_hash(c, *, ignore_generator_registry=False, normalize_unsigned_legacy=False):
    # Backup API takes a consistent snapshot including WAL, without writing the
    # source. Upgrade only the copy; old job rows acquire NULL new fields.
    if c.in_transaction:
        raise ValueError("Catalogue fingerprint requires a connection without an active transaction")
    with closing(sqlite3.connect(':memory:')) as snapshot:
        c.backup(snapshot)
        if normalize_unsigned_legacy:
            remove_legacy_signature_column(snapshot)
        upgrade(snapshot)
        upgrade_generator_registry(snapshot)
        if ignore_generator_registry:
            # Maintenance verifies authoritative data, not mutable observations.
            if snapshot.execute("SELECT 1 FROM sqlite_master WHERE name='generation_service_registry'").fetchone():
                snapshot.execute('DELETE FROM generation_service_registry')
        h=hashlib.sha256()
        for line in snapshot.iterdump():
            h.update(line.encode('utf-8')+b'\n')
        return h.hexdigest()
