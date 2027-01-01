"""ASP.NET WebForms plumbing: hidden fields, form actions, postback payloads."""

from __future__ import annotations

import html as htmllib
import re

HIDDEN_NAMES = (
    "__VIEWSTATE",
    "__VIEWSTATEGENERATOR",
    "__EVENTVALIDATION",
    "__RequestVerificationToken",
    "__VIEWSTATEENCRYPTED",
    "__EVENTTARGET",
    "__EVENTARGUMENT",
)

_INPUT = re.compile(r"<input\b[^>]*>", re.I)
_ATTR = re.compile(r'([\w:.-]+)\s*=\s*"([^"]*)"', re.S)
_FORM = re.compile(r"<form\b[^>]*>", re.I)


def attributes(tag: str) -> dict[str, str]:
    return {name.lower(): htmllib.unescape(value) for name, value in _ATTR.findall(tag)}


def hidden_fields(page: str) -> dict[str, str]:
    """Collect every hidden input, which is what a postback has to echo back."""
    fields: dict[str, str] = {}
    for tag in _INPUT.findall(page):
        attrs = attributes(tag)
        if (attrs.get("type") or "").lower() != "hidden":
            continue
        name = attrs.get("name") or attrs.get("id")
        if name:
            fields[name] = attrs.get("value") or ""
    return fields


def form_action(page: str) -> str | None:
    match = _FORM.search(page)
    if not match:
        return None
    return attributes(match.group(0)).get("action")


def select_options(page: str, name: str) -> list[tuple[str, str]]:
    """Return (value, label) pairs for a <select name=...> block."""
    pattern = re.compile(rf'<select\b[^>]*name="{re.escape(name)}"[^>]*>(.*?)</select>', re.I | re.S)
    match = pattern.search(page)
    if not match:
        return []
    options = []
    for value, label in re.findall(r'<option\b[^>]*value="([^"]*)"[^>]*>(.*?)</option>', match.group(1), re.I | re.S):
        options.append((htmllib.unescape(value), clean(label)))
    return options


def clean(value: str | None) -> str:
    if not value:
        return ""
    text = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", htmllib.unescape(text)).strip()


def postback(hidden: dict[str, str], event_target: str = "", event_argument: str = "", **values) -> dict:
    """Build the form payload a WebForms button click would send."""
    payload = dict(hidden)
    payload.setdefault("__EVENTTARGET", "")
    payload.setdefault("__EVENTARGUMENT", "")
    if event_target:
        payload["__EVENTTARGET"] = event_target
    if event_argument:
        payload["__EVENTARGUMENT"] = event_argument
    payload.update({key: value for key, value in values.items() if value is not None})
    return payload


def grid_rows(page: str, table_id: str | None = None) -> list[list[str]]:
    """Extract a <table> as rows of cell text (ASP.NET GridView friendly)."""
    pattern = rf'<table\b[^>]*id="{re.escape(table_id)}"[^>]*>(.*?)</table>' if table_id else r"<table\b[^>]*>(.*?)</table>"
    match = re.search(pattern, page, re.I | re.S)
    if not match:
        return []
    rows = []
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", match.group(1), re.I | re.S):
        cells = re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row, re.I | re.S)
        if cells:
            rows.append([clean(cell) for cell in cells])
    return rows
