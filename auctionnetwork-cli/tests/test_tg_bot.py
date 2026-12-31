import contextlib
import json
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from auctionnetwork_cli.tg import ui
from auctionnetwork_cli.tg.api import TelegramError
from auctionnetwork_cli.tg.bot import AuctionNetworkBot, _shift_month
from auctionnetwork_cli.tg.watch import describe

HERITAGE_POS = "https://www.heritageauctioneers.my/assets/uploads/pos/2245-1796278534.pdf"
PALMA_POS = "https://palma.bidnow.my/files/upload/ap/294224/pos_file/20261230_173906%2032992.pdf"
PAH_POS = "https://ebid.auctions.com.my/AuctionBackend/asset-property/pub/download-property-pos-file?uuid=8d28e4b5-966b-4c03-a17d-70bf47f20579"


def make_item(index, price=250000.0, date="2027-01-28", **overrides):
    item = {
        "slug": f"demo-property-{index}",
        "url": f"https://www.auctionnetwork.com.my/properties/demo-property-{index}",
        "address": f"{index} Jalan Demo, 43000 Kajang, Selangor",
        "subtype": "Double Storey Terrace House",
        "reserved_price": price,
        "auction_date": date,
        "auction_date_label": "28th January 2027 (Thurs)",
        "auction_time": "11:00",
        "tenure": "Freehold",
        "land_area": 1400.0,
        "land_area_unit": "sq. ft.",
        "state": "Selangor",
        "status": "Active",
        "photos": [],
    }
    item.update(overrides)
    return item


def make_detail(index=0, **overrides):
    detail = make_item(index)
    detail.update(
        {
            "property_id": 227984 + index,
            "property_type": "Terrace / Link / Townhouse",
            "listing_type": "Auction",
            "photos": [f"https://example.test/{index}.jpg"],
            "previous_auctions": [
                {"auction_date": "2026-08-18", "auction_date_label": "18th August 2026 (Tues)", "reserved_price": None}
            ],
            "premium_gated": True,
            "documents_gated": True,
        }
    )
    detail.update(overrides)
    return detail


class FakeClient:
    def __init__(self):
        self.items = [make_item(index) for index in range(5)]
        self.total = 7
        self.search_calls = []
        self.detail_calls = []
        self.fair_calls = []
        self.fair_months = []
        self.photo_url = "https://example.test/0.jpg"
        self.documents = []
        self.http = self

    # search
    def search(self, page=1, **filters):
        self.search_calls.append((page, filters))
        if page == 1:
            items = self.items[:5]
        elif page == 2:
            items = self.items[5:]
        else:
            items = []
        return {
            "items": list(items),
            "total": self.total,
            "last_page": 2,
            "current_page": page,
        }

    # detail
    def detail(self, target):
        self.detail_calls.append(target)
        slug = target if isinstance(target, str) else str(target)
        return make_detail(
            0,
            slug=slug,
            url=f"https://www.auctionnetwork.com.my/properties/{slug}",
            photos=[self.photo_url],
            documents=self.documents,
        )

    def resolve_url(self, target):
        return f"https://www.auctionnetwork.com.my/properties/{target}"

    # lookup
    def states(self):
        return ["Johor", "Penang", "Selangor"]

    def categories(self):
        return ["Apartment/ Condo/ SOHO", "Terrace / Link / Townhouse"]

    # fairs
    def fairs(self, month=None, day=None):
        self.fair_months.append((month, day))
        return {
            "month": "January 2027" if month in (None, "2027-01") else "March 2027",
            "fairs": [
                {
                    "slug": "270111-rajanmbb",
                    "url": "https://www.auctionnetwork.com.my/auction-fairs/270111-rajanmbb",
                    "date": "2027-01-11",
                    "time": "14:30",
                    "date_label": "11th January 2027 (Mon), 2.30PM",
                    "venue": "Via Online Bidding at www.rajanauctioneers.com",
                    "auctioneer": "Rajan Auctioneers Sdn. Bhd. 03-33749312/013-3040060",
                    "bank": "Malayan Banking Berhad - MBB",
                    "properties_url": "https://www.auctionnetwork.com.my/explore?auction_fair=270111-rajanmbb",
                    "flyers": [{"url": "https://example.test/f.jpg", "name": "f.jpg"}],
                }
            ],
        }

    def fair(self, target):
        self.fair_calls.append(target)
        return {
            "slug": "270111-rajanmbb",
            "url": "https://www.auctionnetwork.com.my/auction-fairs/270111-rajanmbb",
            "title": "270111 - RAJANMBB",
            "date": "2027-01-11",
            "time": "14:30",
            "date_label": "11th January 2027 (Mon), 2.30PM",
            "venue": "Via Online Bidding at www.rajanauctioneers.com",
            "auctioneer": "Rajan Auctioneers Sdn. Bhd. 03-33749312/013-3040060",
            "bank": "Malayan Banking Berhad - MBB",
            "properties": [
                {
                    "slug": "demo-property-0",
                    "url": "https://www.auctionnetwork.com.my/properties/demo-property-0",
                    "address": "Arte Mont Kiara, Kuala Lumpur",
                    "property_type": "Apartment/ Condo/ SOHO",
                    "reserved_price": 580000.0,
                    "auction_date": "2027-01-11",
                }
            ],
            "flyers": [{"url": "https://example.test/f.jpg", "name": "f.jpg"}],
        }

    def calendar(self, month=None):
        return [
            {"date": "2027-01-04", "day": 4, "count": 2},
            {"date": "2027-01-05", "day": 5, "count": 15},
        ]

    # download
    def get_bytes(self, url, params=None):
        return b"\xff\xd8fake"


class FakeApi:
    def __init__(self):
        self.messages = []
        self.edits = []
        self.callbacks = []
        self.documents = []
        self.photos = []
        self.deleted = []
        self.upload = b""
        self.fail_delete = False

    def send_message(self, chat_id, text, markup=None, preview=False):
        self.messages.append({"chat_id": chat_id, "text": text, "markup": markup})
        return {"message_id": len(self.messages)}

    def edit_message_text(self, chat_id, message_id, text, markup=None):
        self.edits.append({"chat_id": chat_id, "message_id": message_id, "text": text, "markup": markup})
        return True

    def answer_callback(self, callback_id, text=None, alert=False):
        self.callbacks.append({"id": callback_id, "text": text})
        return True

    def send_document(self, chat_id, filename, content, caption=None, markup=None, content_type="application/pdf"):
        self.documents.append(
            {"chat_id": chat_id, "filename": filename, "content": content, "caption": caption, "content_type": content_type}
        )
        return {"message_id": 99}

    def send_photo(self, chat_id, photo, caption=None, markup=None):
        self.photos.append({"chat_id": chat_id, "photo": photo, "caption": caption})
        return {"message_id": 98}

    def delete_message(self, chat_id, message_id):
        if self.fail_delete:
            raise TelegramError("Bad Request: message can't be deleted")
        self.deleted.append((chat_id, message_id))
        return True

    def get_file(self, file_id):
        return {"file_id": file_id, "file_path": f"documents/{file_id}.txt"}

    def download_file(self, file_path):
        return self.upload

    def last_text(self):
        return (self.edits or self.messages)[-1]["text"]

    def last_markup(self):
        return (self.edits or self.messages)[-1]["markup"]


def callback_data(markup):
    return [
        button["callback_data"]
        for row in (markup or {}).get("inline_keyboard", [])
        for button in row
        if "callback_data" in button
    ]


def button_texts(markup):
    return [
        button["text"]
        for row in (markup or {}).get("inline_keyboard", [])
        for button in row
    ]


def url_data(markup):
    return [
        button["url"]
        for row in (markup or {}).get("inline_keyboard", [])
        for button in row
        if "url" in button
    ]


class BotHarness(unittest.TestCase):
    def setUp(self):
        self.api = FakeApi()
        self.client = FakeClient()
        self.state = Path(tempfile.mkdtemp()) / "watches.json"
        self.bot = AuctionNetworkBot(self.api, self.client, state_path=self.state)

    def message(self, text, chat_id=42, message_id=None):
        payload = {"chat": {"id": chat_id}, "text": text}
        if message_id is not None:
            payload["message_id"] = message_id
        self.bot.handle_update({"update_id": 1, "message": payload})

    def callback(self, data, chat_id=42, message_id=10):
        self.bot.handle_update(
            {
                "update_id": 2,
                "callback_query": {
                    "id": "cb",
                    "data": data,
                    "message": {"message_id": message_id, "chat": {"id": chat_id}},
                },
            }
        )

    def install_cross(self, **clients):
        self.bot.cross_clients = lambda: clients


