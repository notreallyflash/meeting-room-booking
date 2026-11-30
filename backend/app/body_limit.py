"""Request body size limit, enforced as the body arrives.

Two checks, both before anything parses the body:

1. A declared Content-Length larger than the limit is refused straight away,
   without reading any of the body. A malformed one (not a plain number, or
   repeated with different values) is refused as a bad request.
2. Every body chunk is counted as it is received, and the request is refused as
   soon as the running total passes the limit. This covers a missing
   Content-Length (chunked transfer), and one that understates the real size.

At most one chunk beyond the limit is ever held in memory. Chunks are passed on
unchanged, so handlers see exactly the body the client sent.

When the limit is passed mid-body, the wrapped receive() raises an HTTPException
(413). FastAPI re-raises HTTPExceptions met while reading a body, so the client
gets the project's usual {"detail": "..."} response instead of a 500.
"""

from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

TOO_LARGE = "Request body is too large."
BAD_LENGTH = "Invalid Content-Length header."


class RequestBodyLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self._max_digits = str(max_bytes)  # for comparing declared lengths as text

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declared = _declared_length(scope)
        if declared is _MALFORMED:
            await _respond(scope, receive, send, 400, BAD_LENGTH)
            return
        if declared is not None and _exceeds(declared, self._max_digits):
            await _respond(scope, receive, send, 413, TOO_LARGE)
            return

        received = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise HTTPException(413, TOO_LARGE)
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except HTTPException as exc:
            # Normally FastAPI turns the 413 into a response itself. This catches a
            # body read outside FastAPI's request parsing, so it never becomes a 500.
            if exc.status_code != 413 or response_started:
                raise
            await _respond(scope, receive, send, 413, TOO_LARGE)


class _Malformed:
    pass


_MALFORMED = _Malformed()


def _declared_length(scope: Scope) -> str | None | _Malformed:
    """The declared body length as a decimal string without leading zeros.

    None if not declared, or _MALFORMED. It is deliberately never converted to
    int: a client can send any number of digits, and very long digit strings can
    exceed Python's integer-conversion limit and raise.
    """
    values = [
        value.decode("latin-1").strip()
        for name, value in scope.get("headers", [])
        if name.lower() == b"content-length"
    ]
    if not values:
        return None
    # Repeated headers may arrive as separate lines or comma-joined.
    parts = [part.strip() for value in values for part in value.split(",")]
    if not all(part.isascii() and part.isdigit() for part in parts) or len(set(parts)) != 1:
        return _MALFORMED
    return parts[0].lstrip("0") or "0"


def _exceeds(digits: str, limit_digits: str) -> bool:
    """Whether one non-negative decimal (no leading zeros) is larger than another.

    More digits means larger; with the same number of digits, the string order
    is the numeric order. Works for any length, with no int conversion.
    """
    if len(digits) != len(limit_digits):
        return len(digits) > len(limit_digits)
    return digits > limit_digits


async def _respond(scope: Scope, receive: Receive, send: Send, status: int, detail: str) -> None:
    await JSONResponse({"detail": detail}, status_code=status)(scope, receive, send)
