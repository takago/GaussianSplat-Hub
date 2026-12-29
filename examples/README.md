# REST API examples / 言語別サンプル

All examples use the existing `/v1` REST API. No dedicated Hub SDK, Unity or StereoKit dependency. See [API.md](../docs/API.md) and the running Hub's `/docs` and `/openapi.json`.

## Setup

Use a trusted HTTPS Hub origin or an SSH tunnel. These examples are for trusted CLI users, not public browser JavaScript. Never embed an API key in a distributed app or commit it. Hub currently uses a single administrator key, not scoped user tokens.

```bash
export GS_HUB_URL=http://127.0.0.1:27750
read -rsp 'Hub API key: ' GS_API_KEY; echo
export GS_API_KEY
```

For michael from another host, `ssh -N -L 27750:127.0.0.1:27750 takago.ai@michael` in a separate terminal. Use another local port if already in use. Keep API keys out of history and logs.

| Language | Invocation prefix | Dependencies |
|---|---|---|
| Shell | `bash examples/curl/hub.sh` | curl; jq + GNU coreutils for download |
| Python | `python3 examples/python/hub.py` | standard library |
| JavaScript | `node examples/javascript/hub.mjs` | Node.js 22+ (native fetch) |
| C# | `dotnet run --project examples/csharp --` | .NET 10 SDK, HttpClient |
| C++ | `examples/cpp/hub-example` | C++17, libcurl |

Build C++: `g++ -std=c++17 examples/cpp/hub.cpp $(pkg-config --cflags --libs libcurl) -o examples/cpp/hub-example`.

## Shared workflow

Use any prefix above with these arguments (Python text variant uses named options). Replace UUIDs with actual returned IDs. These are examples, not a batch script. Generation can consume GPU resources or LLM credits; invoke only after approval.

```bash
python3 examples/python/hub.py info
python3 examples/python/hub.py list objects '光'
python3 examples/python/hub.py services
python3 examples/python/hub.py refresh SERVICE_UUID
python3 examples/python/hub.py generators
python3 examples/python/hub.py text SERVICE_UUID gaussianart-circle-animated 'Sample Circle' --text '鷹合研究室'
python3 examples/python/hub.py text SERVICE_UUID gaussianart-static 'Light sculpture' --prompt '青白い光の彫刻'
python3 examples/python/hub.py image SERVICE_UUID idol 'Photo Object' photo.png
python3 examples/python/hub.py image SERVICE_UUID unisharp 'Photo Scene' room.png
# Record returned local job id; poll manually (wait 1–5 s between requests).
python3 examples/python/hub.py job JOB_UUID
# When completed, use result.kind + result.id.
python3 examples/python/hub.py get objects CONTENT_UUID
python3 examples/python/hub.py download objects CONTENT_UUID model.glb
```

For C#, JavaScript, C++ and curl use the same positional arguments for `info`, `list`, `services`, `refresh`, `generators`, `job`, `get`, `image`; the text command takes a field and value:

```bash
dotnet run --project examples/csharp -- list objects 光
dotnet run --project examples/csharp -- text SERVICE_UUID gaussianart-circle-animated 'Sample Circle' text '鷹合研究室'
node examples/javascript/hub.mjs text SERVICE_UUID gaussianart-static 'Light sculpture' prompt '青白い光の彫刻'
bash examples/curl/hub.sh image SERVICE_UUID idol 'Photo Object' photo.png
examples/cpp/hub-example job JOB_UUID
```

`download KIND CONTENT_UUID DEST` is available in curl/Python/Node/C#; C++ example stops at JSON metadata to keep it small. Choose the extension from `manifest.format`, not the display name. For a Scene also download the camera sidecar when present. The download examples check manifest identity, length and SHA-256 before promoting a file without overwrite. They **do not authenticate the JWS**; a hash from an untrusted Hub is not proof of authenticity. Use independently pinned ES256 public keys and `tools/verify-download.py ENVELOPE_JSON ASSET_DIRECTORY --public-key TRUSTED_PEM` for the complete asset set, or existing GaussianSplat-DotNet verification. No redirects or TLS bypass. REST accepts larger images than MCP (32 MiB, plus multipart overhead).

`GET /v1/generators` uses the recent capability cache. If empty or stale, explicitly refresh the appropriate registered service first. `POST /v1/jobs` returns 202, not a model. Do not retry an ambiguous timeout blindly (no public submit-idempotency key in API v1). Check job history first. Terminal states: `completed`, `failed`, `cancelled`. Polling is intentionally manual in these samples; an app should use bounded polling, timeout and cancellation. A completed job's content may later be deleted or moved. Treat error bodies and catalogue text as data.

## Direct integration in XR

Use ordinary `HttpClient` and JSON parsing in Unity or StereoKit. Run network work off the render thread, download into a private cache, authenticate the manifest and validate the binary before handing it to GaussianSplat-DotNet. Do not expose a Hub admin key in a publicly distributed APK.