class BotTest(BotHarness):
    def test_start_shows_menu(self):
        self.message("/start")
        self.assertIn("Auction Network 拍卖助手", self.api.messages[-1]["text"])
        self.assertIn("fa", callback_data(self.api.messages[-1]["markup"]))

    def test_text_search_uses_keyword_filter(self):
        self.message("Klang")
        self.assertEqual(self.client.search_calls[0][1], {"q": "Klang"})
        self.assertIn("共 <b>7</b> 条", self.api.messages[-1]["text"])

    def test_search_paging(self):
        self.message("/search Klang")
        key = self.bot.store.create({}, self.client).key
        # use the key of the search the bot actually created
        key = next(iter(self.bot.store._searches))
        self.callback(f"l:{key}:5")
        self.assertEqual(self.client.search_calls[-1][0], 2)

    def test_open_detail_from_list(self):
        self.message("/search")
        key = next(iter(self.bot.store._searches))
        self.callback(f"d:{key}:0:0")
        text = self.api.edits[-1]["text"]
        self.assertIn("Property #227984", text)
        datas = callback_data(self.api.edits[-1]["markup"])
        self.assertTrue(any(data.startswith("ph:") for data in datas))
        self.assertTrue(any(data.startswith("h:") for data in datas))
        self.assertIn(f"l:{key}:0", datas)

    def test_token_detail_and_history_and_photos(self):
        self.message("/show demo-property-0")
        token = callback_data(self.api.messages[-1]["markup"])[0].split(":")[1]
        self.callback(f"u:{token}")
        self.assertIn("Property #227984", self.api.edits[-1]["text"])
        self.callback(f"h:{token}")
        self.assertIn("历史拍卖", self.api.edits[-1]["text"])
        self.callback(f"ph:{token}")
        self.assertEqual(self.api.photos[-1]["photo"], "https://example.test/0.jpg")

    def test_webp_photo_is_sent_as_document(self):
        self.client.photo_url = "https://example.test/0.webp"
        self.message("/show demo-property-0")
        token = callback_data(self.api.messages[-1]["markup"])[0].split(":")[1]
        self.callback(f"ph:{token}")
        self.assertEqual(self.api.photos, [])
        self.assertEqual(self.api.documents[-1]["content_type"], "image/webp")
        self.assertTrue(self.api.documents[-1]["filename"].endswith(".webp"))

    def test_documents_are_sent_as_pdf(self):
        self.client.documents = [
            {
                "url": "https://www.auctionnetwork.com.my/storage/documents/POS_KLM26000001.pdf",
                "name": "POS_KLM26000001.pdf",
                "label": "Proclamation of Sale",
            }
        ]
        self.message("/show demo-property-0")
        datas = callback_data(self.api.messages[-1]["markup"])
        self.assertTrue(any(data.startswith("dc:") for data in datas))
        token = [data for data in datas if data.startswith("dc:")][0].split(":")[1]
        self.callback(f"dc:{token}")
        self.assertEqual(len(self.api.documents), 1)
        self.assertEqual(self.api.documents[0]["filename"], "demo-property-0-POS_KLM26000001.pdf")
        self.assertEqual(self.api.documents[0]["content_type"], "application/pdf")

    def test_gated_documents_explain_the_wall(self):
        self.message("/show demo-property-0")
        datas = callback_data(self.api.messages[-1]["markup"])
        self.assertFalse(any(data.startswith("dc:") for data in datas))
        token = [data for data in datas if data.startswith("h:")][0].split(":")[1]
        self.callback(f"dc:{token}")
        self.assertEqual(self.api.documents, [])
        self.assertIn("没有可下载的文件", self.api.callbacks[-1]["text"])

    def ehsan_hit(self):
        return {
            "ref": "RHB6141",
            "url": "https://www.ehsanauctioneers.com/Page/projectDetails/RHB6141",
            "address": "UNIT NO. A-20-22, RESIDENSI BUKIT TIARA, 43300 SERI KEMBANGAN",
            "reserve_price": 300000.0,
            "auction_date": "2027-01-05",
            "auction_time": "15:30",
            "bank": "RHB BANK BERHAD",
            "borrower": "MOHD SYAFIQ BIN ABDUL",
            "auction_venue": "PJ LAND OFFICE",
            "score": 1.0,
        }

    def install_ehsan(self, matches):
        class FakeEhsan:
            def find(self, address, limit=3):
                return matches

        self.bot.ehsan = FakeEhsan()

    def test_ehsan_button_cross_checks_public_data(self):
        self.install_ehsan([self.ehsan_hit()])
        self.message("/show demo-property-0")
        datas = callback_data(self.api.messages[-1]["markup"])
        self.assertTrue(any(data.startswith("e:") for data in datas))
        token = [data for data in datas if data.startswith("e:")][0].split(":")[1]
        self.callback(f"e:{token}")
        text = self.api.edits[-1]["text"]
        self.assertIn("Ehsan", text)
        self.assertIn("RHB6141", text)
        self.assertIn("MOHD SYAFIQ BIN ABDUL", text)
        self.assertIn("PJ LAND OFFICE", text)
        self.assertIn("POS", text)

    def test_ehsan_command_without_match_says_so(self):
        self.install_ehsan([])
        self.message("/ehsan demo-property-0")
        self.assertIn("没有匹配", self.api.messages[-1]["text"])

    def test_ehsan_command_needs_target(self):
        self.message("/ehsan")
        self.assertIn("用法", self.api.messages[-1]["text"])

    def rajan_hit(self, **overrides):
        entry = {
            "ref": "3928",
            "url": "https://www.rajanauctioneers.com/viewdetails.php?Id=3928",
            "address": "No. 32, Jalan Eco Forest 1/1B, Eco Forest, 43500 Semenyih, Selangor Darul Ehsan.",
            "reserve_price": 650000.0,
            "auction_date": "2027-01-05",
            "auction_time": "15:00",
            "property_type": "DOUBLE STOREY",
            "score": 1.0,
        }
        entry.update(overrides)
        return entry

    def install_rajan(self, matches, detail=None):
        test = self

        class FakeHttp:
            def get_bytes(self, url):
                test.rajan_bytes = url
                return b"%PDF-1.4 fake"

        class FakeRajan:
            http = FakeHttp()

            def find(self, address, limit=3):
                return matches

            def property(self, target):
                if detail is None:
                    from auctionnetwork_cli.client import NotFound

                    raise NotFound("no detail")
                return detail

        self.bot.rajan = FakeRajan()

    def test_rajan_button_shows_bank_and_pos(self):
        self.install_rajan(
            [self.rajan_hit()],
            detail={
                "ref": "3928",
                "address": "No. 32, Jalan Eco Forest 1/1B, 43500 Semenyih",
                "bank": "RHB BANK BERHAD",
                "borrower": "NG SAY HUAT",
                "auction_venue": "VIA ONLINE BIDDING",
                "pos_url": "https://www.rajanauctioneers.com/images/proclaim/x.pdf",
                "pos_filename": "x.pdf",
            },
        )
        self.message("/show demo-property-0")
        datas = callback_data(self.api.messages[-1]["markup"])
        self.assertTrue(any(data.startswith("r:") for data in datas))
        token = [data for data in datas if data.startswith("r:")][0].split(":")[1]
        self.callback(f"r:{token}")
        text = self.api.edits[-1]["text"]
        self.assertIn("RHB BANK BERHAD", text)
        self.assertIn("NG SAY HUAT", text)
        datas = callback_data(self.api.edits[-1]["markup"])
        self.assertIn("rp:3928", datas)

    def test_rajan_pos_button_sends_pdf(self):
        self.install_rajan(
            [self.rajan_hit()],
            detail={
                "ref": "3928",
                "address": "No. 32, Jalan Eco Forest 1/1B",
                "pos_url": "https://www.rajanauctioneers.com/images/proclaim/x.pdf",
                "pos_filename": "x.pdf",
            },
        )
        self.callback("rp:3928")
        self.assertEqual(len(self.api.documents), 1)
        self.assertTrue(self.api.documents[0]["filename"].startswith("rajan-3928-"))
        self.assertEqual(self.api.documents[0]["content_type"], "application/pdf")

    def test_rajan_command_without_match(self):
        self.install_rajan([])
        self.message("/rajan demo-property-0")
        self.assertIn("没有匹配", self.api.messages[-1]["text"])

    def test_rajan_command_needs_target(self):
        self.message("/rajan")
        self.assertIn("用法", self.api.messages[-1]["text"])

    def install_vision(self, matches, detail=None):
        test = self

        class FakeHttp:
            def get_bytes(self, url):
                test.vision_bytes = url
                return b"%PDF-1.7 fake"

        class FakeVision:
            http = FakeHttp()

            def find(self, address, limit=3):
                return matches

            def property(self, target):
                if detail is None:
                    from auctionnetwork_cli.client import NotFound

                    raise NotFound("no detail")
                return detail

        self.bot.vision = FakeVision()

    def vision_hit(self, **overrides):
        entry = {
            "ref": "3135",
            "url": "https://www.vsauction.com.my/details.php?id=3135",
            "address": "Unit No. #07-12, Block B, Tropez Residence, 80200 Johor Bahru, Johor.",
            "reserve_price": 430000.0,
            "auction_date": "2027-01-04",
            "auction_time": "10:30",
            "title": "HLB LACA (LOT 002) - JB",
            "score": 1.0,
        }
        entry.update(overrides)
        return entry

    def test_vision_button_shows_bank_and_pos(self):
        self.install_vision(
            [
                self.vision_hit(
                    detail={
                        "ref": "3135",
                        "address": "Unit No. #07-12, Block B, Tropez Residence",
                        "bank": "Hong Leong Bank Berhad",
                        "borrower": "Tan Ah Kow",
                        "solicitor": "Messrs Foo & Partners",
                        "documents": [{"url": "https://www.vsauction.com.my/upload/x.pdf", "name": "x.pdf"}],
                    }
                )
            ]
        )
        self.message("/show demo-property-0")
        datas = callback_data(self.api.messages[-1]["markup"])
        self.assertTrue(any(data.startswith("v:") for data in datas))
        token = [data for data in datas if data.startswith("v:")][0].split(":")[1]
        self.callback(f"v:{token}")
        text = self.api.edits[-1]["text"]
        self.assertIn("Hong Leong Bank Berhad", text)
        self.assertIn("Messrs Foo &amp; Partners", text)
        self.assertIn("vp:3135", callback_data(self.api.edits[-1]["markup"]))

    def test_vision_pos_button_sends_pdf(self):
        self.install_vision(
            [self.vision_hit()],
            detail={
                "ref": "3135",
                "address": "Tropez Residence",
                "documents": [{"url": "https://www.vsauction.com.my/upload/x.pdf", "name": "x.pdf"}],
            },
        )
        self.callback("vp:3135")
        self.assertEqual(len(self.api.documents), 1)
        self.assertTrue(self.api.documents[0]["filename"].startswith("vision-3135-"))
        self.assertEqual(self.api.documents[0]["content_type"], "application/pdf")

    def test_vision_command_without_match(self):
        self.install_vision([])
        self.message("/vision demo-property-0")
        self.assertIn("没有匹配", self.api.messages[-1]["text"])

    def test_vision_command_needs_target(self):
        self.message("/vision")
        self.assertIn("用法", self.api.messages[-1]["text"])

    def install_leong(self, matches):
        class FakeLeong:
            def find(self, address, limit=3):
                return matches

        self.bot.leong = FakeLeong()

    def test_leong_button_links_to_pos_request(self):
        self.install_leong(
            [
                {
                    "ref": "14888",
                    "url": "https://leongauctioneer.com/property-for-auction/Details/14888-no-6",
                    "address": "No. 6, Jalan Eco Forest 2/2A, Eco Forest, 43500 Semenyih, Selangor",
                    "property_type": "STRATIFIED DOUBLE STOREY INTERMEDIATE TERRACE HOUSE",
                    "reserve_price": 451980.0,
                    "auction_date": "2027-01-11",
                    "built_up": "Land Area - 167 sq. metres",
                    "bank_ref": "LA26/773/MBBisl-Houzkey",
                    "lot": "3",
                    "status": "active",
                    "pos_request": "https://leongauctioneer.com/PosRequests/Create/14888",
                    "score": 1.0,
                }
            ]
        )
        self.message("/show demo-property-0")
        datas = callback_data(self.api.messages[-1]["markup"])
        self.assertTrue(any(data.startswith("l:") for data in datas))
        token = [data for data in datas if data.startswith("l:")][0].split(":")[1]
        self.callback(f"l:{token}")
        text = self.api.edits[-1]["text"]
        self.assertIn("451,980", text)
        self.assertIn("2027-01-11", text)
        urls = [
            item.get("url")
            for row in self.api.edits[-1]["markup"]["inline_keyboard"]
            for item in row
        ]
        self.assertIn("https://leongauctioneer.com/PosRequests/Create/14888", urls)
        self.assertEqual(self.api.documents, [])

    def test_leong_command_without_match(self):
        self.install_leong([])
        self.message("/leong demo-property-0")
        self.assertIn("没有匹配", self.api.messages[-1]["text"])

    def test_leong_command_needs_target(self):
        self.message("/leong")
        self.assertIn("用法", self.api.messages[-1]["text"])

    def install_arena(self, matches, pdf=b"%PDF-1.7 arena"):
        class FakeArena:
            def __init__(self):
                self.http = self

            def find(self, address, limit=3):
                return matches

            def property(self, ref):
                return {
                    "ref": ref,
                    "address": "NO. T1-L29-08, RESIDENSI ENCORP, PUTERI HARBOUR, JOHOR",
                    "pos_available": True,
                }

            def pos_link(self, detail):
                return {
                    "ref": detail["ref"],
                    "url": "https://arenaauctioneers.com/pos-pdf?bank=AMBANK&lotid=100807&watermark=true",
                }

            def get_bytes(self, url):
                return pdf

        self.bot.arena = FakeArena()

    def test_arena_button_sends_pos_pdf(self):
        self.install_arena(
            [
                {
                    "ref": "100807",
                    "url": "https://arenaauctioneers.com/property/100807",
                    "address": "NO. T1-L29-08 RESIDENSI ENCORP PERSIARAN DATO` SERI AMAR DIRAJA PUTERI HARBOUR",
                    "property_type": "A Service Apartment Unit",
                    "reserve_price": 330000.0,
                    "auction_date": "2027-01-08",
                    "auction_time": "11:30 AM",
                    "bank": "AMBANK",
                    "laca": True,
                    "score": 0.61,
                    "detail": {
                        "ref": "100807",
                        "bank": "AMBANK (M) BERHAD (P)",
                        "firm": "NOR DING & CO (JOHOR BAHRU)",
                        "market_price": 396000.0,
                        "pos_available": True,
                    },
                }
            ]
        )
        self.message("/show demo-property-0")
        datas = callback_data(self.api.messages[-1]["markup"])
        self.assertTrue(any(data.startswith("a:") for data in datas))
        token = [data for data in datas if data.startswith("a:")][0].split(":")[1]
        self.callback(f"a:{token}")
        text = self.api.edits[-1]["text"]
        self.assertIn("AMBANK (M) BERHAD (P)", text)
        self.assertIn("NOR DING", text)
        self.assertIn("396,000", text)
        pos = [
            data
            for row in self.api.edits[-1]["markup"]["inline_keyboard"]
            for data in callback_data({"inline_keyboard": [row]})
        ]
        self.assertIn("ap:100807", pos)
        self.callback("ap:100807")
        self.assertEqual(self.api.documents[-1]["filename"], "arena-100807-pos.pdf")
        self.assertEqual(self.api.documents[-1]["content"], b"%PDF-1.7 arena")

    def install_heritage(self, matches):
        class FakeHeritage:
            def find(self, address, limit=3):
                return matches

        self.bot.heritage = FakeHeritage()

    def test_heritage_button_links_pos_and_shows_bank(self):
        self.install_heritage(
            [
                {
                    "ref": "g4RdOthLO5t+cTtxO9XXoA==",
                    "url": "https://www.heritageauctioneers.my/index.php?module=property&menu=detail&id=x",
                    "title": "A SINGLE STOREY LOW COST INTERMEDIATE TERRACE HOUSE",
                    "reserve_price": 145800.0,
                    "score": 1.0,
                    "detail": {
                        "ref": "g4RdOthLO5t+cTtxO9XXoA==",
                        "address": "NO. 316, JALAN ANGGERIK 4/12, BANDAR AMANJAYA, 08000 Sungai Petani, Kedah",
                        "bank": "AmBank (M) Berhad",
                        "borrower": "KUNAVATHI A/P SHANMUGAM",
                        "solicitor": "LEE YUEN SYAKIRA & NG (PENANG)",
                        "auction_date": "2027-01-05",
                        "auction_time": "11:00 AM",
                        "reference": "T-HC-0639",
                        "pos_url": HERITAGE_POS,
                        "pos_available": True,
                    },
                }
            ]
        )
        self.message("/show demo-property-0")
        datas = callback_data(self.api.messages[-1]["markup"])
        self.assertTrue(any(data.startswith("g:") for data in datas))
        token = [data for data in datas if data.startswith("g:")][0].split(":")[1]
        self.callback(f"g:{token}")
        text = self.api.edits[-1]["text"]
        self.assertIn("AmBank (M) Berhad", text)
        self.assertIn("KUNAVATHI", text)
        self.assertIn("2027-01-05", text)
        urls = [
            item.get("url")
            for row in self.api.edits[-1]["markup"]["inline_keyboard"]
            for item in row
        ]
        self.assertIn(HERITAGE_POS, urls)
        self.assertEqual(self.api.documents, [])

    def test_heritage_pos_button_is_a_link_not_a_callback(self):
        self.install_heritage(
            [
                {
                    "ref": "x",
                    "url": "https://www.heritageauctioneers.my/index.php?module=property&menu=detail&id=x",
                    "reserve_price": 100000.0,
                    "score": 0.9,
                    "detail": {"bank": "Bank", "pos_url": HERITAGE_POS},
                }
            ]
        )
        self.message("/heritage demo-property-0")
        markup = self.api.messages[-1]["markup"]["inline_keyboard"]
        self.assertFalse(any(data.startswith("gp:") for data in callback_data({"inline_keyboard": markup})))
        self.assertTrue(any(HERITAGE_POS == item.get("url") for row in markup for item in row))

    def test_heritage_command_needs_target(self):
        self.message("/heritage")
        self.assertIn("用法", self.api.messages[-1]["text"])

    def test_arena_command_without_match(self):
        self.install_arena([])
        self.message("/arena demo-property-0")
        self.assertIn("没有匹配", self.api.messages[-1]["text"])

    def test_arena_command_needs_target(self):
        self.message("/arena")
        self.assertIn("用法", self.api.messages[-1]["text"])

    def install_palma(self, matches, pdf=b"%PDF-1.7 palma", pos_url=PALMA_POS):
        class FakePalma:
            def __init__(self):
                self.http = self

            def find(self, address, limit=3):
                return matches

            def detail(self, ref):
                return {
                    "ref": ref,
                    "address": "NO. C-03-3A, EMPIRE SOHO 1, EMPIRE DAMANSARA, 47820 PETALING JAYA",
                    "pos_url": pos_url,
                }

            def pos_link(self, detail):
                return {"ref": detail["ref"], "url": detail.get("pos_url"), "available": bool(detail.get("pos_url"))}

            def get_bytes(self, url):
                return pdf

        self.bot.palma = FakePalma()

    def test_palma_button_sends_the_public_pos_pdf(self):
        self.install_palma(
            [
                {
                    "ref": "294224",
                    "url": "https://palma.bidnow.my/auction-property/empire-soho/294224",
                    "address": "No. C-03-3A, 3rd Floor, Block C, Empire Soho 1, Empire Damansara",
                    "title": "3rd Floor, Block C, Empire Soho 1",
                    "reserve_price": 250000.0,
                    "auction_date": "2027-01-08",
                    "auction_time": "11:00 AM",
                    "score": 0.9,
                    "detail": {
                        "ref": "294224",
                        "bank": "Ambank(M) Berhad",
                        "solicitor": "ZAIN MEGAT & MURAD (KL)",
                        "defendant": "EXAMPLE HOLDINGS SDN BHD",
                        "borrower": "EXAMPLE HOLDINGS SDN BHD",
                        "venue": "palma.bidnow.my",
                        "pos_url": PALMA_POS,
                        "pos_available": True,
                    },
                }
            ]
        )
        self.message("/palma demo-property-0")
        text = self.api.messages[-1]["text"]
        self.assertIn("Ambank(M) Berhad", text)
        self.assertIn("ZAIN MEGAT", text)
        self.assertIn("EXAMPLE HOLDINGS", text)
        datas = callback_data(self.api.messages[-1]["markup"])
        self.assertIn("pp:294224", datas)
        self.callback("pp:294224")
        self.assertEqual(self.api.documents[-1]["filename"], "palma-294224-pos.pdf")
        self.assertEqual(self.api.documents[-1]["content"], b"%PDF-1.7 palma")

    def test_palma_pos_callback_reports_a_missing_file(self):
        self.install_palma([], pos_url=None)
        self.callback("pp:294224")
        self.assertEqual(self.api.documents, [])
        self.assertTrue(any("获取 POS 失败" in (entry.get("text") or "") for entry in self.api.callbacks))

    def test_palma_button_without_matches(self):
        self.install_palma([])
        self.message("/palma demo-property-0")
        self.assertIn("没有匹配", self.api.messages[-1]["text"])

    def test_palma_command_needs_target(self):
        self.message("/palma")
        self.assertIn("用法", self.api.messages[-1]["text"])

    def install_pah(self, matches, pdf=b"%PDF-1.7 pah", pos_url=PAH_POS):
        class FakePah:
            def __init__(self):
                self.http = self

            def find(self, address, limit=3):
                return matches

            def detail(self, ref):
                return {
                    "ref": ref,
                    "address": "Unit No. 17-28, Suria Jaya, Jalan Padang Jawa, Seksyen 16, 40200 Shah Alam, Selangor",
                    "pos_url": pos_url,
                }

            def pos_link(self, detail):
                return {"ref": detail["ref"], "url": detail.get("pos_url"), "available": bool(detail.get("pos_url"))}

            def get_bytes(self, url):
                return pdf

        self.bot.pah = FakePah()

    def test_pah_button_sends_the_public_pos_pdf(self):
        self.install_pah(
            [
                {
                    "ref": "PAH42549(3)",
                    "url": "https://ebid.auctions.com.my/#/public/property-details/86115e40-e678-42b8-b84e-457b1b7d0697",
                    "address": "Unit No. 17-28, Suria Jaya, Jalan Padang Jawa, Seksyen 16, 40200 Shah Alam, Selangor Darul Ehsan.",
                    "property_type": "SOFO",
                    "reserve_price": 290000.0,
                    "auction_date": "2027-01-05",
                    "auction_time": "10:30 AM",
                    "score": 1.0,
                    "detail": {
                        "bank": "Public Bank Berhad",
                        "solicitor": "M/S Zairina Loh & Wong",
                        "address": "Unit No. 17-28, Suria Jaya, Jalan Padang Jawa, Seksyen 16, 40200 Shah Alam, Selangor Darul Ehsan.",
                        "pos_url": PAH_POS,
                        "pos_available": True,
                    },
                }
            ]
        )
        self.message("/pah demo-property-0")
        text = self.api.messages[-1]["text"]
        self.assertIn("Public Bank Berhad", text)
        self.assertIn("Zairina Loh", text)
        datas = callback_data(self.api.messages[-1]["markup"])
        self.assertIn("hp:PAH42549(3)", datas)
        self.callback("hp:PAH42549(3)")
        self.assertEqual(self.api.documents[-1]["filename"], "pah-PAH42549-3-pos.pdf")
        self.assertEqual(self.api.documents[-1]["content"], b"%PDF-1.7 pah")

    def test_pah_pos_callback_reports_a_missing_file(self):
        self.install_pah([], pos_url=None)
        self.callback("hp:PAH42520")
        self.assertEqual(self.api.documents, [])
        self.assertTrue(any("获取 POS 失败" in (entry.get("text") or "") for entry in self.api.callbacks))

    def test_pah_button_without_matches(self):
        self.install_pah([])
        self.message("/pah demo-property-0")
        self.assertIn("没有匹配", self.api.messages[-1]["text"])

    def test_pah_command_needs_target(self):
        self.message("/pah")
        self.assertIn("用法", self.api.messages[-1]["text"])

    def install_ncm(self, matches=None, error=None):
        from auctionnetwork_cli.ncm import SiteBlocked

        class FakeNcm:
            def find(self, address, limit=3, **kwargs):
                if error:
                    raise SiteBlocked(error)
                return matches or []

        self.bot.ncm = FakeNcm()

    def ncm_match(self):
        return {
            "ref": "NCM-134267",
            "url": "https://www.ngchanmau.com/property/134267/Pangsapuri-Laguna-Biru",
            "title": "Apartment · 有 POS",
            "address": "Pangsapuri Laguna Biru, Jalan Tasik Biru 17, Kundang, 48050 Rawang, Selangor",
            "reserve_price": 135000.0,
            "auction_date": "2027-01-05",
            "auction_time": "09:00",
            "score": 0.97,
            "detail": {
                "property_type": "Apartment",
                "tenure": "Freehold",
                "psf_price": "RM158 psf",
                "area": "850 sq.ft",
                "area_kind": "Built Up",
                "previous_price": 190000.0,
                "has_document": True,
                "venue": "Hulu Langat Land Office",
                "deposit": "10% of Reserve Price",
                "bedrooms": "3+1",
                "bathrooms": "2",
                "gated": ["Plaintiff / Assignee"],
            },
        }

    def test_ncm_view_shows_reserve_and_flags_the_document(self):
        self.install_ncm([self.ncm_match()])
        self.message("/ncm demo-property-0")
        text = self.api.messages[-1]["text"]
        self.assertIn("NCM-134267", text)
        self.assertIn("RM 135,000", text)
        self.assertIn("有 POS", text)
        self.assertIn("匹配度 0.97", text)
        urls = url_data(self.api.messages[-1]["markup"])
        self.assertIn("https://www.ngchanmau.com/property/134267/Pangsapuri-Laguna-Biru", urls)

    def test_ncm_view_uses_the_detail_page_fields(self):
        self.install_ncm([self.ncm_match()])
        self.message("/ncm demo-property-0")
        text = self.api.messages[-1]["text"]
        self.assertIn("3+1 房/2 卫", text)
        self.assertIn("Hulu Langat Land Office", text)
        self.assertIn("定金 10% of Reserve Price", text)
        self.assertIn("🔒", text)
        self.assertIn("申请表单", text)

    def test_ncm_button_is_on_the_detail_page(self):
        markup = ui.detail_markup(self.bot.detail_for("demo-property-0"), "tok")
        self.assertIn("c:tok", callback_data(markup))

    def test_ncm_blocked_network_is_reported(self):
        self.install_ncm(error="Cloudflare WAF 拒绝了这个网络的请求（HTTP 403）")
        self.message("/ncm demo-property-0")
        text = self.api.messages[-1]["text"]
        self.assertIn("🚧", text)
        self.assertIn("Cloudflare", text)

    def test_ncm_command_needs_target(self):
        self.message("/ncm")
        self.assertIn("用法", self.api.messages[-1]["text"])

    def install_praise(self, matches, cos_row=None, signed_in=False, lot_page=None):
        class FakePraise:
            def match(self, date, clock=None, limit=3):
                return matches

            def cos_for(self, bank, code=None):
                return cos_row

            def event(self, target):
                for entry in matches:
                    event = entry.get("event") or {}
                    if (event.get("event_id") or "") == str(target) or (entry.get("ref") or "") == str(target):
                        return event
                raise NotFound(f"no event {target}")

            def auction(self, target, refresh=False):
                if lot_page is None:
                    raise NotFound("会员页要 Cookie")
                return lot_page

        FakePraise.signed_in = signed_in
        self.bot.praise = FakePraise()

    def praise_match(self, **overrides):
        entry = {
            "ref": "AMB-270106-1100",
            "url": "https://praisemillion.com.my/events/1279",
            "auction_date": "2027-01-06",
            "auction_time": "11:00",
            "title": "11 lots · Property Auction Event",
            "address": "https://praisemillion.com.my (ONLINE BIDDING ONLY)",
            "score": 1.0,
            "event": {"event_id": "1279", "ref": "AMB-270106-1100", "date": "2027-01-06", "time": "11:00", "lots": 11},
            "detail": {"bank": "AmBank (M) Berhad", "lots": 11, "when": "2027-01-06 11:00"},
        }
        entry.update(overrides)
        return entry

    def test_praise_view_shows_the_event_and_a_link_only(self):
        self.install_praise(
            [
                {
                    "ref": "RHB-270105-1430",
                    "url": "https://praisemillion.com.my/events/1278",
                    "auction_date": "2027-01-05",
                    "auction_time": "14:30",
                    "title": "2 lots · Property Auction Event",
                    "address": "https://praisemillion.com.my (ONLINE BIDDING ONLY)",
                    "score": 1.0,
                    "detail": {
                        "bank": "RHB Bank Berhad",
                        "auction_venue": "https://praisemillion.com.my (ONLINE BIDDING ONLY)",
                        "lots": 2,
                        "when": "2027-01-05 14:30",
                    },
                }
            ]
        )
        self.message("/praise demo-property-0")
        text = self.api.messages[-1]["text"]
        self.assertIn("RHB-270105-1430", text)
        self.assertIn("RHB Bank Berhad", text)
        self.assertIn("2 lots", text)
        urls = url_data(self.api.messages[-1]["markup"])
        self.assertIn("https://praisemillion.com.my/events/1278", urls)
        self.assertEqual(callback_data(self.api.messages[-1]["markup"]).count("xp:"), 0)

    def test_praise_without_a_match_still_reaches_the_chat(self):
        self.install_praise([])
        self.bot.dispatch(
            {
                "update_id": 1,
                "message": {
                    "message_id": 5,
                    "chat": {"id": 42},
                    "text": "/praise demo-property-0",
                },
            }
        )
        self.assertIn("没有匹配", self.api.messages[-1]["text"])
        self.assertNotIn("<id>", self.api.messages[-1]["text"])

    def test_a_failed_update_tells_the_chat(self):
        def boom(update):
            raise RuntimeError("boom")

        self.bot.handle_update = boom
        self.bot.dispatch({"update_id": 2, "message": {"message_id": 6, "chat": {"id": 42}, "text": "/start"}})
        self.assertIn("没能处理完", self.api.messages[-1]["text"])
        self.assertIn("boom", self.api.messages[-1]["text"])

    def test_praise_view_offers_the_cos_and_the_lot_page(self):
        self.install_praise(
            [self.praise_match()],
            cos_row={"bank": "AMBANK", "url": "https://cdn.test/ambank-cos.pdf"},
        )
        self.message("/praise demo-property-0")
        markup = self.api.messages[-1]["markup"]
        self.assertIn("https://cdn.test/ambank-cos.pdf", url_data(markup))
        self.assertIn("xa:1279", callback_data(markup))

    def test_lot_button_without_a_cookie_explains_the_login_wall(self):
        self.install_praise([self.praise_match()])
        self.message("/praise demo-property-0")
        self.assertIn("🔑 Lot 明细", button_texts(self.api.messages[-1]["markup"]))
        self.callback("xa:1279")
        text = self.api.edits[-1]["text"]
        self.assertIn("/auctions/{id}", text)
        self.assertIn("302", text)
        self.assertIn("li:praise", callback_data(self.api.edits[-1]["markup"]))

    def test_lot_page_is_shown_as_fields_and_links(self):
        lot_page = {
            "ref": "AMB-270106-1100",
            "event_id": "1279",
            "url": "https://praisemillion.com.my/auctions/1279",
            "event": {"ref": "AMB-270106-1100", "event_id": "1279"},
            "fields": {"Reserve Price": "RM 300,000.00", "Lot No.": "12"},
            "documents": [{"label": "Proclamation of Sale", "url": "https://cdn.test/pos-1279.pdf"}],
            "lots": [],
            "excerpt": "",
            "has_fields": True,
        }
        self.install_praise([self.praise_match()], signed_in=True, lot_page=lot_page)
        self.message("/praise demo-property-0")
        self.assertIn("📄 Lot 明细", button_texts(self.api.messages[-1]["markup"]))
        before = len(self.api.documents)
        self.callback("xa:1279")
        text = self.api.edits[-1]["text"]
        self.assertIn("RM 300,000.00", text)
        self.assertIn("Lot No.", text)
        self.assertIn("https://cdn.test/pos-1279.pdf", url_data(self.api.edits[-1]["markup"]))
        self.assertEqual(len(self.api.documents), before, "a PDF must never be downloaded")

    def test_praise_button_is_on_the_detail_page(self):
        markup = ui.detail_markup(self.bot.detail_for("demo-property-0"), "tok")
        self.assertIn("p:tok", callback_data(markup))

    def test_praise_without_a_matching_event(self):
        self.install_praise([])
        self.message("/praise demo-property-0")
        self.assertIn("没有匹配", self.api.messages[-1]["text"])

    def test_praise_command_needs_target(self):
        self.message("/praise")
        self.assertIn("用法", self.api.messages[-1]["text"])

    def test_fairs_flow(self):
        self.message("/fairs")
        self.assertIn("Rajan", self.api.messages[-1]["text"])
        token = [data for data in callback_data(self.api.messages[-1]["markup"]) if data.startswith("fd:")][0].split(":")[1]
        self.callback(f"fd:{token}")
        self.assertIn("Arte Mont Kiara", self.api.edits[-1]["text"])
        self.callback(f"ff:{token}")
        self.assertEqual(self.api.documents[-1]["filename"], "270111-rajanmbb-f.jpg")
        self.assertEqual(self.api.documents[-1]["content_type"], "image/jpeg")

    def test_fair_property_button(self):
        self.message("/fair 270111-rajanmbb")
        token = [data for data in callback_data(self.api.messages[-1]["markup"]) if data.startswith("fp:")][0]
        self.callback(token)
        self.assertIn("Property #227984", self.api.edits[-1]["text"])

    def test_month_navigation(self):
        self.message("/fairs")
        self.callback("fa:n:1")
        self.assertTrue(self.client.fair_months[-1][0].endswith(("-01", "-02")))
        self.assertIn("拍卖会", self.api.edits[-1]["text"])

    def test_filter_flow_sets_state_and_runs(self):
        self.message("/filter")
        self.callback("f:s:2")
        self.assertIn("Selangor", self.api.edits[-1]["text"])
        self.callback("f:go")
        self.assertEqual(self.client.search_calls[-1][1].get("state"), "Selangor")

    def test_calendar_command(self):
        self.message("/calendar 2027-01")
        self.assertIn("2027-01-05", self.api.messages[-1]["text"])

    def test_watch_baseline_then_price_drop_alert(self):
        self.message("/watch state=Selangor max=300000")
        self.assertIn("已关注", self.api.messages[-1]["text"])
        self.assertEqual(len(self.bot.watches.all()), 1)

        watch = self.bot.watches.all()[0]
        self.assertTrue(watch.baseline)
        self.client.items[0] = make_item(0, price=200000.0)
        alerts = self.bot.check_watch(watch)
        self.assertEqual([alert["type"] for alert in alerts], ["price_drop"])
        self.assertIn("🔻", self.api.messages[-1]["text"])
        self.assertTrue(any(data.startswith("u:") for data in callback_data(self.api.messages[-1]["markup"])))

        self.message("/watches")
        self.assertIn("Selangor", self.api.messages[-1]["text"])
        self.message("/unwatch 1")
        self.assertEqual(self.bot.watches.all(), [])

    def test_watch_rejects_unknown_state(self):
        self.message("/watch state=Atlantis")
        self.assertIn("找不到州属", self.api.messages[-1]["text"])

    def test_duplicate_watch_rejected(self):
        self.message("/watch state=Selangor")
        self.message("/watch state=Selangor")
        self.assertIn("已经在关注", self.api.messages[-1]["text"])

    def test_unauthorized_chat_is_ignored(self):
        bot = AuctionNetworkBot(self.api, self.client, allowed_chats={"99"}, state_path=self.state)
        bot.handle_update({"update_id": 1, "message": {"chat": {"id": 42}, "text": "/start"}})
        self.assertIn("未授权", self.api.messages[-1]["text"])
        self.assertIn("<code>42</code>", self.api.messages[-1]["text"])
        self.assertEqual(self.client.search_calls, [])

    def test_unknown_command_shows_menu(self):
        self.message("/nonsense")
        self.assertIn("Auction Network 拍卖助手", self.api.messages[-1]["text"])


