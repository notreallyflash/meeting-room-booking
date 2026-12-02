"""Security headers on every API response.

- X-Content-Type-Options: nosniff
    Browsers use the declared Content-Type and never guess, so a JSON answer
    that echoes user text cannot be treated as HTML or script.
- Cache-Control: no-store
    Answers carry employee data and depend on the session cookie; no browser
    or intermediate cache should keep them.
- Content-Security-Policy: frame-ancestors 'none'
    No other site may load an API page (such as the /docs page) in a frame.

It is the outermost middleware, so the headers also reach answers made by the
other middleware: the Origin check's 403, the body limit's 413/400 and CORS
preflight replies. A header a response already set is left as it is.

HSTS is off by default: it belongs on the TLS-terminating reverse proxy (see
README, "Production deployment checklist"). Where that proxy cannot be
configured (Render), HSTS_SECONDS > 0 makes this middleware send it instead.
Unhandled exceptions are answered by Starlette's ServerErrorMiddleware, which
sits outside all user middleware, so a bare 500 does not get these headers.
"""

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "frame-ancestors 'none'",
}


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, hsts_seconds: int = 0) -> None:
        self.app = app
        self.headers = dict(SECURITY_HEADERS)
        if hsts_seconds > 0:
            self.headers["Strict-Transport-Security"] = f"max-age={hsts_seconds}"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in self.headers.items():
                    if name not in headers:
                        headers.append(name, value)
            await send(message)

        await self.app(scope, receive, send_with_headers)
