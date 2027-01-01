# External AI services and Text-to-3DGS (v0.7.0)

Hub registers external OpenAI-compatible services; it does **not** install or distribute LLM/image-generation weights. The existing Idol, UniSHARP and GaussianArt deployments remain independent. No AI endpoint is required for importing, viewing, image-to-3DGS or offline GaussianArt circles.

## Configure from WebUI

1. Connect with the Hub administrator key over a trusted HTTPS connection or SSH tunnel. Open **外部AIサービス**. Register each reachable API base URL (including `/v1`), model ID, optional *external* API key, and timeout (5–600 seconds per HTTP request). Use separate Hub, MCP, generator and external provider credentials. A Docker container's `localhost` is itself, not the host. HTTPS uses the Hub container's system CA trust; custom institutional CAs must be trusted inside that container. HTTP requires explicit opt-in and a trusted isolated network. TLS verification defaults to enabled. For trusted isolated development networks only, an administrator may explicitly disable verification per service (`verify_tls=false`). This disables certificate and hostname verification for that external service only; prefer installing a trusted CA. The Hub and MCP inbound security settings are unaffected.
2. Choose capability: `llm`, `image` (ordinary Object image), or `panorama` (provider-declared equirectangular 360°×180° image). Set the actual output size for image services. A panorama must be 2:1, but aspect ratio cannot establish spherical continuity or correct projection. The operator is responsible for choosing a genuinely ERP-capable endpoint. iris-360 is only an example of a possible external model, not included, tested, or licensed by Hub. Use any provider permitted for your intended use.
3. **Assign** each service to a role. The same LLM may serve `hub_llm` and `art_llm`. Multiple providers can be registered, with one assigned to each role. Edit the existing registration in place once active jobs finish; its ID and assignments are preserved. Re-enter or explicitly clear a saved key if changing the endpoint or disabling TLS verification. No secret is returned by the API.
4. Use **モデル照会** to check `/models` without inference, or **接続テスト** to perform one actual request with the configured model and settings. Both are available before registration and on saved services; the draft is not saved. LLM tests request a short reply; image tests generate one image at the configured size, validate it and discard it. Actual requests may incur charges; the WebUI displays an inline notice and runs them only on an explicit button click. The elapsed time and a safe error code (including upstream HTTP status when available) are shown inline. `/models` is not required for inference. No implicit paid tests or retries.
5. For LLM services select `auto` (omit the field), `none`, `low`, `medium`, or `high`. Save changes to a registered LLM before testing it. Settings cannot change while it has queued/running Hub jobs. Select `auto` for providers that do not support `reasoning_effort`; non-auto settings are sent explicitly without silent fallback.

| Role | Capability | Use |
|---|---|---|
| `hub_llm` | `llm` | Optional image prompt rewriting |
| `art_llm` | `llm` | Explicit sync to managed GaussianArt |
| `object_image` | `image` | Text → image → Idol |
| `scene_image` | `panorama` | Text → ERP image → UniSHARP (noncommercial model) |

The API key is stored in the private catalogue SQLite database, like existing generator keys, and included in private backups. It is not encrypted at rest by Hub. Restrict host/volume/backup access. Credentials are not sent through MCP or returned by listing. Only the trusted Hub administrator may configure provider URLs; do not expose the admin key to untrusted users. Generation prompts are sent to the assigned external services; use only approved endpoints and input data. Input images and prompt history remain private job data until job deletion.

## Image input in Generate

The WebUI separates **3DGS生成サービス** (Idol, UniSHARP, GaussianArt endpoints) from **外部AIサービス** (external image generation and LLM endpoints). Existing registrations are listed first; open the add-service disclosure to register another provider. AI roles are assigned on the External AI page.

For an image-to-3DGS job, select the generator and image input. Choose a PNG/JPEG/WebP file (up to 32 MiB), focus the paste area and press Ctrl+V / Cmd+V with an image on the clipboard, or open the webcam and capture a frame. Each source replaces the preview. Clear the image to remove it. Images are not uploaded until explicit generation submission. The camera is video-only and stops on capture, close, navigation, or hiding the browser tab. Camera capture scales the longest edge to at most 2048 pixels. Pasted and selected images retain their original bytes. Backend image validation remains authoritative. A webcam frame is a normal perspective image, not a panorama.