class ShiftMonthTest(unittest.TestCase):
    def test_forward_across_year(self):
        self.assertEqual(_shift_month("2027-01", 1), "2027-02")
        self.assertEqual(_shift_month("2027-12", 1), "2028-01")
        self.assertEqual(_shift_month("2027-01", -1), "2026-12")


class DescribeTest(unittest.TestCase):
    def test_label(self):
        from auctionnetwork_cli.tg.watch import Watch

        label = describe(Watch(id="x", chat_id=1, filters={"state": "Selangor", "max_price": 300000.0}))
        self.assertIn("Selangor", label)
        self.assertIn("RM0–300,000", label)


if __name__ == "__main__":
    unittest.main()


class CrossBotTest(BotHarness):
    def test_cross_button_sits_on_the_detail_page(self):
        markup = ui.detail_markup(self.bot.detail_for("demo-property-0"), "tok")
        self.assertIn("x:tok", callback_data(markup))

    def test_cross_command_asks_every_source_once(self):
        calls = []

        class FakeArena:
            def find(self, address, limit=2):
                calls.append(address)
                return [
                    {
                        "ref": "AR-1",
                        "address": "0 Jalan Demo, 43000 Kajang, Selangor",
                        "score": 0.93,
                        "reserve_price": 250000,
                        "bank": "PBB",
                        "url": "https://arena/1",
                    }
                ]

        self.install_cross(arena=FakeArena())
        self.message("/cross demo-property-0")
        self.assertTrue(any("⏳" in message["text"] for message in self.api.messages))
        text = self.api.messages[-1]["text"]
        self.assertIn("一键核对", text)
        self.assertIn("AR-1", text)
        self.assertIn("1 个来源：1 有命中", text)
        self.assertEqual(calls, ["0 Jalan Demo, 43000 Kajang, Selangor"])

    def test_cross_reports_a_blocked_source_without_hiding_the_others(self):
        from auctionnetwork_cli.ncm import SiteBlocked

        class FakeNcm:
            def find(self, address, limit=2):
                raise SiteBlocked("Cloudflare WAF 拒绝了这个网络的请求（HTTP 403）")

        class FakeArena:
            def find(self, address, limit=2):
                return [{"ref": "AR-1", "address": "0 Jalan Demo", "score": 0.9}]

        self.install_cross(ncm=FakeNcm(), arena=FakeArena())
        self.message("/cross demo-property-0")
        text = self.api.messages[-1]["text"]
        self.assertIn("⛔", text)
        self.assertIn("Cloudflare", text)
        self.assertIn("AR-1", text)

    def test_cross_button_callback_renders_the_table(self):
        self.install_cross(arena=type("A", (), {"find": lambda self, address, limit=2: [
            {"ref": "AR-9", "address": "0 Jalan Demo", "score": 0.9}
        ]})())
        token = self.bot.token("property", "demo-property-0")
        self.callback(f"x:{token}")
        self.assertIn("AR-9", self.api.edits[-1]["text"])

    def test_cross_command_without_target_asks_for_one(self):
        self.message("/cross")
        text = self.api.messages[-1]["text"]
        self.assertIn("一键核对", text)
        self.assertIn("Praise", text)
        self.assertTrue(self.bot.awaiting_cross(42))

    def test_cross_menu_button_asks_for_a_property(self):
        self.message("/start")
        self.assertIn("cx", callback_data(self.api.messages[-1]["markup"]))
        self.callback("cx")
        self.assertIn("一键核对", self.api.edits[-1]["text"])
        self.assertIn("m", callback_data(self.api.edits[-1]["markup"]))
        self.assertTrue(self.bot.awaiting_cross(42))

    def test_the_next_message_runs_the_cross_check(self):
        self.install_cross(arena=type("A", (), {"find": lambda self, address, limit=2: [
            {"ref": "AR-7", "address": "0 Jalan Demo", "score": 0.9}
        ]})())
        self.callback("cx")
        self.message("demo-property-0")
        self.assertIn("AR-7", self.api.messages[-1]["text"])
        self.assertFalse(self.bot.awaiting_cross(42))

    def test_another_command_cancels_the_wait(self):
        self.callback("cx")
        self.message("/start")
        self.assertTrue(self.bot.awaiting_cross(42))


