import contextlib
import io
import json
import unittest

from auctionnetwork_cli import cli, cross
from auctionnetwork_cli.http import HttpError
from auctionnetwork_cli.ncm import SiteBlocked

LOT = {
    "address": "Residensi Bukit Tiara, Jalan Karunmas 10, 43200 Cheras",
    "auction_date": "2026-12-31",
    "auction_time": "09:30",
    "reserved_price": 261000,
    "title": "Residensi Bukit Tiara",
    "url": "https://www.auctionnetwork.com.my/properties/155336",
}


class Fake:
    def __init__(self, entries=None, boom=None):
        self.entries = entries or []
        self.boom = boom
        self.calls = []

    def find(self, address, limit=2):
        self.calls.append(("find", address, limit))
        if self.boom:
            raise self.boom
        return self.entries[:limit]

    def match(self, date, clock=None, limit=2):
        self.calls.append(("match", date, clock, limit))
        if self.boom:
            raise self.boom
        return self.entries[:limit]


class RunTest(unittest.TestCase):
    def test_one_pass_covers_every_source_including_failures(self):
        clients = {
            "arena": Fake([{"ref": "AR-1", "address": "Bukit Tiara", "score": 0.9, "reserve_price": 250000,
                            "auction_when": "31/12 09:30", "bank": "PBB", "url": "https://arena/1"}]),
            "ncm": Fake(boom=SiteBlocked("cloudflare")),
            "ehsan": Fake(boom=HttpError("503")),
            "heritage": Fake([]),
        }
        rows = cross.run(clients, LOT, limit=2)
        by_source = {row["source"]: row for row in rows}
        self.assertEqual(by_source["arena"]["status"], "ok")
        self.assertEqual(by_source["ncm"]["status"], "blocked")
        self.assertEqual(by_source["ehsan"]["status"], "error")
        self.assertEqual(by_source["heritage"]["status"], "empty")
        self.assertEqual(len(rows), 4)  # only the sources we passed in
        self.assertIn("503", by_source["ehsan"]["error"])

    def test_limit_and_only(self):
        arena = Fake([{"ref": f"AR-{i}", "address": "x", "score": 0.8 - i / 10} for i in range(3)])
        clients = {"arena": arena, "pah": Fake([])}
        rows = cross.run(clients, LOT, limit=2, only=("arena",))
        self.assertEqual([row["source"] for row in rows], ["arena"])
        self.assertEqual(len(rows[0]["hits"]), 2)
        self.assertEqual(arena.calls[0], ("find", LOT["address"], 2))

    def test_hit_normalises_every_naming_scheme(self):
        ncm = Fake([{"reference": "PTC917513", "reserved_price": 200000, "plaintiff": "Public Bank",
                     "address": "Unit B-6-12", "score": 0.77, "url": "https://ncm/1"}])
        palma = Fake([{"id": 12, "price": 190000, "bank": "Maybank", "score": 0.6}])
        rows = {row["source"]: row for row in cross.run({"ncm": ncm, "palma": palma}, LOT, limit=1)}
        ncm_hit = rows["ncm"]["hits"][0]
        self.assertEqual(ncm_hit["ref"], "PTC917513")
        self.assertEqual(ncm_hit["price"], 200000)
        self.assertEqual(ncm_hit["bank"], "Public Bank")
        palma_hit = rows["palma"]["hits"][0]
        self.assertEqual(palma_hit["ref"], 12)
        self.assertEqual(palma_hit["price"], 190000)

    def test_event_matches_are_not_flagged_weak(self):
        praise = Fake([{"ref": "RHB-270105-1430", "address": "https://praisemillion.com.my", "score": 0.9}])
        rows = cross.run({"praise": praise}, LOT, limit=1)
        self.assertEqual(rows[0]["hits"][0]["strength"], "strong")

    def test_praise_is_asked_by_event_date_not_address(self):
        praise = Fake([{"ref": "AMB-270106-1100", "event": "AMB", "score": 0.6}])
        cross.run({"praise": praise}, LOT, limit=1)
        self.assertEqual(praise.calls[0], ("match", "2026-12-31", "09:30", 1))

    def test_summary_counts(self):
        clients = {
            "arena": Fake([{"ref": "a", "score": 0.9}]),
            "ncm": Fake(boom=SiteBlocked("x")),
            "pah": Fake(boom=RuntimeError("boom")),
            "ehsan": Fake([]),
        }
        stats = cross.summary(cross.run(clients, LOT, limit=1))
        self.assertEqual(
            stats,
            {"checked": 4, "matched": 1, "empty": 1, "blocked": 1, "errors": 1,
             "hits": 1, "strong": 0, "road": 0, "weak": 1},
        )


