"""Serves the built React app (frontend/dist) from the API's own origin.

Used for hosted deployment, where one web service answers both the web app and
/api/v1, so the session cookie stays first-party and SameSite=Lax. In local
development Vite serves the frontend and this is not installed.

It is installed as the router's fallback (Router.default), which Starlette calls
only when no route matched the path at all. So:

- every API route keeps its own behaviour, including 405 for a wrong method;
- an unknown /api/... path (any method) gets FastAPI's usual JSON 404, never
  the web app's page;
- GET and HEAD for a file in the build answer that file; for anything else that
  looks like a page (/login, /bookings, /register/complete, ...) they answer
  index.html and the React router takes over. A missing file (a path whose last
  segment has an extension, like /assets/old.js) is a 404, not index.html, so a
  stale script reference fails clearly instead of being parsed as HTML;
- other methods on non-API paths get the usual JSON 404.

The registration link carries its token in the URL fragment (#...), which
browsers never send, so the token never reaches this code or the access log.

Paths are resolved and must stay inside the build folder, so ../ sequences,
encoded or not, absolute paths and symbolic links pointing outside are refused.
"""

import mimetypes
from pathlib import Path, PurePosixPath

from starlette.exceptions import HTTPException
from starlette.responses import FileResponse
from starlette.routing import Router
from starlette.types import ASGIApp, Receive, Scope, Send

API_PREFIX = "/api"

# Explicit types for what a Vite build contains: with X-Content-Type-Options:
# nosniff a wrong type (Windows' registry can map .js to text/plain) breaks the app.
MEDIA_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".map": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
    ".webmanifest": "application/manifest+json",
}

# The web app loads only its own scripts, styles, images and API. React sets
# inline styles through the DOM (element.style), which style-src does not govern.
CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        "img-src 'self' data:",
        "font-src 'self'",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)

# Added to every web-app response; the security-headers middleware still adds
# nosniff (and Cache-Control where none is set below) as for the API.
FRONTEND_HEADERS = {
    "Content-Security-Policy": CONTENT_SECURITY_POLICY,
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
}

# Vite puts content-hashed files in /assets: a new build gives new names, so they
# can be cached for good. index.html and everything else must be revalidated, or
# a browser could keep running an old build against a new API.
IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "no-cache"


def _media_type(path: Path) -> str | None:
    return MEDIA_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0]


class FrontendFallback:
    """ASGI fallback for the router: see the module docstring."""

    def __init__(self, dist_dir: Path, not_found: ASGIApp) -> None:
        self.dist = dist_dir.resolve()
        self.index = self.dist / "index.html"
        self.not_found = not_found

    def _resolve(self, url_path: str) -> Path | None:
        """The file inside the build for this URL path, or None."""
        if "\x00" in url_path or "\\" in url_path:
            return None
        relative = PurePosixPath(url_path.lstrip("/"))
        if relative.is_absolute() or ".." in relative.parts:
            return None
        candidate = (self.dist / relative).resolve()
        if not candidate.is_relative_to(self.dist) or not candidate.is_file():
            return None
        return candidate

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path: str = scope.get("path", "")
        is_api = path == API_PREFIX or path.startswith(API_PREFIX + "/")
        if scope["type"] != "http" or is_api or scope["method"] not in ("GET", "HEAD"):
            await self.not_found(scope, receive, send)
            return

        found = self._resolve(path)
        if found is None:
            last_segment = path.rstrip("/").rsplit("/", 1)[-1]
            if "." in last_segment or "\x00" in path or "\\" in path:
                # A file that is not there (or a path that is not acceptable): 404.
                raise HTTPException(status_code=404)
            found = self.index  # a page of the single-page app

        headers = dict(FRONTEND_HEADERS)
        under_assets = found.parent == self.dist / "assets"
        headers["Cache-Control"] = IMMUTABLE if under_assets else REVALIDATE
        response = FileResponse(found, media_type=_media_type(found), headers=headers)
        await response(scope, receive, send)


def install_frontend(router: Router, dist_dir: Path) -> None:
    """Serve the build in `dist_dir` for paths no route matched (see module docstring)."""
    router.default = FrontendFallback(dist_dir, router.not_found)