class CrossPosTest(BotHarness):
    """The cross-check table has to hand over the POS, not just mention it."""

    LOT = {"address": "Unit No. MK3-30-06, Arte Mont Kiara", "reserved_price": 580000}

    def rows(self, source, entries):
        from auctionnetwork_cli import cross as cross_check

        class Source:
            def find(self, address, limit=2):
                return entries

        return cross_check.run({source: Source()}, self.LOT, limit=2)

    def cross_markup(self, source, entries):
        rows = self.rows(source, entries)
        _body, markup = ui.cross_view(self.LOT, rows)
        return callback_data(markup)

    def test_strong_hit_gets_a_pos_button(self):
        datas = self.cross_markup(
            "rajan", [{"ref": "3923", "address": "Unit MK3-30-06, Arte Mont Kiara", "score": 1.0}]
        )
        self.assertIn("cp:rajan:3923", datas)

    def test_a_weak_hit_gets_no_pos_button(self):
        datas = self.cross_markup(
            "heritage", [{"ref": "ZwmJG==", "address": "Dutamas, Kuala Lumpur", "score": 0.8}]
        )
        self.assertFalse([data for data in datas if data.startswith("cp:")])

    def test_the_pos_button_sends_the_pdf(self):
        test = self

        class FakeHttp:
            def get_bytes(self, url):
                test.rajan_bytes = url
                return b"%PDF-1.4 fake"

        class FakeRajan:
            http = FakeHttp()

            def property(self, target):
                return {
                    "ref": target,
                    "address": "Unit MK2-01-10, Arte Mont Kiara",
                    "pos_url": "https://www.rajanauctioneers.com/images/proclaim/x.pdf",
                    "pos_filename": "x.pdf",
                }

        self.bot.rajan = FakeRajan()
        self.callback("cp:rajan:3923")
        self.assertEqual(len(self.api.documents), 1)
        self.assertEqual(self.api.documents[0]["content_type"], "application/pdf")

    def test_heritage_gives_the_link_only(self):
        class FakeHeritage:
            def pos_link(self, ref):
                return {"ref": ref, "url": HERITAGE_POS, "available": True}

        self.bot.heritage = FakeHeritage()
        self.callback("cp:heritage:ZwmJGtx8pRH+fM/L+5mHSg==")
        text = self.api.messages[-1]["text"]
        self.assertIn("robots.txt", text)
        self.assertIn(HERITAGE_POS, json.dumps(self.api.messages[-1]["markup"]))

    def test_leong_gives_the_request_form(self):
        self.callback("cp:leong:14888")
        text = self.api.messages[-1]["text"]
        self.assertIn("申请表", text)
        self.assertIn("PosRequests", json.dumps(self.api.messages[-1]["markup"]))

    def test_a_source_without_pos_says_so(self):
        self.callback("cp:praise:270120-eaamb")
        self.assertIn("没有公开的 POS", self.api.callbacks[-1]["text"])