class StrengthTest(unittest.TestCase):
    QUERY = "Jalan Sayang 1, Green Residence, 43200 Cheras, Selangor"

    def test_same_street_is_strong(self):
        self.assertEqual(
            cross.strength(self.QUERY, "Unit No. C-32-3, Block C, Jalan Sayang 1, Green Residence, 43200 Cheras"),
            "strong",
        )

    def test_same_project_without_the_street_is_strong(self):
        self.assertEqual(cross.strength(self.QUERY, "Green Residence, Cheras, 43200"), "strong")

    def test_postcode_only_is_weak(self):
        # the real false positive: a different project that shares only 43200 Cheras
        self.assertEqual(
            cross.strength(self.QUERY, "Unit No. B-13A-03A, Vina Residency, 43200 Cheras, Selangor"),
            "weak",
        )

    def test_a_shared_road_alone_is_not_strong(self):
        # the real false positive: Taman Kopeks (off Jalan Tuaran) vs another
        # taman on the same road, hundreds of metres apart
        self.assertEqual(
            cross.strength(
                "Taman Kopeks Phase II, Off Jalan Tuaran, 88450 Kota Kinabalu, Sabah",
                "Rumah Teres 1 Tingkat, Taman Inanam Laut Fasa 2, Jalan Tuaran, 88450",
            ),
            "road",
        )

    def test_sharing_only_the_city_is_weak(self):
        self.assertEqual(
            cross.strength(
                "Taman Kopeks Phase II, Off Jalan Tuaran, 88450 Kota Kinabalu, Sabah",
                "Rumah Teres 1 Tingkat, Taman Inanam Laut Fasa 2, Kota Kinabalu, Sabah",
            ),
            "weak",
        )

    def test_strong_hits_are_sorted_first(self):
        entries = [
            {"ref": "weak", "address": "Vina Residency, 43200 Cheras", "score": 0.51},
            {"ref": "strong", "address": "Jalan Karunmas 10, Residensi Bukit Tiara", "score": 0.4},
        ]
        rows = cross.run({"arena": Fake(entries)}, LOT, limit=2)
        self.assertEqual([item["ref"] for item in rows[0]["hits"]], ["strong", "weak"])


