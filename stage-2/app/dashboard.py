"""The dashboard page and its assets: files under app/static, without a token."""

import os
from urllib.parse import unquote

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "static"))
_ASSETS = "/dashboard/assets/"
_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}


def serve(target):
    """(bytes, content type) for a dashboard path, or None if there is no file."""
    path = target.partition("?")[0]
    if path == "/dashboard":
        names = ["dashboard.html"]
    elif path.startswith(_ASSETS):
        names = [unquote(part) for part in path[len(_ASSETS):].split("/")]
    else:
        return None
    # No segment may climb, be empty, or hide a separator behind an escape.
    for name in names:
        if name in ("", ".", "..") or any(c in name for c in "/\\\0"):
            return None
    full = os.path.realpath(os.path.join(ROOT, *names))
    if not full.startswith(ROOT + os.sep):
        return None
    try:
        with open(full, "rb") as handle:
            data = handle.read()
    except OSError:
        return None
    extension = os.path.splitext(full)[1].lower()
    return data, _TYPES.get(extension, "application/octet-stream")
