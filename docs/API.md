# API v1

OpenAPI 3.1 is available from `/openapi.json` (interactive `/docs`). v0.6.0-dev2 adds stable operation IDs, tags, response schemas and error documentation without changing the runtime request/response contract. See [language examples](../examples/README.md) and [MCP](MCP.md). OpenAPI is a documentation layer, not a new response validator. For text-only jobs, either `application/x-www-form-urlencoded` or `multipart/form-data` works; image jobs must use multipart. Refresh/cancel POSTs require a body with Content-Length; send `{}` as JSON.

Bearer authentication for all content routes by default. `/health` and the management HTML are public. With `GS_PUBLIC_READ=1`, content GET routes under `/v1` can be anonymous (generation and service management always require administrator authentication), while upload/delete always need the API key. Errors use HTTP status codes with a `detail` field. Clients must handle 401, 404, 413, 415, 422, 503 and transport errors.

| Method | Path | Meaning |
|---|---|---|
| GET | /health | Liveness |
| GET | /v1/info | Version, signature status, converter availability |
| GET | /v1/signing-key | ES256 public key PEM and SHA-256 SPKI fingerprint; 404 if no key available |
| GET | /v1/scenes or /v1/objects | `q` literal name substring (ASCII case-insensitive), `limit` 1–200, `offset` |
| POST | /v1/scenes or /v1/objects | multipart `model`, `name`, optional `description`, `tags` comma separated, `source_coordinates=RDF`, `camera`, `thumbnail` |
| GET | /v1/scenes/{id} or /v1/objects/{id} | Manifest and optional JWS |
| GET | /v1/{collection}/{id}/content | SPZ or GLB bytes |
| GET | /v1/{collection}/{id}/camera | optional INRIA camera JSON |
| GET | /v1/{collection}/{id}/thumbnail | optional PNG |
| POST | /v1/{collection}/{id}/edit | Authenticated multipart metadata/category/thumbnail edit |
| DELETE | /v1/{collection}/{id} | Delete catalogue and payload |

Collection must be `scenes` or `objects`, ID is a UUID. Listing response `{items: [envelope,...], total, limit, offset}`. Upload returns 201. Uploads require Content-Length (not chunked) and a bounded multipart request; maximum body 272 MiB, model 256 MiB. Single active import; busy returns 503. All content downloads have Content-Length, SHA-256 ETag and attachment filenames. Byte-range/resume and conditional GET are not implemented. Names are display text, never storage paths. Assets have deterministic server filenames. Initial revision is 1. Metadata edits increment the revision and re-sign the manifest; geometry and UUID stay unchanged. Replacing geometry creates a new UUID. The old category endpoint returns 404 after a move.

Envelope shape:

```json
{
  "manifest": {
    "schema": "gaussiansplat.manifest.v1",
    "id": "example-uuid",
    "kind": "scene",
    "revision": 1,
    "name": "Train",
    "format": "spz",
    "coordinate_system": "RDF",
    "stored_coordinate_system": "RUB",
    "animated": false,
    "gaussian_count": 1026508,
    "files": {"content": {"filename": "model.spz", "bytes": 16689160, "sha256": "<64 lowercase hex characters>", "media_type": "application/octet-stream"}}
  },
  "signature": "<JWS compact serialization or null>"
}
```

Illustrative subset, not actual signed data. Full manifest also includes source format, description, tags, created_at, Viewer baseline, SH degree, optional camera/thumbnail info and animation metadata. Source SPZ is RUB, Viewer output RDF; GLB uses its native glTF frame. Asset roles are authoritative, not the original input filenames. Client should derive endpoints from the requested base URL, kind and UUID, not follow arbitrary URLs or redirects. When downloading a Scene, save the matching camera beside the model as `model.cameras.json`. Cache by server identity + UUID/revision + digest, in a separate directory per asset set. Verify manifest identity, signatures and hashes before atomic cache promotion.

The edit endpoint accepts `revision`, `target_kind` (scene/object), `name`, `description`, `tags`, optional `thumbnail` or `remove_thumbnail` (not both). Stale revisions and newly duplicate names return 409. Old duplicates remain. A scene camera is hidden when moved to Object and restored on moving back. Thumbnail wire filename stays `thumbnail.png`; internal storage is content-addressed. A signed record cannot be silently downgraded while signing is disabled.

The management HTML uses the same API. The browser Viewer checks hashes and signatures when Web Crypto is available; a key obtained from the same server is not independent trust verification. Use trusted HTTPS and independently verified keys with the CLI or DotNet Viewer.

## Optional generation (preview1)

Existing image jobs and the signed manifest schema remain compatible. All new endpoints require the content server administrator key, even in public-read mode.

