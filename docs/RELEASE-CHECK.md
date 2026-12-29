# v0.6.0-dev2 development verification

Base: dev1 on official v0.5.1-preview1. Publication is disabled. Base Compose files must remain unchanged for image-only updates.

- Run `PYTHON=python bash publish.sh prepare --allow-missing-spz` (omit flag with official encoder). Full CPU/JS, Viewer build and inventory required.
- In a test venv install `requirements-dev.txt` and `requirements-mcp.txt` together; run `python tools/test-mcp-sdk.py` and `python tools/test-mcp-sdk.py --embedded` (disposable actual SDK/Uvicorn/Hub, both read/generate). The CPU suite uses substitute ASGI SDK fixture; not a protocol test.
- Follow [MCP migration](MCP.md) in a disposable managed deployment before production. Verify Hub-only update, embedded disabled/read/generate/off, auth rejection, existing REST and WebUI, generator containers unchanged, original sidecar stopped only after success. Verify real circle/free and image jobs, result retrieval and cancellation. Test configuration failure in disposable environment. Preserve port, volumes, keys and settings. Do not paste secrets or publish plaintext bearer ingress.
- Run `make examples-check`, C# compilation and actual REST example smoke as appropriate. Existing isolated backup restore and generator update/failed recovery acceptance remain pending.
