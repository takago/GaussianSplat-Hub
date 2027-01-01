# GaussianSplat-Hub v0.7.10

Based on published v0.7.9.

- Fix the maintenance database probe: do not begin a transaction before the SQLite snapshot. Preserve the active-job and fingerprint checks.
- Exercise the actual probe against legacy and current catalogues in regression tests.
- Check the release baseline tag and commit during preparation as well as publication.
- No API, schema, Compose or generator changes relative to v0.7.9.

---

# GaussianSplat-Hub v0.7.9

Based on published v0.7.8.

- Remove runtime content signing, key generation, public-key API, REST/MCP signature fields and signing controls.
- Preserve manifest identity, assets, revision, SHA-256, size checks, TLS and API authentication.
- Remove the empty legacy catalogue column on startup. Refuse legacy signed records; clear them explicitly with v0.7.8 after backup. Compare normalized catalogue fingerprints for update, but refuse image-only rollback across the schema change.
- Fix a catalogue fingerprint deadlock by rejecting active transactions before taking a SQLite snapshot.
- Update DotNet clients before deployment; verify migration, backup restoration and actual generator/client operation using the release checklist. Cryptography remains a test dependency for TLS fixtures.

---

# GaussianSplat-Hub v0.7.8

Based on published v0.7.7.

- New installations default to unsigned content (`GS_SIGNING=0`); explicit signing remains available. Existing installations must explicitly select `0` if previously configured to sign. Existing signed assets and keys are not rewritten or removed.
- Retire runtime mock generation and its production startup/CLI switches. REST/MCP generator selection uses real model identifiers. CPU regression tests retain isolated fixture generators, including the Idol API contract test; these do not establish GPU inference quality.
- Preserve trusted HTTPS, API-key authentication, SHA-256 and model-format validation, and the existing REST and MCP interfaces for supported generators.
- Retain the existing release verification and deployment acceptance requirements. See [release checklist](docs/RELEASE-CHECK.md) and [TLS and signing](docs/TLS.md).

---

# GaussianSplat-Hub v0.7.7

Based on published v0.7.6.

- Automatic prompt refinement for Idol and UniSHARP text-to-image-to-3DGS pipelines when the Hub LLM role is assigned.
- REST/MCP omission selects the Hub default; explicit false bypasses refinement and true requires an assigned LLM.
- Both WebUI forms default to refinement with explicit opt-out. Existing image uploads, GaussianArt and image-only tests are unchanged.
- No data migration or generator upgrade. Automatic refinement may add latency and cost.

---

# GaussianSplat-Hub v0.7.6

Based on published v0.7.5.

- Opt-in Idol-oriented LLM prompt refinement for text-to-object: use square 1024×1024 input efficiently; prefer full-body chibi/mascot, compact seated taller characters or finished face-focused busts when appropriate. Respect explicit user pose, framing, style and material. Preserve object-specific viewpoints and shape.
- Shared across REST, WebUI and MCP. No change to opt-out defaults, image upload, panorama prompts, GaussianArt, API, database, signing, credentials, or generator containers. The image provider remains configurable; Krea 2/Idol quality must be evaluated separately.
- Tests verify prompt transport, unchanged panorama contract and original/refined prompt persistence through the existing job pipeline. See [AI services](docs/AI-SERVICES.md) and [release verification](docs/RELEASE-CHECK.md).

---

# GaussianSplat-Hub v0.7.5

Based on published v0.7.4.

- REST, WebUI and embedded MCP use one administrator API key (`GS_API_KEY`). No separate MCP credential or key prompt; legacy MCP HTTP keys are no longer accepted by the new image.
- Preserve MCP mode, exact Host allowlist, Origin checks, SDK DNS-rebinding protection and existing HTTPS reverse proxy. Read mode limits advertised MCP tools, not REST privileges of the shared key. Only trusted clients should receive it.
- Existing private overlay remains readable without edits for image-only update and old-image recovery. Reapply the existing MCP mode after update to remove the obsolete key from the active overlay and container. Historical backups remain private and unchanged.
- Update MCP Tester, SDK tests, WebUI and documentation. No schema, volume, generator image, API routes, signing or TLS topology changes.

See [MCP migration](docs/MCP.md) and [release verification](docs/RELEASE-CHECK.md).

# GaussianSplat-Hub v0.7.4

Based on published v0.7.3.

- Embedded MCP supports verified HTTPS via Caddy/Nginx on the same port as REST and WebUI. Explicit exact Host allowlist in `config-mcp --mcp-hosts`; localhost remains permitted. SDK DNS-rebinding checks and the independent bearer key remain enabled. Browser Origin requests remain rejected. No proxy Host rewrite or separate MCP port/container.
- Existing MCP configuration/mode/key, catalogue, signing, REST and generator services unchanged. Apply the image update first and configure remote Host access separately. The tester accepts verified HTTPS, with no remote HTTP bypass.
- See `docs/MCP.md` and `docs/RELEASE-CHECK.md`; actual SDK/Docker/proxy acceptance required before publishing.

---

# GaussianSplat-Hub v0.7.3

## Candidate changes

