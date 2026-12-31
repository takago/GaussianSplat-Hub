"""Embed private MCP on the same ASGI server without TCP self-calls.

The adapter still consumes the authenticated REST contract, via an in-process
ASGI transport. No direct DB access and no bypass of REST validation/auth.
"""
from contextlib import asynccontextmanager
import anyio
import httpx
from starlette.responses import JSONResponse
from hub_mcp.client import Settings, HubError, MAX_JSON, key, mcp_hosts
from hub_mcp.service import PrivateHTTP, build_sdk_app


class InternalRESTTransport(httpx.BaseTransport):
    def __init__(self, app):
        self.app = app

    def handle_request(self, request):
        # Called exclusively in the adapter's dedicated AnyIO worker pool.
        if request.url.scheme != 'http' or request.url.host != 'localhost' or not request.url.path.startswith('/v1/'):
            raise HubError('Invalid internal REST target.')
        return anyio.from_thread.run(self._request, request.method, request.url, request.headers, request.read())

    async def _request(self, method, url, headers, body):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app,raise_app_exceptions=False),trust_env=False) as client:
            # ASGITransport buffers the REST response. Only bounded JSON routes
            # are exposed by the adapter; binary endpoints are never invoked.
            try:
                with anyio.fail_after(50):
                    response=await client.request(method,url,headers=headers,content=body)
            except TimeoutError:
                raise httpx.ReadTimeout('Internal REST request timed out') from None
            if len(response.content)>MAX_JSON:
                raise HubError('Hub JSON response exceeds limit.')
            return httpx.Response(response.status_code,headers=response.headers,content=response.content)


class MCPDispatch:
    """Exact-path dispatch outside the REST BodyLimit middleware.

    SDK receives only /mcp. All other routes retain original middleware.
    No alternate paths or mounted catch-all; /mcp/ is intentionally rejected.
    """
    def __init__(self, app, mcp_app):
        self.app=app
        self.mcp_app=mcp_app
        self.limit=anyio.CapacityLimiter(4)

    async def __call__(self,scope,receive,send):
        if scope['type']!='http' or scope.get('path')!='/mcp':
            await self.app(scope,receive,send)
            return
        try:
            self.limit.acquire_nowait()
        except anyio.WouldBlock:
            await JSONResponse({'error':'MCP busy; retry reads later; inspect jobs before retrying submissions'},status_code=503,headers={'Cache-Control':'no-store'})(scope,receive,send)
            return
        try:
            await self.mcp_app(scope,receive,send)
        finally:
            self.limit.release()


def install_mcp(app,cfg):
    # Validate key before loading SDK. Never reuse REST administrator key.
    secret=key(cfg.mcp_http_key)
    settings=Settings('http://localhost',key(cfg.api_key),enable_generation=cfg.mcp_enable_generation,http_key=secret,allowed_hosts=mcp_hosts(cfg.mcp_allowed_hosts))
    if secret==settings.hub_key:
        raise HubError('Use a separate MCP HTTP key, not the Hub key.')
    sdk_app=build_sdk_app(settings,InternalRESTTransport(app))
    guarded=PrivateHTTP(sdk_app,settings)
    # Compose lifespans: the existing jobs dispatcher must remain running.
    # SDK ASGI lifespan is not invoked automatically when routing a sub-app.
    prior=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(parent):
        async with prior(parent) as state:
            async with sdk_app.router.lifespan_context(sdk_app) as sdk_state:
                yield {**(state or {}), **(sdk_state or {})}
    app.router.lifespan_context=lifespan
    app.add_middleware(MCPDispatch,mcp_app=guarded)