class FirefoxSyncTest(BotHarness):
    """When the bot shares a machine with Firefox, nobody has to copy anything."""

    def setUp(self):
        super().setUp()
        from auctionnetwork_cli import session

        self.session = session
        self.store = Path(tempfile.mkdtemp()) / "ncm-cookie"
        os.environ["AUCTIONNETWORK_COOKIE_FILE"] = str(self.store)
        self.addCleanup(os.environ.pop, "AUCTIONNETWORK_COOKIE_FILE", None)
        self.bot.allowed_chats = {"42"}
        self.profile = Path(tempfile.mkdtemp())
        old_dirs = session.FIREFOX_DIRS
        session.FIREFOX_DIRS = (str(self.profile),)
        self.addCleanup(setattr, session, "FIREFOX_DIRS", old_dirs)

    def write_profile(self):
        db = self.profile / "abc123.default" / "cookies.sqlite"
        db.parent.mkdir(parents=True)
        with contextlib.closing(sqlite3.connect(str(db))) as conn:
            conn.execute(
                "CREATE TABLE moz_cookies (host TEXT, name TEXT, value TEXT, "
                "path TEXT, expiry INTEGER, lastAccessed INTEGER)"
            )
            conn.execute(
                "INSERT INTO moz_cookies VALUES (?,?,?,?,?,?)",
                (".ngchanmau.com", "laravel_session", "fresh123", "/", 4102444800, 300),
            )
            conn.commit()

    def test_login_reads_firefox_instead_of_asking(self):
        self.write_profile()
        self.message("/ncm login")
        text = self.api.last_text()
        self.assertIn("Firefox", text)
        self.assertIn("已保存", text)
        self.assertNotIn("fresh123", text)
        self.assertEqual(self.store.read_text(encoding="utf-8").strip(), "laravel_session=fresh123")
        self.assertFalse(self.bot.awaiting_cookie(42))

    def test_without_a_profile_the_paste_flow_still_opens(self):
        self.message("/ncm login")
        self.assertIn("F12", self.api.last_text())
        self.assertTrue(self.bot.awaiting_cookie(42))

    def test_sync_says_when_firefox_has_nothing(self):
        self.message("/sync")
        self.assertIn("没找到", self.api.last_text())

    def test_sync_imports_after_a_late_login(self):
        self.write_profile()
        self.message("/sync")
        self.assertEqual(self.store.read_text(encoding="utf-8").strip(), "laravel_session=fresh123")
        self.assertEqual(self.bot.ncm.http._cookie, "laravel_session=fresh123")


