import logging
import secrets
import time

from starlette.datastructures import MutableHeaders

log = logging.getLogger("linkguard.requests")

_CSP = ("default-src 'self'; style-src 'self'; img-src 'self'; object-src 'none'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


class RequestContextMiddleware:
    # plain ASGI, BaseHTTPMiddleware is noticeably slower on redirects

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_id = secrets.token_hex(8)
        started = time.perf_counter()
        status = 500

        async def send_with_headers(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
                if scope["path"] != "/api/docs":  # Swagger UI loads from a CDN
                    headers["Content-Security-Policy"] = _CSP
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            elapsed = time.perf_counter() - started
            # route template, otherwise every short code becomes its own metric
            route = getattr(scope.get("route"), "path", "unmatched")
            scope["app"].state.services.metrics.requests.labels(scope["method"], route, status).observe(elapsed)
            log.info("request", extra={
                "request_id": request_id, "method": scope["method"], "route": route,
                "status": status, "duration_ms": round(elapsed * 1000, 2)})
