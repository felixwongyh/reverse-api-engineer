"""Every message the bot sends is parsed as Telegram HTML.

An unknown tag ("<id>") is a hard 400 and the whole message is lost, which is
how a Praise Million lookup died in the wild. These tests keep that from
coming back: one scans the source for stray tags, one renders the views and
checks the markup is balanced and limited to tags Telegram knows.
"""

import ast
import pathlib
import re
import unittest

from auctionnetwork_cli.tg import ui

ALLOWED = ("b", "i", "u", "s", "code", "pre", "a", "tg-spoiler")
TAG = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9-]*)((?:\s[^<>]*)?)>")
STRAY = re.compile(r"<(?![/]?(?:" + "|".join(ALLOWED) + r")(?:\s[^<>]*)?>)[^<>]*>")


def problems(text: str) -> list[str]:
    """Unbalanced or unknown tags, in the order they appear."""
    found, stack = [], []
    for match in TAG.finditer(text):
        closing, name = match.group(1), match.group(2).lower()
        if name not in ALLOWED:
            found.append(f"unknown tag <{name}>")
        elif closing:
            if not stack or stack[-1] != name:
                found.append(f"unexpected </{name}>")
            else:
                stack.pop()
        else:
            stack.append(name)
    found += [f"unclosed <{name}>" for name in stack]
    return found


class ViewMarkupTest(unittest.TestCase):
    LOT = {
        "property_id": 227984,
        "address": ", Jazz Suites 4 Apartment, Jalan Wan Alwi, 93350 Kuching, Sarawak",
        "reserved_price": 300000,
        "auction_date": "2027-01-11",
        "auction_time": "11:00",
    }

    def check(self, text: str) -> None:
        self.assertEqual(problems(text), [], text)
        self.assertEqual(STRAY.findall(text), [], text)

    def test_praise_view_with_no_match_is_valid_html(self):
        body, _markup = ui.praise_view(self.LOT, [])
        self.check(body)

    def test_praise_view_with_a_match_is_valid_html(self):
        match = {
            "ref": "AMB-270106-1100",
            "url": "https://praisemillion.com/events/1",
            "score": 0.9,
            "auction_date": "2027-01-06",
            "auction_time": "11:00",
            "reserve_price": 250000,
            "address": "Jazz Suites",
        }
        body, _markup = ui.praise_view(self.LOT, [match])
        self.check(body)

    def test_cross_view_is_valid_html(self):
        rows = [
            {
                "source": "rajan",
                "label": "Rajan Auctioneers",
                "mode": "address",
                "note": None,
                "status": "ok",
                "error": None,
                "seconds": 1.0,
                "hits": [
                    {
                        "source": "rajan",
                        "ref": "3923",
                        "score": 1.0,
                        "strength": "strong",
                        "unit": None,
                        "units": [],
                        "title": "TERRACE <b>house</b>",
                        "address": "Unit MK2-01-10, Arte Mont Kiara",
                        "price": 580000,
                        "when": "2027-01-11",
                        "bank": "MBB",
                        "url": "https://example.test/3923",
                        "pos_url": None,
                    }
                ],
            }
        ]
        body, _markup = ui.cross_view(self.LOT, rows)
        self.check(body)

    def test_menu_and_prompts_are_valid_html(self):
        from auctionnetwork_cli import session as cookies

        for text, _markup in (
            ui.main_menu(),
            ui.main_menu(cookie_hint=True, login_hint=True),
            ui.cross_prompt(),
            ui.login_chooser(),
        ):
            self.check(text)
        for site in (cookies.AN_STORE.site, cookies.NCM_STORE.site):
            self.assertNotIn("<", ui.login_menu(site)["inline_keyboard"][0][0]["url"])
        for store in (cookies.AN_STORE, cookies.NCM_STORE):
            self.check(ui.login_help(store.site))
            self.check(ui.firefox_missing(store.site))

    def test_an_ampersand_is_escaped_exactly_once(self):
        lot = dict(self.LOT, address="A & B, Jalan C")
        rows = [{"source": "rajan", "label": "Rajan", "status": "empty", "note": None, "hits": []}]
        body, _markup = ui.cross_view(lot, rows)
        self.assertIn("A &amp; B", body)
        self.assertNotIn("&amp;amp;", body)

    def test_alert_view_escapes_the_listing_fields(self):
        alerts = [
            {
                "type": "new",
                "token": "abc123",
                "item": {
                    "reserved_price": 300000,
                    "auction_date": "2027-01-11",
                    "state": "Selangor",
                    "subtype": "<i>Terrace</i>",
                    "address": "No. 1 <b>evil</b> & Co",
                    "slug": "x",
                },
            }
        ]
        body, _markup = ui.alert_view("Mont Kiara", alerts)
        self.assertNotIn("<b>evil</b>", body)
        self.assertNotIn("<i>Terrace</i>", body)
        self.assertIn("&lt;b&gt;evil&lt;/b&gt;", body)

    def test_button_texts_are_not_html(self):
        import json

        from auctionnetwork_cli import session as cookies

        payloads = [ui.main_menu()[1], ui.login_chooser()[1]]
        payloads += [ui.login_menu(site) for site in (cookies.AN_STORE.site, cookies.NCM_STORE.site)]
        for payload in payloads:
            for row in payload["inline_keyboard"]:
                for button_ in row:
                    self.assertNotIn("<", button_["text"])
                    self.assertNotIn(">", button_["text"])


class SourceScanTest(unittest.TestCase):
    """Static sweep: any literal in ui.py/bot.py with a stray "<" fails."""

    def test_no_stray_tags_in_the_sources(self):
        root = pathlib.Path(ui.__file__).parent
        offenders = []
        for name in ("ui.py", "bot.py"):
            tree = ast.parse((root / name).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    for match in STRAY.finditer(node.value):
                        offenders.append(f"{name}:{node.lineno}: {match.group(0)!r}")
        self.assertEqual(offenders, [])

    def test_the_scanner_would_have_caught_the_praise_bug(self):
        self.assertTrue(STRAY.findall("他们的 /events/<id> 在 Disallow 里"))
        self.assertEqual(STRAY.findall("<b>ok</b> <code>x</code>"), [])
        self.assertEqual(problems("<b>ok</b> <code>x</code>"), [])
        self.assertTrue(problems("<b>never closed"))
