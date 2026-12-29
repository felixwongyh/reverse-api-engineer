"""Extract the JSON blobs bidnow.my embeds in inline `<script>` tags."""

from __future__ import annotations

import json
import re
from typing import Any

_OPENERS = {"{": "}", "[": "]"}
_CLOSERS = {"}", "]"}


def js_var(html: str, name: str) -> Any:
    """Return the value assigned to `var <name> = {...}` / `[...]`, or None."""
    match = re.search(r"\bvar\s+" + re.escape(name) + r"\s*=\s*([\[{])", html)
    if not match:
        return None

    start = match.start(1)
    opener = match.group(1)
    closer = _OPENERS[opener]
    depth = 0
    quote: str | None = None
    escaped = False

    for index in range(start, len(html)):
        char = html[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in "\"'":
            quote = char
        elif char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return json.loads(html[start : index + 1])

    return None


def pagination(blob: Any) -> dict:
    """Normalise a Laravel paginator payload to a few plain fields."""
    if not isinstance(blob, dict):
        return {}
    return {
        "current_page": blob.get("current_page"),
        "last_page": blob.get("last_page"),
        "per_page": blob.get("per_page"),
        "total": blob.get("total"),
        "items": blob.get("data") or [],
    }
