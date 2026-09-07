"""Reject oversized request bodies before anything reads them.

Checking the size inside the endpoint is too late. FastAPI parses the whole
multipart body -- spooling it to disk once it passes Starlette's in-memory
threshold -- *before* the endpoint function is entered, so an `upload.size`
check runs after the bytes have already been received and written. A client
can send gigabytes and have them land on disk before being told no.

This runs as raw ASGI middleware, ahead of that parsing:

- If Content-Length declares more than the limit, the response goes out
  without the body ever being received.
- A client can omit or understate Content-Length (chunked transfer), so the
  receive channel is also wrapped and the running total re-checked. Once the
  limit is crossed the request is answered and the application stops being
  fed, rather than being allowed to finish reading.
"""

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_TOO_LARGE = JSONResponse(
    {"detail": "request-body-too-large"},
    status_code=413,
)


class MaxBodySizeMiddleware:
    """Caps the number of body bytes any single request may deliver."""

    def __init__(self, app: ASGIApp, max_body_size: int) -> None:
        self.app = app
        self.max_body_size = max_body_size

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        content_length = Headers(scope=scope).get("content-length")
        if content_length is not None:
            try:
                declared = int(content_length)
            except ValueError:
                declared = 0
            if declared > self.max_body_size:
                await _TOO_LARGE(scope, receive, send)
                return

        received = 0
        limit_hit = False

        async def limited_receive() -> Message:
            nonlocal received, limit_hit
            message = await receive()
            if message["type"] != "http.request":
                return message

            received += len(message.get("body", b""))
            if received > self.max_body_size:
                limit_hit = True
                # Ending the stream stops the parser from waiting for bytes
                # that will never come; the 413 is sent by __call__ below.
                return {"type": "http.disconnect"}
            return message

        async def guarded_send(message: Message) -> None:
            # A response the application produced after the limit was hit is
            # discarded: the client gets the 413, not a half-parsed result.
            if limit_hit:
                return
            await send(message)

        await self.app(scope, limited_receive, guarded_send)

        if limit_hit:
            await _TOO_LARGE(scope, receive, send)
