# v0.6.0-dev1 development verification

Base: official v0.5.1-preview1. `publish.sh publish` is disabled until a reviewed preview is prepared. Existing four-service Docker definitions must remain byte-identical for the v0.5.1 update mechanism.

- Run `PYTHON=python bash publish.sh prepare --allow-missing-spz` in normal Hub test environment (omit flag with official SPZ installed). Existing tests plus API documentation and REST adapter tests must pass. Node package/build and full CPU suite are still required.
- In a separate `.mcp-venv`, install `requirements-mcp.txt` and run `python tools/test-mcp-sdk.py`. The default suite intentionally does not import optional SDK; missing SDK is not a successful MCP protocol test.
- Run `make examples-check` (Python/Node/shell syntax and C++ compile); compile C# using .NET 10 and exercise read-only examples against a test Hub. Compare retrieved hashes. `python tools/test-rest-examples.py` runs the disposable live Hub/mock generator smoke; add `--csharp` when .NET is available.
- Verify stdio/private Streamable HTTP discovery; reject missing/wrong keys and browser Origin; use authenticated reads before enabling generation. Run circle and image jobs via MCP, poll and verify published content. Test failure/cancel with disposable job.
- Verify Docker MCP-only startup/stop/recreation with no change to four existing container IDs. Confirm no public MCP port, no credentials in Git or logs. Check current Hub and legacy v0.5.1-preview1 compatibility.
- Existing maintenance/recovery limitations remain: no automatic destructive restore or Compose migration; isolated restoration and generator update/failed recovery acceptance still pending.
