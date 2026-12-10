"""Browser protections and request limits, applied to every response."""

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

MAX_BODY_BYTES = 100_000  # a 1,000-point flood outline is well under this

HEADERS = {
    # Everything the page needs comes from this server.
    "Content-Security-Policy": "; ".join([
        "default-src 'none'",
        "script-src 'self'",
        "worker-src 'self'",
        "style-src 'self'",
        "font-src 'self' data:",
        "img-src 'self' data: blob:",
        "connect-src 'self'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    # Browsers ignore this over plain http, so it is safe on a laptop.
    "Strict-Transport-Security": "max-age=31536000",
}


class Protection:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_protected(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(HEADERS)
            await send(message)

        refusal = self._refuse(Headers(scope=scope))
        await (refusal or self.app)(scope, receive, send_protected)

    @staticmethod
    def _refuse(headers: Headers) -> JSONResponse | None:
        if "transfer-encoding" in headers:  # size unknown until it has all arrived
            return JSONResponse({"detail": "Send a Content-Length."}, 411)
        if int(headers.get("content-length", 0)) > MAX_BODY_BYTES:
            return JSONResponse({"detail": "That request is too large."}, 413)
        return None


def same_site(headers: Headers) -> bool:
    """Live updates are only for our own page, not for other sites a visitor has open."""
    origin = headers.get("origin")
    return origin is None or origin.split("://")[-1] == headers.get("host")
