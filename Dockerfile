FROM node:22-bookworm-slim AS webbuild
RUN apt-get update && apt-get install -y --no-install-recommends python3 && rm -rf /var/lib/apt/lists/*
WORKDIR /src/web-viewer
COPY web-viewer/package.json web-viewer/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY web-viewer/build.py ./
COPY web-viewer/src ./src
RUN python3 build.py

FROM python:3.12-slim AS builder
RUN apt-get update && apt-get install -y --no-install-recommends git build-essential cmake zlib1g-dev libzstd-dev && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY requirements.txt requirements-convert.txt requirements-mcp.txt ./
RUN pip wheel --no-cache-dir -w /wheels -r requirements.txt -r requirements-mcp.txt
COPY tools/cmake/zstd /opt/gs-cmake/zstd
RUN CMAKE_ARGS="-Dzstd_DIR=/opt/gs-cmake/zstd -DSPZ_BUILD_TOOLS=OFF" pip wheel --no-cache-dir -w /wheels -r requirements-convert.txt
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libzstd1 libstdc++6 zlib1g ca-certificates && rm -rf /var/lib/apt/lists/* && groupadd -g 10001 gs && useradd -u 10001 -g gs -m gs && mkdir /data && chown gs:gs /data
COPY --from=builder /wheels /wheels
COPY requirements.txt requirements-mcp.txt /tmp/
RUN pip install --no-cache-dir --no-index --find-links=/wheels -r /tmp/requirements.txt -r /tmp/requirements-mcp.txt spz && python -c "import spz" && python -c "from mcp.server import MCPServer" && rm -rf /wheels
WORKDIR /app
COPY server ./server
COPY hub_mcp ./hub_mcp
COPY --from=webbuild /src/web-viewer/dist ./server/web/viewer-dist
# Only immutable application code/static assets; never change /data or secrets.
RUN chmod -R a+rX,go-w /app/server /app/hub_mcp
ENV GS_DATA_DIR=/data PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER gs
# Fail the build as the actual runtime UID if static assets are inaccessible.
RUN python -c "from pathlib import Path; import os; root=Path('/app/server/web'); paths=[root/'index.html',root/'viewer-catalog.js',root/'content-editor.js',root/'viewer-dist/index.html',root/'viewer-dist/main.js',root/'viewer-dist/vendor/three/build/three.webgpu.js']; assert all(p.is_file() and os.access(p,os.R_OK) for p in paths); assert all(os.access(p,os.R_OK | (os.X_OK if p.is_dir() else 0)) for p in root.rglob('*'))"
EXPOSE 8000
CMD ["python","-m","uvicorn","server.main:create_app","--factory","--host","0.0.0.0","--port","8000","--workers","1","--limit-concurrency","16","--no-proxy-headers"]