| Method | Path | Purpose |
|---|---|---|
| GET | /v1/services | Registered service metadata (never returns API keys) |
| POST | /v1/services/discover | Probe a trusted origin using `url`, `api_key`, `allow_http`; return allowlisted model descriptors only (no persistence) |
| POST | /v1/services | Register JSON `name`, `url` (HTTP(S) origin), `api_key`, optional legacy `model`, optional `allow_http`, `accept_noncommercial` |
| POST | /v1/services/{id}/test | Authenticated capability and connectivity test |
| DELETE | /v1/services/{id} | Remove registration; does not stop the remote service; reject active jobs |
| GET | /v1/generators | Flattened advertised model choices, `enabled`, `items`; same service ID may appear with multiple model IDs |
| POST | /v1/jobs | `name`, `service_id`, `model` (required for automatic services) and image/model parameters or allowlisted GaussianArt free/circle fields; 202 |
| GET | /v1/jobs | Job list (`limit`, `offset`) |
| GET | /v1/jobs/{id} | Job state/result; result UUID equals local job UUID |
| POST | /v1/jobs/{id}/cancel | Cancel local publication and request remote cancellation |
| DELETE | /v1/jobs/{id} | Remove terminal history/input after remote cleanup; published model is retained |

Edit idle registrations using `POST /v1/services/{id}/settings`; connection-affecting settings invalidate the previous snapshot. Generator registration and discovery accept `verify_tls` (default `true`), and settings edits preserve it when omitted. The public service/choice records include `verify_tls`. Disabling verification on an existing service requires re-entering its API key. Connection status is a recent observed result, not proof of GPU or model readiness. `unknown` when no observation within 60 seconds. Input parameters are documented in [GENERATOR-API.md](GENERATOR-API.md). For legacy client-issued IDs the local UUID is forwarded as `job_id`. For `job_id_policy: server` text services the local UUID becomes `Idempotency-Key`, and the returned remote UUID is stored separately. Completed outputs are published under `/v1/scenes/{id}` or `/v1/objects/{id}`. The content server validates descriptors, bytes, SHA-256, format, and applicable count/SH/camera constraints before signing. There is no inbound `/internal/worker/` API anymore. See [GENERATORS.md](GENERATORS.md) for migration and deployment.

GaussianArt v0.1.6 free and circle models publish SPZ or animated GLB to Objects; see [integration](V040-DEV2.md). Service discovery adds `available` and validated `parameters` without changing catalogue manifests. Explicit legacy image registrations preserve their existing queue semantics; automatic registrations and text submissions recheck stale or unknown capability information at admission. The dispatcher independently verifies current capabilities and remote job ID policy before remote submission. `/v1/services` returns one row per automatic registration with `models`; `/v1/generators` flattens persisted, last-known valid choices, including offline and unknown services. See the v0.7.2 discovery contract below. Legacy explicit per-model rows remain readable and can be consolidated with a single automatic registration at the same origin/key while idle. Text submissions reject unknown, duplicate or model-inapplicable fields. Prompt and inscriptions stay in authenticated job history, not the public manifest; artworks may reveal them.

## External AI and text-to-3DGS (v0.7.0)

See [AI service configuration and new form fields](AI-SERVICES.md#rest-and-mcp). The existing `/v1/jobs` accepts `source_prompt` instead of `image` for image generators; `refine_prompt` is optional: omitted means refine if the Hub LLM role is assigned, `true` requires an assigned LLM, and `false` bypasses it. The previous wire contracts remain supported.

### v0.7.2 discovery and name admission

- `available` is a selectable, permitted model (not a live readiness guarantee). For legacy explicit image registrations it is true before first discovery, preserving offline queue compatibility. Confirmed missing explicit models are unavailable. `enabled` is true when generator items exist (including legacy explicit unavailable rows).
- `connection` is `online`, `offline`, `error` or `unknown`; `online` reflects a successful observation no older than 60 seconds. On restart the previous observation is historical until refreshed. `last_checked_at` and `last_discovered_at` are Unix seconds or null; `model_info_stale` marks unverified/older (>300 seconds) data. `last_error` contains a redacted diagnostic code or null, not upstream response text. `registered` is true for listed registrations.
- Normal list calls are database reads; a Hub lifecycle worker automatically refreshes discovery at startup and on expiry, with 10-second failure backoff. A first upgrade needs a successful discovery because v0.7.1 stored no dynamic snapshot. The existing `/test` endpoint is optional diagnostics and explicitly refreshes; concurrent probes share results. A successful empty discovery removes old choices; transport/auth/protocol failure retains them. URL/key/HTTP/license changes invalidate the old snapshot.
- `POST /v1/jobs` returns 409 `Duplicate content name` if the normalized target name is occupied by a catalogue item or active generation of the same kind. Manual upload/edit also respect reservations. API names are not suffixed; WebUI optionally adds a local timestamp (default on). Automatic/text admission can return 502 with a redacted connection failure or 422 for an unadvertised model. Never blindly retry ambiguous job submissions.
- Existing response fields, IDs, routes and job status remain. `available` no longer tracks freshness for automatically discovered models; use `connection` for that. DotNet v0.2.6 may continue to probe and require `online` before submitting.

## TLS and optional signatures (v0.7.3)

`/v1/info.signing` describes new registrations; `kid` may still be present for previously signed content. New unsigned content has `signature: null`; signatures are not stripped from existing envelopes. Always check length, SHA-256 and supported structure. See [TLS](TLS.md).
