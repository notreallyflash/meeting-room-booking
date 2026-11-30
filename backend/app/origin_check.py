"""Server-side cross-site request forgery (CSRF) protection: an Origin check.

The session cookie is SameSite=Lax, so browsers withhold it from cross-site
requests. That does not cover same-site origins (another subdomain of the same
company domain, or another port on localhost), whose requests do carry the
cookie, and a POST with no Content-Type needs no CORS preflight and is still
parsed as JSON. CORS only stops a page from reading the response; it does not
stop the request from running. This middleware is the actual protection.

For POST, PUT, PATCH and DELETE:

- an Origin header that is not exactly one of CORS_ORIGINS (already validated
  and written the way browsers send it) is refused with 403, before routing,
  authentication or reading the body. "Origin: null" is never allowed;
- a request without an Origin header is let through. Browsers always send Origin
  on these methods when the request is cross-origin, so its absence means a
  same-origin browser request or a non-browser client (curl, scripts, tests),
  neither of which can carry a forged browser session.

GET, HEAD and OPTIONS are never blocked: they change nothing, and OPTIONS
carries CORS preflights.

It sits outside CORS (only the security-headers middleware wraps it), so a
refused request gets no CORS headers at all, and its body is never read.
"""

from collections.abc import Iterable

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
FORBIDDEN_ORIGIN = "Cross-origin request refused."


class OriginCheckMiddleware:
    def __init__(self, app: ASGIApp, allowed_origins: Iterable[str]) -> None:
        self.app = app
        self.allowed_origins = frozenset(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in UNSAFE_METHODS:
            origins = [
                value.decode("latin-1")
                for name, value in scope.get("headers", [])
                if name.lower() == b"origin"
            ]
            # Every Origin header present must be allowed (a browser sends one).
            if origins and not all(origin in self.allowed_origins for origin in origins):
                response = JSONResponse({"detail": FORBIDDEN_ORIGIN}, status_code=403)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
