# Optional research-only image. Build locally after reviewing upstream licenses.
# Neither this image nor upstream code/weights is shipped with the server release.
FROM nvidia/cuda:12.8.1-devel-ubuntu24.04
ARG ACCEPT_UNISHARP_NC=0
RUN test "$ACCEPT_UNISHARP_NC" = 1 || (echo 'Review CC BY-NC 4.0 and set ACCEPT_UNISHARP_NC=1 for non-commercial use' >&2; exit 1)
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3 python3-venv python3-dev git ca-certificates build-essential cmake ninja-build zlib1g-dev libzstd-dev libzstd1 libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH CUDA_HOME=/usr/local/cuda PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN git clone https://github.com/Insta360-Research-Team/UniSHARP.git /opt/UniSHARP && git -C /opt/UniSHARP checkout --detach 5263322553d3e6eff405976dc900bc5de36b7ba8 && git clone https://github.com/lpiccinelli-eth/UniK3D.git /opt/UniSHARP/UniK3D && git -C /opt/UniSHARP/UniK3D checkout --detach 29f7862f3c3ee79c53ef0153dfc901ce511df575
COPY generators/unisharp/constraints.txt /tmp/constraints.txt
COPY requirements-convert.txt /tmp/spz.txt
COPY requirements-generator-api.txt /tmp/api.txt
RUN pip install --no-cache-dir torch==2.8.0 torchvision==0.23.0 torchaudio==2.8.0 xformers==0.0.32.post2 --index-url https://download.pytorch.org/whl/cu128
RUN pip install --no-cache-dir -c /tmp/constraints.txt -r /opt/UniSHARP/requirements.txt -r /opt/UniSHARP/UniK3D/requirements.txt -r /tmp/api.txt httpx==0.28.1
COPY tools/cmake/zstd /opt/gs-cmake/zstd
RUN CMAKE_ARGS="-Dzstd_DIR=/opt/gs-cmake/zstd -DSPZ_BUILD_TOOLS=OFF" pip install --no-cache-dir -c /tmp/constraints.txt -r /tmp/spz.txt && pip check && python -c "import spz"
RUN groupadd -g 10001 gsworker && useradd -u 10001 -g gsworker -m gsworker && mkdir -p /opt/UniSHARP/checkpoints /opt/UniSHARP/UniK3D/checkpoints /cache && chown -R gsworker:gsworker /opt/UniSHARP /cache
WORKDIR /app
COPY generators ./generators
COPY server/__init__.py server/formats.py server/convert.py server/http_util.py server/generator_protocol.py ./server/
ENV HF_HOME=/cache/hf TORCH_HOME=/cache/torch XDG_CACHE_HOME=/cache
USER gsworker
ENTRYPOINT ["python","-m","generators.idol.worker","serve","--generator","unisharp","--unisharp-root","/opt/UniSHARP","--checkpoint","/weights/pretained_model.pt","--accept-unisharp-noncommercial"]
EXPOSE 8102
CMD ["--host","0.0.0.0","--port","8102"]