Camera and direct clipboard access need a browser secure context. On an existing plain HTTP deployment use a trusted HTTPS reverse proxy or, for private access, forward the Hub port over SSH (adjust the host and port to your installation):

```bash
ssh -N -L 27752:127.0.0.1:27750 user@hub-host
```

Then open `http://localhost:27752/` on the browser machine. Camera permission is requested from that machine, not from the Hub container. On insecure HTTP the ordinary file picker and paste-event input remain available (browser clipboard restrictions may vary). No remote camera server or extra container is required.

## Generate

In **Generate**, choose an existing Idol or UniSHARP service/model, select **テキストから画像・3DGSを生成** as input method, enter a name and prompt. This input method is disabled if the relevant AI role is unassigned. Optional prompt rewriting requires `hub_llm`; otherwise the original prompt is sent unchanged. Scene text input always uses ERP/panorama. GaussianArt's existing text-generation modes are unchanged. Jobs displays the image-preparation stage, original/rewritten prompt and generated-input download once available. The 3DGS result is registered and signed as before.

Image generation is executed by a separate bounded worker; ordinary generator polling continues. A durable local job ID is used for both stages. A cancelled or failed image stage does not publish a 3DGS; cancellation cannot recall an already submitted external image request, which may still be billed. If Hub restarts during an external request, it marks the request uncertain rather than resubmitting it automatically. Pending jobs can continue after restart; a fully prepared image is reused. Review the job list before retrying an ambiguous submission. An image stage timeout or provider error fails the job; no automatic paid-request retries. Existing queue and generator deadlines apply separately.

## External API contract

`POST {base_url}/images/generations` JSON, for example:

```json
{"model":"your-image-model","prompt":"A bowl of ramen, entire bowl visible","size":"1024x1024","n":1}
```

Send `response_format` only when explicitly configured (`b64_json` or `url`); otherwise omit it. Preferred response:

```json
{"data":[{"b64_json":"<standard base64 image bytes>"}]}
```

One PNG/JPEG/WebP image, ≤32 MiB, ≤32 million pixels, exactly the configured size. `url` responses are accepted only from the configured origin (same scheme, hostname and port), without provider bearer on the asset GET; no redirects, credentials in URLs, cross-origin CDN URLs, or local paths. Use Base64 or a same-origin signed URL for maximum compatibility. Generic provider APIs may require a separate adapter; the Hub does not assume iris-360 implements this API natively.

`POST {base_url}/chat/completions` uses `model`, `messages`, and `stream:false`, expecting `choices[0].message.content` as plain prompt text. The optional `reasoning_effort` field is sent by the prompt rewriter, LLM connection test and playground only for an explicit non-auto value. Provider-specific response/stream settings for GaussianArt are still managed separately.

## GaussianArt: centralize its LLM connection

For a managed local GaussianArt, register its current LLM endpoint/model/key in Hub (or register a replacement) and assign `art_llm`. The initial transfer is explicit: existing settings are **not** overwritten on update, and the old `manage.sh config gaussianart` remains available. Finish jobs and cleanup, stop clients from writing, then on the Docker host (use the reviewed v0.7.1 manager and update Art first):

```bash
bash manage.sh update gaussianart --target v0.7.1 --apply --ack-stop
bash manage.sh sync-ai gaussianart --ack-stop
bash manage.sh test-llm gaussianart
```

This reads the assigned connection from the running Hub through local Docker operator access, without printing keys. It applies endpoint, model, external API key, HTTP permission, timeout, reasoning effort and TLS verification to the private managed Art env, tests the pinned Art planner in a disposable container, and recreates only GaussianArt if the probe succeeds. On failure it restores the old configuration; no Art rebuild. Existing response mode, streaming, CA and other options remain intact. The new registry column defaults to `auto` for existing services; explicitly choose the previous Art effort before synchronizing if desired. Updating Hub alone does not change the running Art settings. An unassigned role leaves Art untouched; use the old config command to explicitly disable Art LLM. For a remote/unmanaged Art deployment, apply its configuration on that host yourself; Hub assignment is not a runtime proxy. If you change the assignment, run sync again. The Hub and Art container must each be able to reach the provider. Update managed GaussianArt to v0.1.6 before synchronizing. The Hub TLS setting maps to GS_ART_LLM_VERIFY_TLS (1/0). Verification is enabled by default; prefer trusted CAs. Disabling verification is only for isolated development. The disposable probe rejects an opt-out silently ignored by older Art. The CA path remains operator-configured and is unused when verification is disabled. Only use permitted external endpoints.