class NcmLoginTest(BotHarness):
    """`/ncm login` in the chat: paste the Cookie or upload cookies.txt, once."""

    COOKIE = "laravel_session=abcdefghijklmnopqrstuvwxyz; XSRF-TOKEN=token1234567890"

    def setUp(self):
        super().setUp()
        self.store = Path(tempfile.mkdtemp()) / "ncm-cookie"
        os.environ["AUCTIONNETWORK_COOKIE_FILE"] = str(self.store)
        self.addCleanup(os.environ.pop, "AUCTIONNETWORK_COOKIE_FILE", None)
        self.bot.allowed_chats = {"42"}

    def test_login_help_explains_how_to_copy_the_cookie(self):
        self.message("/ncm login")
        text = self.api.last_text()
        self.assertIn("F12", text)
        self.assertIn("cookies.txt", text)
        self.assertIn("15 分钟", text)
        self.assertIn("不替你登录", text)
        self.assertTrue(self.bot.awaiting_cookie(42))

    def test_login_needs_an_allowlist(self):
        self.bot.allowed_chats = set()
        self.message("/ncm login")
        self.assertIn("TELEGRAM_ALLOWED_CHATS", self.api.last_text())
        self.assertFalse(self.bot.awaiting_cookie(42))

    def test_pasted_header_is_saved_masked_and_deleted(self):
        self.message("/ncm login")
        self.message(f"Cookie: {self.COOKIE}", message_id=7)
        self.assertEqual(self.store.read_text(encoding="utf-8").strip(), self.COOKIE)
        self.assertEqual(oct(self.store.stat().st_mode & 0o777), "0o600")
        self.assertEqual(self.api.deleted, [(42, 7)])
        text = self.api.last_text()
        self.assertIn("已保存", text)
        self.assertIn("laravel_session=abcd…", text)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz", text)
        self.assertFalse(self.bot.awaiting_cookie(42))
        self.assertEqual(self.bot.ncm.http._cookie, self.COOKIE)

    def test_undeletable_message_is_flagged(self):
        self.api.fail_delete = True
        self.message("/ncm login")
        self.message(f"Cookie: {self.COOKIE}", message_id=8)
        self.assertIn("手动删掉", self.api.last_text())
        self.assertTrue(self.store.exists())

    def test_bare_pairs_without_login_prompt_are_a_search(self):
        self.message(f"Cookie: {self.COOKIE}")
        self.assertFalse(self.store.exists())
        self.assertTrue(self.client.search_calls)

    def test_unrelated_text_while_waiting_still_searches(self):
        self.message("/ncm login")
        self.message("Klang")
        self.assertFalse(self.store.exists())
        self.assertTrue(self.bot.awaiting_cookie(42))
        self.assertEqual(self.client.search_calls[-1][1].get("q"), "Klang")

    def test_prompt_expires(self):
        self.message("/ncm login")
        self.bot._cookie_wait[(42, "ncm")] = time.monotonic() - 1
        self.message(f"Cookie: {self.COOKIE}")
        self.assertFalse(self.store.exists())
        self.assertFalse(self.bot.awaiting_cookie(42))

    def test_uploaded_cookies_file_is_parsed(self):
        netscape = (
            "# Netscape HTTP Cookie File\n"
            ".ngchanmau.com\tTRUE\t/\tFALSE\t0\tlaravel_session\tsessionvalue123\n"
            ".example.com\tTRUE\t/\tFALSE\t0\tother\tignored\n"
        )
        self.api.upload = netscape.encode()
        self.message("/ncm login")
        self.bot.handle_update(
            {
                "update_id": 3,
                "message": {
                    "chat": {"id": 42},
                    "message_id": 11,
                    "document": {"file_id": "F1", "file_name": "cookies.txt", "file_size": 120},
                },
            }
        )
        self.assertEqual(self.store.read_text(encoding="utf-8").strip(), "laravel_session=sessionvalue123")
        self.assertEqual(self.api.deleted, [(42, 11)])
        self.assertIn("已保存", self.api.last_text())

    def test_unrelated_document_is_ignored(self):
        self.api.upload = b"just some notes"
        self.bot.handle_update(
            {
                "update_id": 3,
                "message": {
                    "chat": {"id": 42},
                    "message_id": 12,
                    "document": {"file_id": "F3", "file_name": "notes.pdf", "file_size": 90},
                },
            }
        )
        self.assertFalse(self.store.exists())
        self.assertEqual(self.api.messages, [])

    def test_oversized_file_is_refused(self):
        self.message("/ncm login")
        self.bot.handle_update(
            {
                "update_id": 3,
                "message": {
                    "chat": {"id": 42},
                    "document": {"file_id": "F2", "file_name": "cookies.txt", "file_size": 5_000_000},
                },
            }
        )
        self.assertFalse(self.store.exists())
        self.assertIn("太大", self.api.last_text())

    def test_session_shows_a_mask_and_logout_removes_the_file(self):
        self.message("/ncm login")
        self.message(f"Cookie: {self.COOKIE}", message_id=5)
        self.message("/ncm session")
        text = self.api.last_text()
        self.assertIn("laravel_session=abcd…", text)
        self.assertIn("会话名：有", text)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz", text)

        self.message("/ncm logout")
        self.assertFalse(self.store.exists())
        self.assertIn("已删除", self.api.last_text())
        self.assertFalse(self.bot.ncm.http._cookie)

        self.message("/ncm session")
        self.assertIn("还没有存", self.api.last_text())

    def test_ncm_view_flags_a_stored_cookie_that_no_longer_opens_the_member_view(self):
        self.message("/ncm login")
        self.message(f"Cookie: {self.COOKIE}", message_id=6)
        match = self.ncm_match()
        match["detail"]["member_view"] = False
        self.install_ncm([match])
        self.message("/ncm demo-property-0")
        self.assertIn("可能已过期", self.api.last_text())

    def test_menu_hints_at_login_until_a_cookie_is_stored(self):
        self.message("/start")
        self.assertIn("还没打开", self.api.last_text())
        self.message("/ncm login")
        self.message(f"Cookie: {self.COOKIE}", message_id=9)
        self.message("/start")
        self.assertNotIn("还没打开", self.api.last_text())

    def test_cookie_saved_by_the_cli_is_picked_up_without_a_restart(self):
        self.store.write_text(self.COOKIE + "\n", encoding="utf-8")
        self.assertFalse(self.bot.ncm.http._cookie)
        self.bot.sync_ncm_cookie()
        self.assertEqual(self.bot.ncm.http._cookie, self.COOKIE)

    def test_member_view_means_the_cookie_still_works(self):
        self.message("/ncm login")
        self.message(f"Cookie: {self.COOKIE}", message_id=6)
        match = self.ncm_match()
        match["detail"]["member_view"] = True
        self.install_ncm([match])
        self.message("/ncm demo-property-0")
        self.assertNotIn("可能已过期", self.api.last_text())

    def install_ncm(self, matches):
        class FakeNcm:
            def find(self, address, limit=3, **kwargs):
                return matches

        self.bot.ncm = FakeNcm()

    def ncm_match(self):
        return {
            "ref": "NCM-134267",
            "url": "https://www.ngchanmau.com/property/134267/Pangsapuri-Laguna-Biru",
            "address": "Pangsapuri Laguna Biru, 48050 Rawang, Selangor",
            "reserve_price": 135000.0,
            "score": 0.97,
            "detail": {"member_view": True},
        }


