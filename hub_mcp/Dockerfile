FROM python:3.12-slim
WORKDIR /app
COPY requirements-mcp.txt ./
RUN pip install --no-cache-dir -r requirements-mcp.txt && pip check && python -c 'from mcp.server import MCPServer; import httpx, uvicorn'
RUN groupadd -g 10001 mcp && useradd -u 10001 -g mcp -m mcp
COPY hub_mcp ./hub_mcp
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER mcp
EXPOSE 27751
CMD ["python","-m","hub_mcp.service","--transport","streamable-http","--container-http"]
