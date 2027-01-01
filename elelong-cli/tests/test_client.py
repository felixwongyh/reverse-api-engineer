import pathlib
import unittest

from elelong_cli import client as api
from elelong_cli.http import HttpError

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def load(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeHttp:
    def __init__(self, detail: str | None = None, file_mode: str = "ok"):
        self.index_calls = 0
        self.posts = []
        self.detail_calls = []
        self.file_calls = []
        self.detail_page = detail if detail is not None else load("detail.html")
        self.file_mode = file_mode

    def get(self, url, params=None, headers=None):
        if "Home/Index" in url:
            self.index_calls += 1
            return load("index.html")
        if "/Home/Detail/" in url:
            self.detail_calls.append(url)
            return self.detail_page
        raise AssertionError(f"unexpected GET {url}")

    def post_form(self, url, data, headers=None):
        self.posts.append({"url": url, "data": data, "headers": headers})
        return load("search.json")

    def get_bytes(self, url, headers=None):
        self.file_calls.append(url)
        if self.file_mode == "inline-only" and "Inline=true" not in url:
            raise HttpError("HTTP 404 for " + url)
        if self.file_mode == "html":
            return b"<html>viewer</html>", "text/html; charset=utf-8", {}
        if "aaaaaaaa-" in url or "31272a46-" in url or "4573a138-" in url:
            return b"JPEGDATA", "image/jpeg", {}
        return b"%PDF-1.4 fake", "application/pdf", {"Content-Disposition": 'attachment; filename="POS-99586.pdf"'}


class SearchTest(unittest.TestCase):
    def setUp(self):
        self.http = FakeHttp()
        self.client = api.ElelongClient(http=self.http)

    def test_token_fetched_once(self):
        self.client.search()
        self.client.search()
        self.assertEqual(self.http.index_calls, 1)

    def test_posts_form_encoded_with_token(self):
        self.client.search()
        post = self.http.posts[-1]
        self.assertTrue(post["url"].endswith("/Home/SearchAuction"))
        self.assertEqual(post["data"]["__RequestVerificationToken"], "FAKE-TOKEN-123")
        self.assertEqual(post["headers"]["X-Requested-With"], "XMLHttpRequest")

    def test_filters(self):
        self.client.search(
            state="Selangor",
            price_range="<=500k",
            land_use="residential",
            tenure="freehold",
            restriction="bumiputera",
            address="cheras",
            page=3,
            page_size=10,
        )
        data = self.http.posts[-1]["data"]
        self.assertEqual(data["state"], 16)
        self.assertEqual(data["priceRange"], 500000)
        self.assertEqual(data["landUsed"], 4)
        self.assertEqual(data["tenure"], 1)
        self.assertEqual(data["restrictionInInterest"], 1)
        self.assertEqual(data["propertyAddress"], "cheras")
        self.assertEqual(data["pageIndex"], 2)
        self.assertEqual(data["pageSize"], 10)

    def test_result_shape(self):
        result = self.client.search()
        self.assertEqual(result["total"], 10)
        self.assertEqual(len(result["auctions"]), 2)
        self.assertEqual(result["last_page"], 1)
        first = result["auctions"][0]
        self.assertEqual(first["id"], 99316)
        self.assertEqual(first["state"], "Selangor")
        self.assertEqual(first["reserved_price"], 660000.0)
        self.assertEqual(first["auction_at"], "2027-01-05T09:00")
        self.assertTrue(first["url"].endswith("/Home/Detail/99316"))
        self.assertIn("Jalan Damai Perdana", first["address"])

    def test_unknown_filter(self):
        with self.assertRaises(ValueError):
            self.client.search(state="Atlantis")


class DetailTest(unittest.TestCase):
    def setUp(self):
        self.http = FakeHttp()
        self.client = api.ElelongClient(http=self.http)

    def test_detail_by_url(self):
        detail = self.client.detail("https://elelong.kehakiman.gov.my/BidderWeb/Home/Detail/99586")
        self.assertEqual(detail["id"], "99586")
        self.assertEqual(detail["case_number"], "WA-38-2673-06/2026")
        self.assertEqual(self.http.detail_calls[-1].rsplit("/", 1)[-1], "99586")

    def test_detail_rejects_garbage(self):
        with self.assertRaises(ValueError):
            self.client.detail("not-a-listing")

    def test_pos_download(self):
        result = self.client.pos("99586")
        self.assertTrue(self.http.file_calls[-1].endswith("DocumentID=0f0f0f0f-1111-2222-3333-444444444444"))
        self.assertEqual(result["filename"], "POS-99586.pdf")  # already carries the id
        self.assertEqual(result["content_type"], "application/pdf")
        self.assertTrue(result["content"].startswith(b"%PDF"))

    def test_pos_falls_back_to_inline_viewer(self):
        http = FakeHttp(file_mode="inline-only")
        result = api.ElelongClient(http=http).pos("99586")
        self.assertIn("Inline=true", result["url"])
        self.assertTrue(result["content"].startswith(b"%PDF"))

    def test_pos_rejects_viewer_page(self):
        http = FakeHttp(file_mode="html")
        with self.assertRaises(HttpError):
            api.ElelongClient(http=http).pos("99586")

    def test_detail_is_topped_up_from_the_search_row(self):
        client = api.ElelongClient(http=FakeHttp())
        client.search = lambda **kwargs: {
            "auctions": [{"id": "99586", "court": "Shah Alam High Court",
                          "bank": "Malayan Banking Berhad", "owner": "LEE KAH SENG",
                          "status": "Active"}],
            "total": 1, "page": 1, "page_size": 100, "last_page": 1,
        }
        detail = client.detail("99586")
        self.assertEqual(detail["court"], "Shah Alam High Court")
        self.assertEqual(detail["bank"], "Malayan Banking Berhad")
        self.assertEqual(detail["owner"], "LEE KAH SENG")
        self.assertEqual(detail["status"], "Active")

    def test_locate_walks_through_keywords(self):
        client = api.ElelongClient(http=FakeHttp())
        seen = []

        def search(**kwargs):
            seen.append(kwargs.get("address"))
            found = [] if len(seen) < 2 else [{"id": "99586", "court": "X"}]
            return {"auctions": found, "total": len(found), "page": 1,
                    "page_size": 100, "last_page": 1}

        client.search = search
        detail = client.detail("99586")
        self.assertEqual(detail["court"], "X")
        self.assertGreaterEqual(len(seen), 2)

    def test_photos_come_from_the_search_row(self):
        """ImageFile is per auction; the detail page sidebar shows other listings."""
        photos = api.ElelongClient(http=FakeHttp()).photos("99316")
        self.assertEqual([photo["document_id"] for photo in photos],
                         ["31272a46-aee4-4029-b2bb-a5d1c5449159"])
        self.assertEqual(photos[0]["source"], "search")
        self.assertEqual(photos[0]["filename"], "99316-1.jpg")
        self.assertEqual(photos[0]["content_type"], "image/jpeg")

    def test_each_listing_gets_its_own_photo(self):
        client = api.ElelongClient(http=FakeHttp())
        self.assertEqual([photo["document_id"] for photo in client.photos("99316")],
                         ["31272a46-aee4-4029-b2bb-a5d1c5449159"])
        self.assertEqual([photo["document_id"] for photo in client.photos("99343")],
                         ["4573a138-78a9-460b-b719-d2847232e213"])

    def test_photos_never_include_the_other_auctions_sidebar(self):
        photos = api.ElelongClient(http=FakeHttp()).photos("99316")
        self.assertFalse([photo for photo in photos if photo["document_id"].startswith("aaaaaaaa-")])

    def test_photos_respect_limit(self):
        self.assertEqual(len(api.ElelongClient(http=FakeHttp()).photos("99316", limit=1)), 1)

    def test_photos_fall_back_to_the_detail_page(self):
        client = api.ElelongClient(http=FakeHttp())
        client.locate = lambda row_id, detail: {"id": row_id}   # no ImageFile
        client.http.detail_page = load("detail.html").replace(
            '<div class="col-md-4 col-xs-12 other-auctions-col">',
            '<div class="property-photo"><img src="https://efs.kehakiman.gov.my/EFSWeb/'
            'DocDownloader.aspx?DocumentID=bbbbbbbb-0000-0000-0000-000000000009"></div>'
            '<div class="col-md-4 col-xs-12 other-auctions-col">',
        )
        photos = client.photos("99586")
        self.assertEqual([photo["document_id"] for photo in photos],
                         ["bbbbbbbb-0000-0000-0000-000000000009"])
        self.assertEqual(photos[0]["source"], "detail")

    def test_pos_missing_document(self):
        http = FakeHttp(detail="<html><body>no document here</body></html>")
        client = api.ElelongClient(http=http)
        with self.assertRaises(HttpError):
            client.pos("99586")


class FilenameTest(unittest.TestCase):
    def test_extension_from_content_type(self):
        self.assertEqual(api.filename("1", "application/pdf"), "POS-1.pdf")
        self.assertEqual(api.filename("1", "image/jpeg"), "POS-1.jpg")
        self.assertEqual(api.filename("1", ""), "POS-1.bin")

    def test_header_wins_but_keeps_the_listing_id(self):
        headers = {"Content-Disposition": 'attachment; filename="Proclamation.pdf"'}
        self.assertEqual(api.filename("1", "application/pdf", headers), "1 - Proclamation.pdf")

    def test_portal_name_is_prefixed_and_sanitised(self):
        headers = {"Content-Disposition":
                   'attachment; filename="Perisytiharan Jualan (20201222) +@001.pdf"'}
        self.assertEqual(api.filename("99586", "application/pdf", headers),
                         "99586 - Perisytiharan Jualan (20201222) +@001.pdf")
        headers = {"Content-Disposition": 'attachment; filename="a/b:c.pdf"'}
        self.assertEqual(api.filename("7", "application/pdf", headers), "7 - a_b_c.pdf")

    def test_name_already_has_the_id(self):
        headers = {"Content-Disposition": 'attachment; filename="POS-99586.pdf"'}
        self.assertEqual(api.filename("99586", "application/pdf", headers), "POS-99586.pdf")


if __name__ == "__main__":
    unittest.main()
