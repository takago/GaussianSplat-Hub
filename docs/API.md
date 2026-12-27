# API v1

Bearer authentication for all content routes by default. `/health` and the management HTML are public. With `GS_PUBLIC_READ=1`, content GET routes under `/v1` can be anonymous (generation and service management always require administrator authentication), while upload/delete always need the API key. Errors use HTTP status codes with a `detail` field. Clients must handle 401, 404, 413, 415, 422, 503 and transport errors.

| Method | Path | Meaning |
|---|---|---|
| GET | /health | Liveness |
| GET | /v1/info | Version, signature status, converter availability |
| GET | /v1/signing-key | ES256 public key PEM and SHA-256 SPKI fingerprint |
| GET | /v1/scenes or /v1/objects | `q` literal name substring (ASCII case-insensitive), `limit` 1–200, `offset` |
| POST | /v1/scenes or /v1/objects | multipart `model`, `name`, optional `description`, `tags` comma separated, `source_coordinates=RDF`, `camera`, `thumbnail` |
| GET | /v1/scenes/{id} or /v1/objects/{id} | Manifest and optional JWS |
| GET | /v1/{collection}/{id}/content | SPZ or GLB bytes |
| GET | /v1/{collection}/{id}/camera | optional INRIA camera JSON |
| GET | /v1/{collection}/{id}/thumbnail | optional PNG |
| DELETE | /v1/{collection}/{id} | Delete catalogue and payload |

Collection must be `scenes` or `objects`, ID is a UUID. Listing response `{items: [envelope,...], total, limit, offset}`. Upload returns 201. Uploads require Content-Length (not chunked) and a bounded multipart request; maximum body 272 MiB, model 256 MiB. Single active import; busy returns 503. All content downloads have Content-Length, SHA-256 ETag and attachment filenames. Byte-range/resume and conditional GET are not implemented. Names are display text, never storage paths. Assets have deterministic server filenames. Current revision is 1 for immutable records; replacing content creates a new UUID. Metadata editing and revision updates are deferred.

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

The management HTML consumes the same API. It displays the presence of a signature, not independent trust verification. Use the separate CLI or DotNet v0.2.0 Viewer for cryptographic verification.

## Optional generation (preview1)

The content API and signed manifest remain unchanged. All new endpoints require the content server administrator key, even in public-read mode.

| Method | Path | Purpose |
|---|---|---|
| GET | /v1/services | Registered service metadata (never returns API keys) |
| POST | /v1/services | Register JSON `name`, `url` (HTTP(S) origin), `model`, `api_key`, optional `allow_http`, `accept_noncommercial` |
| POST | /v1/services/{id}/test | Authenticated capability and connectivity test |
| DELETE | /v1/services/{id} | Remove registration; does not stop the remote service; reject active jobs |
| GET | /v1/generators | Available registered services, `enabled`, `items` |
| POST | /v1/jobs | Multipart `image`, `name`, `service_id` (UUID) plus model parameters, 202 |
| GET | /v1/jobs | Job list (`limit`, `offset`) |
| GET | /v1/jobs/{id} | Job state/result; result UUID equals local job UUID |
| POST | /v1/jobs/{id}/cancel | Cancel local publication and request remote cancellation |
| DELETE | /v1/jobs/{id} | Remove terminal history/input after remote cleanup; published model is retained |

Service registrations are immutable; delete/re-register to change URL or key after active jobs finish. Connection status is a recent observed result, not proof of GPU or model readiness. `unknown` when no observation within 60 seconds. Input parameters are documented in [GENERATOR-API.md](GENERATOR-API.md). The content server forwards a local UUID as the remote job ID. Completed outputs are published under `/v1/scenes/{id}` or `/v1/objects/{id}`. The content server validates descriptors, bytes, SHA-256, format, and applicable count/SH/camera constraints before signing. There is no inbound `/internal/worker/` API anymore. See [GENERATORS.md](GENERATORS.md) for migration and deployment.
