# GaussianSplat Generator API v1 (v0.4.0-preview1)

A standalone generation service is optional. The CPU catalogue makes outbound HTTP(S) requests; GPU services have no catalogue credentials. Both local and remote deployments use this same API. v1 supports single-image to static extension-free SPZ v4 and allowlisted GaussianArt text-to-SPZ/GLB. Multi-image reconstruction and arbitrary model providers are not supported. The catalogue recognizes the four image IDs and four Art IDs documented below. Process lifecycle is outside this API.

## Authentication and discovery

Except public `GET /health`, send `Authorization: Bearer <generator-key>` on every request. Use a dedicated key (24–512 printable ASCII non-space characters). Production remote endpoints use certificate-validated HTTPS (TLS termination is external). HTTP is intended for loopback or explicitly isolated development. POST bodies must have Content-Length. No callbacks or redirect following. Origin only: no credentials, paths, query or fragment. Responses are JSON objects except binary asset endpoints. All IDs are UUID strings. JSON responses must fit 256 KiB for this client.

| Method | Path | Response |
|---|---|---|
| GET | /health | `{"status":"ok"}` (process liveness only) |
| GET | /v1/info | `api`, optional `job_id_policy`, `result_ttl_seconds`, `max_pending`, `models` |
| GET | /v1/models | `{"items":[model-info,...]}` |
| POST | /v1/jobs | 202, state object |
| GET | /v1/jobs/{id} | State object |
| POST | /v1/jobs/{id}/cancel | State object; body `{}` |
| GET | /v1/jobs/{id}/result | SPZ or compatible GLB bytes (content role) |
| GET | /v1/jobs/{id}/thumbnail | Optional PNG/JPEG bytes |
| GET | /v1/jobs/{id}/camera | Optional INRIA perspective camera JSON (Scene only) |
| DELETE | /v1/jobs/{id} | `{"deleted":"uuid"}` for terminal job |

Info example (illustrative):

```json
{"api":"gaussiansplat.generator.v1","result_ttl_seconds":3600,"max_pending":16,"models":[{"id":"idol","kind":"object","input":"image","format":"spz","spz_version":4,"mock":false,"noncommercial":false}]}
```

For image services, the `models` entry must use the corresponding fixed capabilities: `idol` (object), `unisharp` (scene, noncommercial true), `mock` (object, mock true), `mock-scene` (scene, mock true). Others false. All input `image`, format `spz`, SPZ version 4. `noncommercial` describes the integration's required deployment acknowledgement; check the individual upstream licenses, including dependencies. A matching discovery response does not guarantee the GPU/model is ready.

## Image submission and parameters

Multipart form `job_id` (client-generated UUID), `model`, `image` (single PNG/JPEG/WebP, up to 32 MiB and 32 million pixels). POST is idempotent for a retained job ID with identical image bytes and normalized parameters; a differing request using the same ID returns 409. The reference generator retains terminal records for 3600 seconds or until DELETE, after which idempotency is no longer guaranteed. Reuse UUIDs only for retries of the same request. For the legacy image contract the content server uses the same local and remote UUID, and does not duplicate local publication.

| Model | Form parameter | Default / constraint |
|---|---|---|
| Idol/Mock Object | gaussians | 262144; 32768..1048576, multiple of 32 |
| Idol/Mock Object | seed | 42; 0..2^63-1 |
| Idol/Mock Object | background | auto; auto/remove/keep |
| Idol/Mock Object | margin | 0.10; 0..0.40 |
| UniSHARP/Mock Scene | projection | perspective; perspective/panorama |

ERP requires an opaque 2:1 image after EXIF orientation. UniSHARP resizes without cropping to long edge 768 (perspective) or 1280 (panorama). It does not apply Object normalization. Mock never generates geometry from the input. Idol parameters are ignored for scene models; projection is ignored for Object. Reference implementation accepts one active inference at a time and at most 16 pending/running and 100 total retained jobs. Output is SPZ v4 SH0 for real generators; maximum 2,097,152 records, 256 MiB. Idol count must equal request. Mock count reflects fixture, not requested quality.

## State, assets, errors

`status`: queued, running, completed, failed, cancelled. `phase`: queued, preparing, loading, generating, encoding, registering, completed, failed, cancelled. The GPU service does not use registering; the catalogue uses it when downloading/validating/publishing. Progress represents stages, not a percentage. `created_at`, `updated_at` are Unix seconds; error is null or a bounded code. Result null unless completed. Example:

```json
{
  "id":"d4c27ce2-e5ec-4d48-9a0b-1c0eb336f005",
  "model":"idol",
  "status":"completed",
  "phase":"completed",
  "created_at":1798330000,
  "updated_at":1798330042,
  "error":null,
  "result":{
    "kind":"object","format":"spz","gaussian_count":262144,
    "files":{"content":{"bytes":1234567,"sha256":"<64 lowercase hex digits>"}}
  }
}
```

