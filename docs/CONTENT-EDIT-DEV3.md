# Catalogue editing v0.3.0-dev3

Base: GaussianSplat-Server v0.2.0-preview1 (`77f0d57f7a2aea11fbaebc56297a4e4f2ec40540`), then dev1 and dev2. Developer reported successful dev2 operation, SPZ/GLB rendering and dev1 visual parity with DotNet. Three.js 0.188.0 remains unchanged.

## Build and run

Apply dev1, dev2 and dev3 in that order (or the combined mbox). Use Python 3.12/3.13, libzstd, Node.js for build and npm. From a fresh working tree:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
(cd web-viewer && npm install --ignore-scripts --no-audit --no-fund && npm test)
python web-viewer/install.py
bash tools/init-env.sh
set -a; . .env; set +a
make test PYTHON=python
make run PYTHON=python
```

Build again after updating the viewer. No Node.js or GPU is required on the catalogue server at runtime. For the usual Docker build, pre-install the viewer assets before building the image; the existing Dockerfile copies the server tree. Docker is not runtime-tested here. Back up the DB, contents and signing identity together while stopped before using an existing data directory. Test with a separate catalogue first. Do not roll back only the code after editing a catalogue: old servers cannot resolve the versioned internal thumbnail files; restore the pre-upgrade data backup if rolling back.

## UI

Connect with the admin key. Each model card has 閲覧 / 編集 / DL / 削除 (plus Camera if present). Edit the name, Scene/Object kind, description, tags or optional thumbnail. A successful move keeps the original UUID and model file, switches the list to the destination category, and resets search/page. Existing duplicate names are never deleted. New duplicates in a category are rejected, comparing trimmed NFC/case-folded names (e.g. ABC and abc conflict); the same name in Scene and Object is allowed. Editing an existing duplicate without changing its normalized name or category is allowed; moving or renaming to an occupied name fails. Legacy duplicates can be resolved one at a time. Names with control characters are rejected for new records/edits.

For a generated result, uniqueness is enforced at final publication (no name reservation at job admission); a duplicate fails the job with `duplicate_content_name`. Completed job history retains the UUID and reports the current catalogue kind; if deleted, it reports the historical generated kind.

In the Viewer, PNG撮影 still downloads a PNG. サムネイルに登録 captures the current camera and animation frame, downsizes to at most 512 pixels, and requests confirmation in the parent window. The parent submits using its existing Bearer-authenticated API; no API key is sent to the iframe. The button is hidden for anonymous browsing. The server revalidates/normalizes all uploaded thumbnails using its existing Pillow helper. Direct PNG/JPEG upload and thumbnail removal are also supported via 編集. Verify the rendered capture is not blank on both WebGPU and WebGL2: canvas readback and actual GPU operation are not tested in this environment.

## API addition

`POST /v1/{kind}/{id}/edit` — admin Bearer key, multipart (or URL-encoded for metadata only), bounded by existing BodyLimit. `{kind}` is the *current* plural collection (scenes/objects); UUID is unchanged. Fields:

| Field | Meaning |
|---|---|
| revision | Current positive manifest revision, required; stale revision => 409 |
| target_kind | scene or object, required |
| name | nonblank, max 200 characters, required |
| description | max 2000; defaults to empty |
| tags | comma-separated max 500 characters; up to 32 nonempty tags |
| thumbnail | optional PNG/JPEG, max 8 MiB; mutually exclusive with remove_thumbnail |
| remove_thumbnail | optional boolean (default false) |

Returns the existing envelope schema (`manifest`, `signature`), 200. A no-op returns the previous envelope unchanged. Real changes increment revision, add `updated_at`, and re-sign with the same ES256 key if enabled. A signed record cannot be edited with signing disabled. Content digest, count, creation time, format and animation data are preserved. Old category endpoints return 404 after a move. Refresh catalogue clients; cached copies remain local until explicitly refreshed. No schema migration, no model reconversion, no automatic deletion of legacy duplicates.

SPZ Scene camera bytes are retained on disk when moving to Object, but camera descriptor/count are removed and the Object camera endpoint returns 404. Moving back to Scene restores a valid retained sidecar using the original filename and revalidation. GLB can be moved both ways without camera sidecar.

## Storage and signing

DotNet v0.2.2 validates fixed wire filenames, including `thumbnail.png`. Do not change them. New normalized PNG bytes are stored under `thumbnail-<sha256>.png` *internally*; the descriptor and download header remain `thumbnail.png`. Publish the new file before the SQLite metadata commit; never overwrite the bytes referenced by a different digest. File and directory are fsynced before commit. The old manifest still points to valid bytes if the DB update fails. After successful commit, unreferenced previous hashed thumbnails are removed best-effort; the legacy fixed-name file is retained. A crash/failure can leave an unreferenced hashed file (not publicly addressable); no destructive orphan cleanup is performed automatically. If the referenced hashed file is absent, only a matching legacy fixed-name hash may be used; otherwise return 503. A client fetching an old manifest followed by a new thumbnail may see hash mismatch and must refresh. No changes to the manifest schema identifier, auth rules, CSP or geometry verification.

## Verification and limits

- Node tests: 27 pass (23 existing format/asset/signature cases + 4 new edit request/error cases).
- Python: 14 pass in a reconstructed local catalogue test harness (10 new edit/API cases + 4 existing viewer/static cases). Actual base main.py was reconstructed from the specified GitHub tag and its original blob SHA-1 matched; dev2 changes were applied. The other required core modules and existing test helpers were transcribed from the tag; job installation was stubbed in the local harness. Real SPZ Zstandard decoding, GLB parsing, SQLite, thumbnail normalization, SHA-256 and ES256 were exercised. This is **not** a complete checkout or full upstream test run.
- Standalone dev1 HTTP regression: 4 pass.
- New CPU mock job regression `tests/test_content_edit_jobs.py` is included for execution on the full repository; not run locally. Run `make test PYTHON=python` on the actual clone (includes existing Idol/UniSHARP CPU/mock tests). Actual GPU inference remains excluded.
- Browser real GPU, iframe capture, browser DOM interaction, Docker, Quest and complete repository regressions are not yet verified for dev3. GitHub direct clone/network and npm dependency fetch are unavailable in this environment; no changes pushed.

Manual test: upload both art GLBs, reject duplicate name within Object, allow same name in Scene, move Scene→Object and back with sidecar, change metadata, save captured thumbnail and see the new image in catalogue, open the model again, test both render backends, check API auth with a wrong key, check existing Quest/Linux client after moving the model, check CPU Mock publication and that old entries are retained.
