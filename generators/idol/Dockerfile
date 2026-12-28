# Separate image; the existing CPU server remains unchanged.
FROM python:3.12-slim-bookworm
ARG TORCH_VERSION=2.10.0
ARG TORCH_INDEX=https://download.pytorch.org/whl/cu128
RUN apt-get update && apt-get install -y --no-install-recommends git build-essential cmake zlib1g-dev libzstd-dev libzstd1 libglib2.0-0 libgl1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY generators/idol/requirements.txt /tmp/idol.txt
COPY requirements-convert.txt /tmp/spz.txt
COPY requirements-generator-api.txt /tmp/api.txt
RUN pip install --no-cache-dir torch==${TORCH_VERSION} --index-url ${TORCH_INDEX}
RUN pip install --no-cache-dir -r /tmp/idol.txt -r /tmp/api.txt
COPY tools/cmake/zstd /opt/gs-cmake/zstd
RUN CMAKE_ARGS="-Dzstd_DIR=/opt/gs-cmake/zstd -DSPZ_BUILD_TOOLS=OFF" pip install --no-cache-dir -r /tmp/spz.txt && pip check && python -c "import spz"
RUN groupadd -g 10001 idol && useradd -u 10001 -g idol -m idol && mkdir /cache /work && chown idol:idol /cache /work
COPY generators ./generators
# Only CPU validation/conversion code; do not copy server config or credentials.
COPY server/__init__.py server/formats.py server/convert.py server/http_util.py server/generator_protocol.py ./server/
ENV GS_IDOL_CACHE=/cache/hub U2NET_HOME=/cache/rembg HF_HOME=/cache/hf PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER idol
ENTRYPOINT ["python","-m","generators.idol.worker"]
EXPOSE 8101
CMD ["serve","--host","0.0.0.0","--port","8101"]