- Existing PKI: Caddy (recommended) or Nginx terminates TLS outside the Hub. Optional read-only host CA bundle for outbound HTTPS. No TLS key mount, certificate generation or proxy dependency in Hub.
- `GS_SIGNING=auto` defaults to unsigned for keyless catalogues while retaining legacy signing. Explicit `0` preserves historical signatures and public key; explicit `1` signs with the separate content key. No change to SHA-256, file validation or REST auth.
- Generator connections use system CA and additive per-service `verify_tls`; default enabled, no automatic downgrade. Existing external AI TLS controls retained.
- Managed local HTTPS probes pin the configured leaf, and backup captures overlay settings but not externally managed PKI files. Upgrade with original effective settings before enabling overlays.
- GS-DotNet v0.2.6 Unity still requires signatures; keep signing on until a compatible client release. Physical Docker/Unity/Quest acceptance remains required. See `docs/TLS.md`.

---

# GaussianSplat-Hub v0.7.2

## Candidate changes

- Persist validated generator discovery and redacted connection observations in SQLite; independent availability and connection freshness.
- Automatic discovery, bounded retry delay, overlapping probe coalescing and stale settings protection.
- Reject duplicate target names transactionally before generation and reserve active names against other writes.
- WebUI connection dates/errors and default optional local timestamp suffix; REST and MCP metadata updated.
- Existing signing, generator protocols, credentials, content and history preserved. No Compose changes.
- Use the reviewed v0.7.2 manager source before managed image-only update from v0.7.1; normalize the known additive schema and exclude mutable observations only from the update fingerprint, not backup verification.
- Regular release still requires full dependency checks and hardware acceptance per `docs/RELEASE-CHECK.md`; this candidate alone does not attest those checks.

---

# GaussianSplat-Hub v0.7.1

- Pin GaussianArt v0.1.6 (`b0d91ca58b5120e75c8ea35470c805f89df498bb`). Independently update the managed Art image with retained rollback image/configuration and an offline candidate smoke test.
- Synchronize the external LLM TLS verification setting, including explicit development-only opt-out; preserve existing planner settings and refuse silently ignored opt-out in older Art.
- No catalogue schema, generation API or Compose topology changes. Update Hub and Art separately, then run sync-ai and test-llm. Existing sample inventory is unchanged.

# GaussianSplat-Hub v0.7.0

Regular release based on v0.6.1. Generate 3D Gaussian Splatting content from text as well as images, using external OpenAI-compatible AI services and the existing independent 3DGS generators.

## Highlights

- External AI registry: LLM, ordinary image and panorama services; role assignment, in-place editing, model listing and actual inference probes, per-LLM reasoning effort, per-provider TLS policy (verification on by default), sanitized error diagnostics.
- Text-to-Object (image API → Idol) and Text-to-Scene (ERP panorama API → UniSHARP): durable jobs, optional LLM prompt rewriting, intermediate image retrieval, signed catalogue publication and REST/MCP integration. No automatic repeat of uncertain paid requests.
- AI Test: standalone LLM and image tests without catalogue entries; full text-to-3DGS with existing registered jobs, intermediate image and prompt. Separate generator and external AI pages, image file/paste/webcam preview, inline billing notice, refreshed model discovery, TAKAGO_LAB. attribution.
- Explicit synchronization of registered LLM settings to managed GaussianArt. Existing Art settings remain untouched until sync.
- Shared provider image validation and interactive probe lifecycle/error handling; sanitized CA trust initialization errors; release prerequisite diagnostics and reorganized English/Japanese documentation.

## Compatibility and known limits

Existing REST/MCP operations, image-to-3DGS, GaussianArt, SPZ/GLB and signing remain supported. The registry and job schema additions are additive; use the new manager source for upgrades and keep verified private backups. The base Compose definitions, data volumes and generator images are unchanged. Do not force rollback after new data has been written. No external AI model is bundled. Optional capabilities remain disabled until configured.

The panorama path is tested with a mock ERP provider; real panorama model and 3D reconstruction quality are not established. GaussianArt v0.1.5 requires TLS verification; sync rejects incompatible settings. Webcams require a secure browser context. Private administrator/MCP interfaces are not a public multi-tenant service. API keys are private but not encrypted at rest by Hub. See [AI services](docs/AI-SERVICES.md), [maintenance](docs/MAINTENANCE.md) and [release verification](docs/RELEASE-CHECK.md). Automated tests do not replace the documented deployment acceptance.

# GaussianSplat-Hub v0.6.1

Regular maintenance release based on v0.6.0. Simplifies release preparation without changing Hub functionality.

## Changes

- `publish.sh doctor`: reports missing host tools, development libraries, Python dependencies and the pinned SPZ revision together, including a real libcurl compile/link probe.
- `publish.sh bootstrap`: creates or reuses an isolated release virtual environment and installs development, MCP and pinned SPZ conversion requirements. No sudo or system Python package installation.
- `publish.sh prepare`: automatically selects `.release-venv` when available, checks prerequisites early, and records named stage logs for easier troubleshooting.
- Updated release instructions, prerequisite installation guidance and regression tests. Publication still requires full tests, explicit acceptance, repository identity and fast-forward checks. No automatic push during preparation, no skipped tests or tag overwrites.

## Compatibility and verification

Only release tooling, documentation, tests, ignore rules and version metadata changed from v0.6.0. REST API, MCP behavior, WebUI functionality, data/schema, model formats, signing and base Compose definitions are unchanged. Existing deployments do not need an urgent image update for these developer-facing changes. See `docs/RELEASE-CHECK.md` for exact acceptance requirements; no GPU or recovery results are inferred from the release tooling tests. The existing private MCP and generator/license limitations still apply.