The `files` map requires content; optional thumbnail (8 MiB max) and camera (4 MiB max, Scene only). Each descriptor contains positive integer `bytes` and lowercase hex SHA-256 of the exact response. Fetch only fixed endpoints above, never returned URLs. Binary endpoints provide exact Content-Length and no compression transformation. Catalogue independently validates length, hash, SPZ or compatible GLB and camera/thumbnail, normalizes thumbnails, then signs its own immutable manifest. It never trusts a remote signature. Camera for UniSHARP is a virtual perspective reference at source center, not a calibrated ERP camera. Thumbnail is prepared input, not rendered geometry.

HTTP 401 invalid key; 404 absent/expired job or asset; 409 conflicting ID, result not ready, or deletion before terminal; 413 size limit; 422 invalid image/parameter/model; 429 queue/retention capacity; 5xx transient or server error. Poll state periodically (reference catalogue ~1 second per dispatch round, network delays may extend it). Cancellation is cooperative: queued work is cancelled immediately; running work finishes at a safe interruption point (CUDA kernels cannot necessarily be preempted). The catalogue cancels local publication transactionally before requesting remote cancellation. DELETE terminal data after successful durable catalogue registration. Remote cleanup retries while registration remains; after expiry a 404 is treated as cleaned. Generator restart loses ephemeral jobs; a known accepted job that disappears is failed by the catalogue, not silently regenerated. Retry as a new user job. Multiple catalogue clients with the same generator key share one queue and trust boundary; no multi-tenant isolation.

## GaussianArt text models and legacy compatibility

The built-in image services are unchanged. The catalogue also accepts the independent [GaussianArt v0.1.0 contract](https://github.com/takago/GaussianArt/blob/v0.1.0/docs/GENERATOR-API.md) for text/SPZ and text/GLB. See [integration](GAUSSIANART-DEV4.md).

### Free and circle generation

The dev1 text-generation contract was [GaussianArt v0.1.3](https://github.com/takago/GaussianArt/blob/v0.1.3/docs/GENERATOR-API.md). The catalogue recognizes two free and two circle model IDs. Descriptive parameter maps are checked against a local fixed contract; no arbitrary schemas, providers, URLs, or LLM parameters are accepted. Older free-generation services without parameter metadata remain compatible. The two image generators and their reference API remain unchanged. See [GaussianArt deployment](GAUSSIANART.md).

| Model | Format | LLM |
|---|---|---|
| `gaussianart-static` | SPZ v4 | required |
| `gaussianart-animated` | animated GLB | required |
| `gaussianart-circle-static` | SPZ v4 | optional |
| `gaussianart-circle-animated` | animated GLB | optional |

All Art models are Object/text/SH0. Submit URL-encoded or multipart text fields without an image; prompt is mandatory for free and optional for circles, nonblank if supplied (UTF-8 max 8192 bytes). Quality is draft/standard/high/ultra, default standard (free) or high (circle). Seed is optional 0..2^63-1, default 42 for circle. Circle-only fields: style (lotus, summoning, celestial, oriental, cyber, alchemy; default lotus), text (required visible 1..64 characters), center_text (optional 1..64 characters), repeat (1..64, omitted means automatic). LLM settings are never per-job fields. Art content max 16 MiB; count and SH0/animation are validated, with quality budgets 5000/20000/50000/100000. See the upstream API for exact limitations.

## Server-issued remote IDs and one-service registration

[GaussianArt v0.1.6](https://github.com/takago/GaussianArt/blob/v0.1.6/docs/GENERATOR-API.md) uses `job_id_policy: "server"` in `/v1/info`. For supported text models, POST without `job_id`, with `Idempotency-Key` equal to the persisted local UUID. Persist the returned canonical UUIDv4 before polling. Poll, cancel, download, and delete using that remote UUID, never the catalogue UUID. Missing policy or `client` retains the legacy contract (image services and older GaussianArt). Unknown policies and server-issued image adapters are rejected. A changed policy after an attempted submission is not retried with a different contract. Retries use the same key and fields, bounded by the advertised result TTL and local deadline. Remote restart or expiry can erase deduplication; this is not exactly-once across restart. A known accepted remote 404 is a failed job, never an automatic resubmission. For cancelled uncertain submissions with no remote ID, do not submit again; remote retention may clear the unaddressable job later.

Register an origin/key once with `/v1/services` and no `model`. Discovery uses only allowlisted descriptors and explicit noncommercial acknowledgement. Add `model` to the local `/v1/jobs` form to select one advertised model. See [dev2 details](V040-DEV2.md).