## REST and MCP

New authenticated administration paths: `GET/POST /v1/ai-services`, `POST /v1/ai-services/{id}/test` (body `{}`), `POST /v1/ai-services/test` (same body as registration, not persisted), `POST /v1/ai-services/{id}/effort` (`{"reasoning_effort":"medium"}`), `DELETE /v1/ai-services/{id}`, `POST /v1/ai-roles/{role}` (`{"service_id":"UUID"}` or null to clear).

Both test endpoints accept `?mode=models` (default) or `?mode=inference` (one potentially billable request). The response includes `status`, `mode`, `elapsed_ms`, and `note`; model-list tests also return `model_listed`.

Reuse `POST /v1/jobs` (form, 202), selecting an existing registered generator ID. For an image model, use `source_prompt` **instead of** `image`, and optional `refine_prompt` (omit: refine when a Hub LLM is assigned; `true`: require an assigned LLM; `false`: skip). Existing image upload and GaussianArt `prompt` fields remain unchanged. Text-to-Scene sets projection to panorama. Poll `GET /v1/jobs/{id}` until terminal, then fetch the signed catalogue result. `GET /v1/jobs/{id}/input-image` downloads the generated source image with the administrator key. `/docs` and `/openapi.json` describe the wire contract.

```bash
# GS_API_KEY is the existing Hub administrator key; use a trusted connection.
curl -fsS "$GS_HUB_URL/v1/ai-services" -H "Authorization: Bearer $GS_API_KEY"
curl -fsS "$GS_HUB_URL/v1/jobs" -H "Authorization: Bearer $GS_API_KEY" \
  --data-urlencode "service_id=$IDOL_SERVICE_ID" --data-urlencode 'model=idol' \
  --data-urlencode 'name=醤油ラーメン' --data-urlencode 'source_prompt=おいしそうな醤油ラーメン' \
  --data-urlencode 'refine_prompt=false'
```

MCP adds `pipeline_capabilities` (assigned capabilities only), `generate_object_from_text` and `generate_scene_from_text` (generation mode only). Existing `list_generators` supplies service IDs. Use `get_job` to poll. The MCP tester requires `--apply` for the new submission tools. Provider administration is not exposed to MCP.

```bash
.mcp-venv/bin/python tools/mcp-tester.py --url http://127.0.0.1:27751/mcp pipeline_capabilities
.mcp-venv/bin/python tools/mcp-tester.py --url http://127.0.0.1:27751/mcp generate_object_from_text \
  --args '{"service_id":"IDOL_SERVICE_UUID","name":"Ramen","prompt":"おいしそうな醤油ラーメン","refine_prompt":false}' --apply
```

Replace placeholders with actual values. MCP uses the Hub administrator `GS_API_KEY` (use hidden input; only trusted clients); the SSH tunnel must point to the Hub HTTP port. Real inference and GPU quality are separate from mock pipeline tests.

## Idol-oriented prompt refinement (v0.7.6)

When `refine_prompt=true` is requested, the assigned Hub LLM rewrites text-to-object prompts for a single-image Idol reconstruction input. This is a composition heuristic rather than a guaranteed improvement. The target is the square 1024×1024 input used by Idol; configure the object-image provider for a square output (1024×1024 where supported). The existing image preprocessing, background removal, margin and Gaussian count settings are unchanged.

- Explicit style, pose, framing and subject details take precedence over defaults.
- Chibi/2–3-head-tall characters, mascots and plush toys: complete full-body view.
- Taller characters: compact seated or kneeling full body if no pose is specified; face-focused requests may use a finished head-and-shoulders/upper-chest bust unless a full body was requested. Prefer front or near-front viewpoints for faces.
- Character style: clean PVC/collectible figure if appropriate and not contradicted by the request; preserve realistic or other specified styles and materials.
- Nonhuman objects: visible complete shape and suitable viewpoint; often a three-quarter view. No unrelated props or background. Use the square image efficiently with a clear silhouette and small safe margins.

