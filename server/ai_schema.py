"""Additive AI schema migration; stdlib only, also used by the update verifier.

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


def normalized_db_hash(c):
    # Backup API takes a consistent snapshot including WAL, without writing the
    # source. Upgrade only the copy; old job rows acquire NULL new fields.
    with closing(sqlite3.connect(':memory:')) as snapshot:
        c.backup(snapshot)
        upgrade(snapshot)
        h=hashlib.sha256()
        for line in snapshot.iterdump():
            h.update(line.encode('utf-8')+b'\n')
        return h.hexdigest()
