import unittest

from elelong_cli import parse


class MoneyTest(unittest.TestCase):
    def test_rm(self):
        self.assertEqual(parse.money("RM 1,234,567.00"), 1234567.0)
        self.assertEqual(parse.money("Harga Reserve RM250,000"), 250000.0)

    def test_empty(self):
        self.assertIsNone(parse.money(""))
        self.assertIsNone(parse.money(None))
        self.assertIsNone(parse.money("tiada"))


class DateTest(unittest.TestCase):
    def test_numeric(self):
        self.assertEqual(parse.malay_date("12/03/2027"), "2027-03-12")
        self.assertEqual(parse.malay_date("12-03-2027"), "2027-03-12")
        self.assertEqual(parse.malay_date("2027-03-12"), "2027-03-12")

    def test_malay_month(self):
        self.assertEqual(parse.malay_date("5 Mac 2027"), "2027-03-05")
        self.assertEqual(parse.malay_date("22 Dis 2026"), "2026-12-22")
        self.assertEqual(parse.malay_date("3 Ogos 2026"), "2026-08-03")

    def test_unknown(self):
        self.assertIsNone(parse.malay_date("akan diumumkan"))
        self.assertIsNone(parse.malay_date(None))


class CleanTest(unittest.TestCase):
    def test_strips_tags_and_entities(self):
        self.assertEqual(parse.clean("<b>Rumah</b>&nbsp;Terrace\n  Lot"), "Rumah Terrace Lot")

    def test_title(self):
        self.assertEqual(parse.title("<html><head><title> e-Lelong : Utama </title></head>"), "e-Lelong : Utama")


if __name__ == "__main__":
    unittest.main()
