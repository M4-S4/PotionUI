"""Guards for user-supplied media: refuse active formats on upload, neuter them on serve.

Media is served from the app's own origin, so a file a browser renders as a
document (SVG, HTML, XML) runs its script with an admin's session when the
admin opens it. Uploads refuse those formats; the serve-side headers cover
files that were stored before the upload check existed.
"""

from pathlib import PurePath
from typing import Optional

from starlette.datastructures import MutableHeaders

# Formats a browser executes or renders as a document when opened directly.
ACTIVE_CONTENT_EXTENSIONS = frozenset({
    ".svg", ".svgz",
    ".html", ".htm", ".xhtml", ".xht", ".shtml",
    ".xml", ".xsl", ".xslt",
    ".js", ".mjs",
    ".pdf",
})

_ACTIVE_CONTENT_TYPE_MARKERS = ("svg", "html", "xml", "javascript", "ecmascript", "pdf")

UNTRUSTED_MEDIA_PATH_PREFIX = "/api/media/"

# `sandbox` without allow-scripts also blocks script in any document that
# slips through; image/media/style sources stay open so a file opened
# directly in a tab still displays.
UNTRUSTED_MEDIA_CSP = (
    "default-src 'none'; img-src 'self' data: blob:; media-src 'self' blob:; "
    "style-src 'unsafe-inline'; sandbox"
)

# Served inline: browsers render these as passive media, never as a document.
_PASSIVE_TYPE_PREFIXES = ("image/", "video/", "audio/", "model/")


def is_active_content_type(content_type: Optional[str]) -> bool:
    if not content_type:
        return False
    media_type = content_type.split(";", 1)[0].strip().lower()
    return any(marker in media_type for marker in _ACTIVE_CONTENT_TYPE_MARKERS)


def is_active_content_name(filename: Optional[str]) -> bool:
    if not filename:
        return False
    return PurePath(filename).suffix.lower() in ACTIVE_CONTENT_EXTENSIONS


def is_active_content_upload(filename: Optional[str], content_type: Optional[str]) -> bool:
    """Whether an upload claims a format a browser would run as a document."""
    return is_active_content_name(filename) or is_active_content_type(content_type)


def _served_inline_safely(content_type: str) -> bool:
    media_type = content_type.split(";", 1)[0].strip().lower()
    if not media_type or is_active_content_type(media_type):
        return False
    return media_type.startswith(_PASSIVE_TYPE_PREFIXES) or media_type == "application/json"


def _attachment_disposition(existing: Optional[str]) -> str:
    if existing:
        _, sep, params = existing.partition(";")
        if sep and params.strip():
            return f"attachment;{params}"
    return "attachment"


def harden_untrusted_media_headers(headers: MutableHeaders) -> None:
    headers["X-Content-Type-Options"] = "nosniff"
    headers["Content-Security-Policy"] = UNTRUSTED_MEDIA_CSP
    headers["Cross-Origin-Resource-Policy"] = "same-origin"
    if not _served_inline_safely(headers.get("content-type", "")):
        headers["Content-Disposition"] = _attachment_disposition(headers.get("content-disposition"))


class UntrustedMediaHeadersMiddleware:
    """Hardens every response under `/api/media/`, whichever route produced it."""

    def __init__(self, app, path_prefix: str = UNTRUSTED_MEDIA_PATH_PREFIX):
        self.app = app
        self.path_prefix = path_prefix

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope.get("path", "").startswith(self.path_prefix):
            await self.app(scope, receive, send)
            return

        async def send_hardened(message):
            if message["type"] == "http.response.start":
                harden_untrusted_media_headers(MutableHeaders(scope=message))
            await send(message)

        await self.app(scope, receive, send_hardened)