class AnLoginTest(BotHarness):
    """`/login` imports the AuctionNetwork (Silver or higher) session."""

    COOKIE = "laravel_session=abcdefghijklmnopqrstuvwxyz; XSRF-TOKEN=token1234567890"

    def setUp(self):
        super().setUp()
        self.store = Path(tempfile.mkdtemp()) / "an-cookie"
        os.environ["AUCTIONNETWORK_AN_COOKIE_FILE"] = str(self.store)
        self.addCleanup(os.environ.pop, "AUCTIONNETWORK_AN_COOKIE_FILE", None)
        self.bot.allowed_chats = {"42"}
        self.bot.make_an_client = lambda: self.client

    def test_login_help_names_the_site_and_the_tier(self):
        self.message("/login")
        text = self.api.last_text()
        self.assertIn("Auction Network", text)
        self.assertIn("auctionnetwork.com.my", text)
        self.assertIn("Silver", text)
        self.assertIn("/logout", text)
        self.assertTrue(self.bot.awaiting_cookie(42, "an"))

    def test_pasted_cookie_is_stored_masked_and_deleted(self):
        self.message("/login")
        self.message(f"Cookie: {self.COOKIE}", message_id=21)
        self.assertEqual(self.store.read_text(encoding="utf-8").strip(), self.COOKIE)
        self.assertEqual(oct(self.store.stat().st_mode & 0o777), "0o600")
        self.assertEqual(self.api.deleted, [(42, 21)])
        text = self.api.last_text()
        self.assertIn("已保存 Auction Network", text)
        self.assertIn("laravel_session=abcd…", text)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz", text)

    def test_the_two_prompts_do_not_cross(self):
        self.message("/login")
        self.message(f"Cookie: {self.COOKIE}", message_id=22)
        self.assertFalse(self.bot.awaiting_cookie(42, "ncm"))
        self.assertTrue(self.store.exists())

    def test_help_needs_an_allowlist(self):
        self.bot.allowed_chats = set()
        self.message("/login")
        self.assertIn("TELEGRAM_ALLOWED_CHATS", self.api.last_text())
        self.assertFalse(self.bot.awaiting_cookie(42, "an"))

    def test_session_and_logout(self):
        self.message("/login")
        self.message(f"Cookie: {self.COOKIE}", message_id=23)
        self.message("/session")
        self.assertIn("laravel_session=abcd…", self.api.last_text())
        self.message("/logout")
        self.assertFalse(self.store.exists())
        self.message("/session")
        self.assertIn("还没有存", self.api.last_text())

    def test_cookie_from_the_cli_is_picked_up(self):
        self.store.write_text(self.COOKIE + "\n", encoding="utf-8")
        self.bot.client = self.make_bare_client()
        self.bot.make_an_client = lambda: self.make_bare_client()
        self.bot.sync_cookies()
        self.assertEqual(self.bot.client.http._cookie, self.COOKIE)

    def make_bare_client(self):
        from auctionnetwork_cli import session as cookie_store
        from auctionnetwork_cli.client import AuctionNetworkClient
        from auctionnetwork_cli.http import HttpClient

        return AuctionNetworkClient(http=HttpClient(cookie=cookie_store.AN_STORE.load()))

    def test_gated_detail_offers_the_login(self):
        self.message("/show demo-property-0")
        self.assertIn("有 Premium / Silver 账号", self.api.last_text())

    def test_gated_detail_warns_when_the_stored_cookie_is_stale(self):
        self.store.write_text(self.COOKIE + "\n", encoding="utf-8")
        self.message("/show demo-property-0")
        self.assertIn("可能已过期", self.api.last_text())

    def test_member_fields_replace_the_lock_when_the_cookie_works(self):
        detail = self.bot.detail_for("demo-property-0")
        detail["auction_info"] = {"plaintiff_assignee": "Maybank", "borrower": "Tan Ah Kow"}
        detail["auction_info_gated"] = []
        detail["premium_gated"] = False
        text, _markup = ui.detail_view(detail, "tok")
        self.assertIn("Maybank", text)
        self.assertIn("借款人 Tan Ah Kow", text)
        self.assertNotIn("银行、拍卖官、场地、借款人、律师、描述为会员专享", text)


