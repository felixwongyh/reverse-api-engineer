import unittest

from auctionnetwork_cli.parse import (
    clean_address,
    money,
    pairs,
    parse_date,
    parse_time,
    sizes,
    split_datetime,
    text,
)


class TextTest(unittest.TestCase):
    def test_flattens_and_unescapes(self):
        self.assertEqual(text("<b>RM</b>&nbsp;1,000\n <i>x</i>"), "RM 1,000 x")

    def test_blank(self):
        self.assertEqual(text(None), "")
        self.assertEqual(text(""), "")


class CleanAddressTest(unittest.TestCase):
    def test_a_leading_separator_is_dropped(self):
        self.assertEqual(clean_address(", Jazz Suites 4 Apartment, Kuching"), "Jazz Suites 4 Apartment, Kuching")
        self.assertEqual(clean_address(" , · Jalan Foo"), "Jalan Foo")

    def test_a_real_address_is_untouched(self):
        self.assertEqual(clean_address("No. 6, Jalan Eco Forest 2/2A"), "No. 6, Jalan Eco Forest 2/2A")
        self.assertEqual(clean_address("3A, Jalan B"), "3A, Jalan B")

    def test_empty_input(self):
        self.assertEqual(clean_address(None), "")
        self.assertEqual(clean_address("   "), "")


class MoneyTest(unittest.TestCase):
    def test_ringgit(self):
        self.assertEqual(money("RM 228,000.00"), 228000.0)

    def test_millions(self):
        self.assertEqual(money("RM 18,000,000.00"), 18000000.0)

    def test_missing(self):
        self.assertIsNone(money("-"))
        self.assertIsNone(money(None))
        self.assertIsNone(money("premium only"))


class DateTest(unittest.TestCase):
    def test_ordinal_day(self):
        self.assertEqual(parse_date("28th January 2027 (Thurs)"), "2027-01-28")
        self.assertEqual(parse_date("3rd March 2027 (Wed)"), "2027-03-03")
        self.assertEqual(parse_date("1st April 2027 (Thurs)"), "2027-04-01")

    def test_unknown(self):
        self.assertIsNone(parse_date("TBA"))
        self.assertIsNone(parse_date(""))
        self.assertIsNone(parse_date("32nd January 2027"))


class TimeTest(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(parse_time("11.00AM"), "11:00")
        self.assertEqual(parse_time("2.30PM"), "14:30")
        self.assertEqual(parse_time("10.30AM"), "10:30")
        self.assertEqual(parse_time("12.00PM"), "12:00")
        self.assertEqual(parse_time("12.00AM"), "00:00")
        self.assertIsNone(parse_time("-"))


class DateTimeTest(unittest.TestCase):
    def test_split(self):
        self.assertEqual(
            split_datetime("28th January 2027 (Thurs), 11.00AM"), ("2027-01-28", "11:00")
        )

    def test_date_only(self):
        self.assertEqual(split_datetime("28th January 2027 (Thurs)"), ("2027-01-28", None))


class SizeTest(unittest.TestCase):
    def test_land_and_built_up(self):
        self.assertEqual(
            sizes("1,399.00 sq. ft. / 1,200.00 sq. ft."), (1399.0, "sq. ft.", 1200.0, "sq. ft.")
        )

    def test_missing_built_up(self):
        self.assertEqual(sizes("1,012.00 sq. ft. / -"), (1012.0, "sq. ft.", None, None))

    def test_blank(self):
        self.assertEqual(sizes("-"), (None, None, None, None))
        self.assertEqual(sizes(None), (None, None, None, None))


class PairsTest(unittest.TestCase):
    def test_labels_and_values(self):
        fragment = (
            "<div><dt>Property ID</dt><dd>227984</dd></div>"
            '<div><dt>Status</dt><dd><span class="status-tag active"><i></i> Active</span></dd></div>'
        )
        self.assertEqual(pairs(fragment), {"Property ID": "227984", "Status": "Active"})


if __name__ == "__main__":
    unittest.main()
