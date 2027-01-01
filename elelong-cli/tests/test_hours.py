import unittest
from datetime import datetime

from elelong_cli import hours


def at(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M")


class ClosedTest(unittest.TestCase):
    def test_evening_boundaries(self):
        self.assertFalse(hours.is_closed(at("2027-01-01 19:59")))
        self.assertTrue(hours.is_closed(at("2027-01-01 20:00")))
        self.assertTrue(hours.is_closed(at("2027-01-02 03:00")))

    def test_morning_boundaries(self):
        self.assertTrue(hours.is_closed(at("2027-01-02 05:59")))
        self.assertFalse(hours.is_closed(at("2027-01-02 06:00")))
        self.assertFalse(hours.is_closed(at("2027-01-02 12:00")))

    def test_next_open_before_dawn_is_same_day(self):
        self.assertEqual(hours.next_open(at("2027-01-02 03:00")), at("2027-01-02 06:05"))

    def test_next_open_after_dusk_is_tomorrow(self):
        self.assertEqual(hours.next_open(at("2027-01-02 21:00")), at("2027-01-03 06:05"))

    def test_seconds_until_open(self):
        self.assertEqual(hours.seconds_until_open(at("2027-01-02 05:05")), 3600)
        self.assertEqual(hours.seconds_until_open(at("2027-01-02 19:00")), 0)


if __name__ == "__main__":
    unittest.main()