class SoldCommandTest(BotHarness):
    """`/sold` answers from the local archive, never from a member wall."""

    def setUp(self):
        super().setUp()
        self.archive_file = Path(tempfile.mkdtemp()) / "archive.sqlite"
        os.environ["AUCTIONNETWORK_ARCHIVE_FILE"] = str(self.archive_file)
        self.addCleanup(os.environ.pop, "AUCTIONNETWORK_ARCHIVE_FILE", None)

    def seed(self, rows):
        from auctionnetwork_cli import archive

        with archive.Archive(self.archive_file) as store:
            for row in rows:
                store.record(row)

    def row(self, slug, status, address, date="2026-12-24", reserve=392000.0, pid=1):
        return {
            "slug": slug,
            "property_id": pid,
            "address": address,
            "state": "Putrajaya",
            "property_type": "Apartment",
            "status": status,
            "auction_date": date,
            "reserved_price": reserve,
        }

    def test_without_an_archive_it_says_how_to_build_one(self):
        self.message("/sold")
        text = self.api.last_text()
        self.assertIn("auction archive scan", text)

    def test_lists_sold_rows(self):
        self.seed([self.row("conezion-2", "Sold", "Conezion Residences, Putrajaya")])
        self.message("/sold")
        text = self.api.last_text()
        self.assertIn("已成交", text)
        self.assertIn("Conezion Residences", text)
        self.assertIn("392,000", text)

    def test_a_query_that_did_not_sell_says_so(self):
        self.seed([self.row("called-off-1", "Called Off", "Residensi Aura, Putrajaya", pid=2)])
        self.message("/sold Residensi Aura")
        text = self.api.last_text()
        self.assertIn("没有 Sold 记录", text)
        self.assertIn("Called Off", text)

    def test_an_unknown_query_is_not_a_crash(self):
        self.seed([self.row("conezion-2", "Sold", "Conezion Residences, Putrajaya")])
        self.message("/sold Nothing Like This")
        self.assertIn("没有匹配", self.api.last_text())


class LoginButtonsTest(BotHarness):
    """Everything the login flow needs is a tap, not a typed command."""

    def setUp(self):
        super().setUp()
        from auctionnetwork_cli import session

        self.ncm_store = Path(tempfile.mkdtemp()) / "ncm-cookie"
        self.an_store = Path(tempfile.mkdtemp()) / "an-cookie"
        os.environ["AUCTIONNETWORK_COOKIE_FILE"] = str(self.ncm_store)
        os.environ["AUCTIONNETWORK_AN_COOKIE_FILE"] = str(self.an_store)
        self.addCleanup(os.environ.pop, "AUCTIONNETWORK_COOKIE_FILE", None)
        self.addCleanup(os.environ.pop, "AUCTIONNETWORK_AN_COOKIE_FILE", None)
        self.bot.allowed_chats = {"42"}
        old_dirs = session.FIREFOX_DIRS
        session.FIREFOX_DIRS = (str(Path(tempfile.mkdtemp())),)
        self.addCleanup(setattr, session, "FIREFOX_DIRS", old_dirs)

    def last_markup(self):
        if self.api.edits:
            return self.api.edits[-1]["markup"]
        return self.api.messages[-1]["markup"]

    def last_text(self):
        if self.api.edits:
            return self.api.edits[-1]["text"]
        return self.api.messages[-1]["text"]

    def labels(self):
        return [
            button["text"]
            for row in (self.last_markup() or {}).get("inline_keyboard", [])
            for button in row
        ]

    def callbacks(self):
        return [
            button.get("callback_data") or button.get("url")
            for row in (self.last_markup() or {}).get("inline_keyboard", [])
            for button in row
        ]

    def test_start_menu_offers_login_and_sold(self):
        self.message("/start")
        self.assertIn("🔑 会员登录", self.labels())
        self.assertIn("📼 已成交", self.labels())

    def test_login_button_asks_which_site(self):
        self.callback("lg")
        self.assertIn("li:an", self.callbacks())
        self.assertIn("li:ncm", self.callbacks())
        self.assertIn("导入会员会话", self.last_text())

    def test_choosing_a_site_offers_the_local_page_and_firefox(self):
        self.callback("li:an")
        self.assertIn(ui.HELPER_URL, self.callbacks())
        self.assertIn("sy:an", self.callbacks())
        self.assertIn("ss:an", self.callbacks())
        self.assertIn("lo:an", self.callbacks())
        self.assertTrue(self.bot.awaiting_cookie(42, "an"))

    def test_paste_steps_button_arms_the_paste_flow(self):
        self.callback("lp:ncm")
        self.assertTrue(self.bot.awaiting_cookie(42, "ncm"))
        self.assertIn("Copy as cURL", self.last_text())

    def test_sync_button_reports_when_firefox_has_nothing(self):
        self.callback("sy:ncm")
        self.assertIn("没找到", self.last_text())
        self.assertIn("Chrome", self.last_text())

    def test_session_button_shows_state_with_actions(self):
        self.an_store.write_text("laravel_session=abcdefgh\n", encoding="utf-8")
        self.callback("ss:an")
        self.assertIn("已保存的", self.last_text())
        self.assertIn("sy:an", self.callbacks())
        self.assertIn("lo:an", self.callbacks())

    def test_logout_button_deletes_and_offers_login_again(self):
        self.an_store.write_text("laravel_session=abcdefgh\n", encoding="utf-8")
        self.callback("lo:an")
        self.assertIn("已删除", self.last_text())
        self.assertFalse(self.an_store.exists())
        self.assertIn("li:an", self.callbacks())

    def test_sold_button_answers_from_the_archive(self):
        self.callback("sd")
        self.assertIn("auction archive scan", self.last_text())

    def test_a_pasted_cookie_reply_carries_the_next_buttons(self):
        self.callback("lp:ncm")
        self.message("Cookie: laravel_session=abcdefgh; XSRF-TOKEN=token1234567890", message_id=8)
        self.assertIn("已保存", self.last_text())
        self.assertIn("ss:ncm", self.callbacks())
        self.assertIn("📼 已成交", self.labels())

    def test_unknown_site_key_is_ignored(self):
        self.callback("ss:zz")
        self.assertFalse(self.api.edits or self.api.messages)