The LLM returns only the refined image prompt, which is sent to the configured image provider (e.g. Krea 2) and stored in `source.image_prompt`. The original prompt remains in `source.prompt`. The WebUI exposes both prompts and the generated input image. Compare both versions with the same Idol parameters and rendered Gaussian budget when evaluating results; no real Krea/Idol quality claim is made by the automated tests.

Since v0.7.7, omission of `refine_prompt` in REST or MCP enables refinement automatically when the Hub LLM role is assigned, for both Idol and UniSHARP text pipelines. Explicit `false` bypasses refinement; explicit `true` requires an assigned LLM (503 otherwise). An assigned LLM failure fails the job rather than silently falling back. WebUI checkboxes are initially checked and allow opt-out. Existing image uploads, GaussianArt and the image-only playground are unchanged. The panorama instruction is unchanged. Older clients that explicitly send false remain opted out; update those clients to omit the field. No schema migration, new setting or credential is required. Automatic refinement adds an LLM request and may add latency or cost.

## Update and rollback

Use a reviewed v0.7.1 management checkout (not the old manager) in the existing deployment directory. Fetch the published tag and switch to it only after checking for pending Git operations and local changes; see [maintenance](MAINTENANCE.md#update-one-managed-service--個別更新). Pause writes and direct generator clients, finish active jobs and cleanup, and keep a verified off-host backup before the image update. The AI tables, nullable job columns, LLM effort (default auto) and TLS verification (default enabled) are additive. Maintenance compares a normalized copy of the known schema and complete logical database, plus unchanged non-database files for rollback. Changes in AI registrations, jobs or content block automatic rollback; no live database is overwritten. Keep a new backup after successful migration. Compose definitions and data volume names are unchanged. Do not assume rollback after newly admitted jobs/configuration is safe.

### Editing registered services

Use **編集** on a registered external AI or 3DGS service. The ID, role assignments and completed job history are preserved. Finish active jobs and generator cleanup before editing. The service kind is fixed. Leave the key field blank to retain the existing key; for external AI, select the explicit clear checkbox to remove it. Changing the endpoint or disabling TLS verification with a saved external key requires entering the key again or explicitly clearing it. Edited AI settings can be probed before saving, including retained credentials. API: `POST /v1/ai-services/{id}/settings`, `POST /v1/ai-services/{id}/settings/test?mode=models`, `POST /v1/services/{id}/settings`. JSON `api_key: null` retains an existing key; empty string clears only an external AI key. A model listing may be unavailable even when inference works. Diagnostic codes distinguish TLS certificate, TLS handshake, DNS, refusal, timeout and upstream HTTP errors without exposing secrets.

## AI Test / Playground

Use the independent AI Test tab after connecting with the Hub admin API key. Select a registered LLM, image or panorama service, enter a prompt and click the run button. A potential-charge notice is displayed inline; no recurring billing dialog. The LLM uses the saved reasoning effort; the image test validates the configured size and format and returns image bytes for browser preview/download. Both are potentially billable and share the single connection-probe slot. No automatic retries, catalogue entries or job records; the browser retains the result until cleared or closed. Providers may retain their inputs according to their own policies.

- `POST /v1/ai-services/{id}/playground/chat` with JSON `{"prompt":"Hello"}` returns text, model, reasoning_effort and elapsed_ms.
- `POST /v1/ai-services/{id}/playground/image` with the same JSON returns PNG/JPEG/WebP bytes with X-Elapsed-Ms. Both require the Hub admin Bearer key, not the upstream key.
- On selection of Text-to-3DGS or refresh in that mode, the WebUI rechecks registered 3DGS generator model discovery (not an image or LLM generation request), so expired model caches cannot leave the list silently empty. If no suitable model is reachable or its image-generation role is missing, check the inline guidance. Text-to-3DGS uses the existing `/v1/jobs` contract and the assigned external AI services. It displays the original/refined prompt, generated input, job state and finished viewer. It always registers completed work; there is intentionally no hidden or temporary 3DGS job mode. Select the image-only mode for a non-registering test. Full jobs continue after navigation and can be managed in Jobs.
