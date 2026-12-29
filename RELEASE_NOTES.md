# GaussianSplat-Hub v0.6.0

Regular source release. A single Hub provides the WebUI, REST API and optional embedded MCP.

## Highlights

- REST API is the common integration contract; enriched OpenAPI, examples for curl, Python, C#, JavaScript and C++.
- Optional embedded private MCP at `/mcp` on the same Hub port (off by default; distinct key; generation opt-in). No fifth container. MCP Tester for tool discovery and explicitly authorized generation/cancellation.
- Fix private-umask archive extraction: keep staging root private, normalize source directories and files, check static assets as the actual Docker runtime UID.
- Managed readiness checks now cover WebUI, Viewer assets, OpenAPI, authenticated REST and enabled MCP initialization; failed candidate startup/readiness enters existing conservative recovery path.
- README rewritten in English and Japanese, with quick start, optional generators, API/MCP examples and operations.
- Base Compose recipes, existing API wire shapes, database format, SPZ/GLB delivery, signatures and generator versions unchanged. No automatic data overwrite.

## Verification and limitations

The operator reported successful embedded MCP on michael with dev2. The WebUI 500 was confirmed as root-only directory permission and temporarily corrected in the running container. The release procedure requires full regression, the official SPZ encoder and SDK, Docker acceptance and explicit operator review. Deployment-specific results should be recorded by the operator; this document does not assert unobserved GPU or recovery tests. See `docs/RELEASE-CHECK.md`. Private fixed-key MCP is not OAuth/multi-user public hosting; use localhost/SSH tunnels. GPU services require compatible hardware and model-specific license compliance. Isolated restore, generator-image update and fault-injection recovery need deployment-specific acceptance; never bypass backup/data checks.
