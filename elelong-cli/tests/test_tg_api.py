import json
import unittest

from elelong_cli.tg.api import TelegramApi, _guess_type


class PhotosTest(unittest.TestCase):
    def setUp(self):
        self.api = TelegramApi("token")
        self.calls = []
        self.api.call = lambda method, params=None, files=None: (
            self.calls.append((method, params, files)) or {}
        )

    def photos(self, count):
        return [(f"{i}.jpg", b"x", "image/jpeg") for i in range(count)]

    def test_single_photo_uses_send_photo(self):
        self.api.send_photos(1, self.photos(1), caption="hi")
        method, params, files = self.calls[0]
        self.assertEqual(method, "sendPhoto")
        self.assertEqual(params["caption"], "hi")
        self.assertIn("photo", files)

    def test_ten_photos_is_one_album(self):
        self.api.send_photos(1, self.photos(10), caption="hi")
        self.assertEqual([c[0] for c in self.calls], ["sendMediaGroup"])
        self.assertEqual(len(self.calls[0][2]), 10)

    def test_twenty_three_photos_become_three_albums(self):
        self.api.send_photos(1, self.photos(23), caption="23 张")
        self.assertEqual([len(c[2]) for c in self.calls], [10, 10, 3])
        self.assertTrue(all(c[0] == "sendMediaGroup" for c in self.calls))

    def test_caption_only_on_the_first_album(self):
        self.api.send_photos(1, self.photos(12), caption="12 张")
        first = json.loads(self.calls[0][1]["media"])
        second = json.loads(self.calls[1][1]["media"])
        self.assertEqual(first[0]["caption"], "12 张")
        self.assertNotIn("caption", second[0])

    def test_no_photos_is_a_noop(self):
        self.assertEqual(self.api.send_photos(1, []), [])

    def test_content_type_from_filename(self):
        self.assertEqual(_guess_type("a.PDF"), "application/pdf")
        self.assertEqual(_guess_type("a.jpg"), "image/jpeg")
        self.assertEqual(_guess_type("a.unknown"), "application/octet-stream")


if __name__ == "__main__":
    unittest.main()