class CliCrossTest(unittest.TestCase):
    def run_cli(self, argv, clients, lot=LOT):
        out, err = io.StringIO(), io.StringIO()
        original_client, original_clients = cli.make_client, cli.cross_clients

        class AnClient:
            def detail(self, target):
                return dict(lot)

        cli.make_client = lambda args: AnClient()
        cli.cross_clients = lambda args: clients
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(argv)
        finally:
            cli.make_client, cli.cross_clients = original_client, original_clients
        return code, out.getvalue(), err.getvalue()

    def test_text_output_shows_every_source_once(self):
        clients = {
            "arena": Fake([{"ref": "AR-1", "address": "Bukit Tiara", "score": 0.91,
                            "reserve_price": 250000, "auction_when": "31/12 09:30", "bank": "PBB",
                            "url": "https://arena/1"}]),
            "ncm": Fake(boom=SiteBlocked("cloudflare")),
            "ehsan": Fake([]),
        }
        code, out, _err = self.run_cli(["cross", "155336"], clients)
        self.assertEqual(code, 0)
        self.assertIn("Residensi Bukit Tiara", out)
        self.assertIn("✅ arena", out)
        self.assertIn("AR-1", out)
        self.assertIn("RM 250,000", out)
        self.assertIn("⛔ ncm", out)
        self.assertIn("· ehsan", out)
        self.assertIn("3 个来源：1 有命中 / 1 无匹配 / 1 被挡 / 0 出错，共 1 条", out)

    def test_weak_hits_are_not_marked_as_confirmed(self):
        clients = {
            "heritage": Fake([{"ref": "H-1", "address": "Dutamas, Kuala Lumpur", "score": 0.8,
                               "reserve_price": 600000}]),
        }
        code, out, _err = self.run_cli(["cross", "155336"], clients)
        self.assertEqual(code, 0)
        self.assertIn("❓ heritage", out)
        self.assertNotIn("✅ heritage", out)
        self.assertIn("只是同一条路或同一个区", out)

    def test_json_output(self):
        clients = {"arena": Fake([{"ref": "AR-1", "score": 0.9, "reserve_price": 1}])}
        code, out, _err = self.run_cli(["cross", "155336", "--json"], clients)
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["property"]["address"], LOT["address"])
        self.assertEqual(payload["summary"]["matched"], 1)
        self.assertEqual(payload["results"][0]["hits"][0]["ref"], "AR-1")

    def test_nothing_matched_exits_one(self):
        code, out, _err = self.run_cli(["cross", "155336"], {"arena": Fake([])})
        self.assertEqual(code, 1)
        self.assertIn("0 有命中", out)

    def test_strict_drops_weak_hits(self):
        clients = {"arena": Fake([{"ref": "AR-1", "address": "Vina Residency, 43200 Cheras", "score": 0.51}])}
        code, out, _err = self.run_cli(["cross", "155336", "--strict"], clients)
        self.assertEqual(code, 1)
        self.assertIn("· arena", out)
        code, out, _err = self.run_cli(["cross", "155336"], clients)
        self.assertEqual(code, 0)
        self.assertIn("[0.51?]", out)

    def test_sources_subset_and_typo(self):
        clients = {"arena": Fake([]), "pah": Fake([])}
        code, out, _err = self.run_cli(["cross", "155336", "--sources", "pah"], clients)
        self.assertEqual(code, 1)
        self.assertNotIn("arena", out)
        code, _out, err = self.run_cli(["cross", "155336", "--sources", "arena,nope"], clients)
        self.assertEqual(code, 2)
        self.assertIn("unknown source(s): nope", err)


if __name__ == "__main__":
    unittest.main()


class UnitNumberTest(unittest.TestCase):
    """Same project, different unit is not the same lot."""

    def test_unit_numbers_are_extracted(self):
        self.assertEqual(cross.units("Unit No. MK3-30-06, Arte Mont Kiara"), {"MK3-30-06"})
        self.assertEqual(cross.units("B-13A-03A, Vina Residency"), {"B-13A-03A"})
        self.assertEqual(cross.units("2027-01-11 14:30"), set())

    def test_a_different_unit_is_flagged(self):
        lot = {
            "address": "Unit No. MK3-30-06, Arte Mont Kiara, Jalan Sultan Haji Ahmad Shah",
            "reserved_price": 580000,
        }
        entries = [
            {"ref": "same", "address": "Unit MK3-30-06, Arte Mont Kiara", "score": 0.9},
            {"ref": "other", "address": "Unit MK2-01-10, Arte Mont Kiara", "score": 0.9},
        ]
        rows = cross.run({"rajan": Fake(entries)}, lot, limit=2)
        hits = rows[0]["hits"]
        self.assertEqual([item["ref"] for item in hits], ["same", "other"])
        self.assertEqual(hits[0]["unit"], "same")
        self.assertEqual(hits[1]["unit"], "different")

    def test_the_flag_shows_up_in_the_text_output(self):
        lot = {"address": "Unit No. MK3-30-06, Arte Mont Kiara", "reserved_price": 1}
        rows = cross.run(
            {"rajan": Fake([{"ref": "other", "address": "Unit MK2-01-10, Arte Mont Kiara", "score": 0.9}])},
            lot,
            limit=1,
        )
        out = "\n".join(cross.render(rows, lot))
        self.assertIn("同一楼盘但单位号不同", out)
