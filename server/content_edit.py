"""Catalogue metadata revisions; immutable geometry, stable wire filenames."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unicodedata
import uuid

from fastapi import Depends, File, Form, HTTPException, UploadFile
from PIL import Image
from .formats import inspect_camera, FormatError

DUPLICATE_NAME = 'Duplicate content name'


def name_key(name):
    return unicodedata.normalize('NFC', name.strip().casefold())


def validate_name(name):
    name = name.strip()
    if not 1 <= len(name) <= 200 or any(unicodedata.category(c) == 'Cc' for c in name):
        raise HTTPException(422, 'Invalid content name')
    return name


def generated_name(model, name):
    from .generator_protocol import MOCKS
    return ('[MOCK] '+name)[:200] if model in MOCKS else name


def ensure_unique(c, kind, name, except_id=None):
    """Call inside the catalogue write transaction. Grandfather old duplicates."""
    key = name_key(name)
    for row in c.execute('SELECT id,name FROM contents WHERE kind=?', (kind,)):
        if row['id'] != except_id and name_key(row['name']) == key:
            raise HTTPException(409, DUPLICATE_NAME)
    from .generator_protocol import CATALOG_MODELS
    for row in c.execute("SELECT id,generator,name FROM jobs WHERE status IN ('queued','running')"):
        if row['id']!=except_id and CATALOG_MODELS.get(row['generator'])==kind[:-1] and name_key(generated_name(row['generator'],row['name']))==key:
            raise HTTPException(409, DUPLICATE_NAME)


def thumbnail_path(folder, desc):
    # DotNet v0.2.2 requires the manifest filename to remain thumbnail.png.
    # Versioned *internal* files avoid a DB/filesystem two-phase overwrite.
    digest = desc['sha256']
    if len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
        raise HTTPException(503, 'Invalid stored thumbnail descriptor')
    return folder / ('thumbnail-' + digest + '.png')


def asset_path(folder, role, desc):
    if role != 'thumbnail':
        return folder / desc['filename']
    versioned = thumbnail_path(folder, desc)
    if versioned.is_file():
        return versioned
    # Old installations use the fixed name. Never silently serve a different
    # revision if the versioned file is missing.
    legacy = folder / 'thumbnail.png'
    if legacy.is_file() and legacy.stat().st_size == desc['bytes']:
        with legacy.open('rb') as f:
            if hashlib.file_digest(f, 'sha256').hexdigest() == desc['sha256']:
                return legacy
    raise HTTPException(503, 'Stored thumbnail unavailable')


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def install_content_edit(app, *, connect, authorize, row_for, lock, stage, store,
                         signer, describe, thumbnail_upload):
    @app.post('/v1/{kind}/{id}/edit', dependencies=[Depends(authorize)])
    def edit(kind: str, id: uuid.UUID,
             revision: int = Form(..., ge=1, le=2147483647),
             target_kind: str = Form(...), name: str = Form(..., max_length=200),
             description: str = Form('', max_length=2000), tags: str = Form('', max_length=500),
             thumbnail: UploadFile | None = File(None), remove_thumbnail: bool = Form(False)):
        name = validate_name(name)
        if target_kind not in ('scene', 'object'):
            raise HTTPException(422, 'Invalid target kind')
        if thumbnail is not None and remove_thumbnail:
            raise HTTPException(422, 'Choose replacement or removal, not both')
        target = target_kind + 's'
        folder = store / str(id)
        try:
            with tempfile.TemporaryDirectory(dir=stage, prefix='edit-') as tmp:
                work = Path(tmp)
                if thumbnail is not None:
                    thumbnail_upload(thumbnail, work)
                with lock, closing(connect()) as c:
                    c.execute('BEGIN IMMEDIATE')
                    row = row_for(c, kind, id)
                    old = json.loads(row['manifest'])
                    if revision != old['revision']:
                        raise HTTPException(409, 'Content revision changed; refresh and retry')
                    # Old duplicate groups remain editable without forcing a rename,
                    # but no new duplicate may be introduced by a rename or move.
                    if target != row['kind'] or name_key(name) != name_key(row['name']):
                        ensure_unique(c, target, name, str(id))
                    m = json.loads(row['manifest'])
                    m.update(kind=target_kind, name=name, description=description,
                             tags=[t.strip() for t in tags.split(',') if t.strip()][:32])
                    if target_kind == 'object':
                        m['files'].pop('camera', None)
                        m.pop('camera_count', None)
                    elif old['kind'] == 'object' and m['format'] == 'spz':
                        camera = folder / 'model.cameras.json'
                        if camera.is_file():
                            m['camera_count'] = inspect_camera(camera)
                            m['files']['camera'] = describe(camera, 'application/json')
                    if thumbnail is not None:
                        m['files']['thumbnail'] = describe(work / 'thumbnail.png', 'image/png')
                    elif remove_thumbnail:
                        m['files'].pop('thumbnail', None)
                    if m == old:
                        return {'manifest': old, 'signature': row['jws']}
                    if revision == 2147483647:
                        raise HTTPException(409, 'Content revision limit reached')
                    # Refuse to silently downgrade a signed record when the server
                    # is temporarily running with signing disabled.
                    if row['jws'] is not None and signer.key is None:
                        raise HTTPException(409, 'Enable signing before editing signed content')
                    m['revision'] = revision + 1
                    m['updated_at'] = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
                    sig = signer.sign(m)
                    if thumbnail is not None:
                        src = work / 'thumbnail.png'
                        dst = thumbnail_path(folder, m['files']['thumbnail'])
                        with src.open('rb') as f:
                            os.fsync(f.fileno())
                        os.replace(src, dst)
                        sync_dir(folder)
                    # A failed/crashed edit may leave an unreferenced thumbnail,
                    # but the old manifest and payload are never overwritten.
                    c.execute('UPDATE contents SET kind=?,name=?,manifest=?,jws=? WHERE id=?',
                              (target, name, json.dumps(m, ensure_ascii=False, allow_nan=False), sig, str(id)))
                    c.commit()
                    # Prune only old internal blobs after commit. Legacy fixed-name
                    # thumbnails are retained; already-open downloads remain valid.
                    previous = old['files'].get('thumbnail')
                    if previous and previous != m['files'].get('thumbnail'):
                        try:
                            thumbnail_path(folder, previous).unlink(missing_ok=True)
                        except (OSError, HTTPException):
                            pass
                    return {'manifest': m, 'signature': sig}
        except (FormatError, ValueError, KeyError, TypeError, IndexError, OverflowError,
                Image.DecompressionBombError, Image.DecompressionBombWarning) as e:
            raise HTTPException(422, 'Invalid edit asset: ' + str(e)[:160]) from None
