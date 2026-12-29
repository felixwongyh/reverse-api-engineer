"""BidderWeb client.

Status: the portal only answers Malaysian IPs, so the parsers are still waiting on
captured markup (see README). What is implemented here is the part that does not
depend on the markup: the session, the postback payload and a page inspector that
reports what a capture actually contains.
"""

from __future__ import annotations

import re

from . import forms, parse
from .http import HttpClient

BASE = "https://elelong.kehakiman.gov.my/BidderWeb"

STATES = [
    "JOHOR",
    "KEDAH",
    "KELANTAN",
    "MELAKA",
    "NEGERI SEMBILAN",
    "PAHANG",
    "PERAK",
    "PERLIS",
    "PULAU PINANG",
    "SABAH",
    "SARAWAK",
    "SELANGOR",
    "TERENGGANU",
    "KUALA LUMPUR",
    "LABUAN",
    "PUTRAJAYA",
]


def absolute(target: str) -> str:
    if target.startswith("http"):
        return target
    return f"{BASE}/{target.lstrip('/')}"


class ElelongClient:
    def __init__(self, http: HttpClient | None = None, cookie: str | None = None) -> None:
        self.http = http or HttpClient(cookie=cookie)

    def fetch(self, target: str = "") -> str:
        return self.http.get(absolute(target))

    def page_info(self, target: str = "") -> dict:
        """Summarise a page: title, form action, hidden fields, selects, tables."""
        page = self.fetch(target)
        return {
            "url": absolute(target),
            "title": parse.title(page),
            "action": forms.form_action(page),
            "hidden": sorted(forms.hidden_fields(page)),
            "selects": _select_names(page),
            "tables": len(forms.grid_rows(page)),
            "bytes": len(page),
        }

    def dump(self, target: str = "") -> str:
        return self.fetch(target)


def _select_names(page: str) -> list[str]:
    return re.findall(r'<select\b[^>]*name="([^"]+)"', page, re.I)
