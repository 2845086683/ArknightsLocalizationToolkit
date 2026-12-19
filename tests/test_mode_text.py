import unittest

from arklocalizer.mode_text import build_modes, check_modes
from arklocalizer.page_catalog import Catalog
from arklocalizer.rogue_atlas import STANDALONE


def make(bands, choices, strings=()):
    catalog = Catalog()
    data = [{"detail": {"SANDBOX_V3": {"sandbox_2": {"bandDataMap": {
        "band": {"levelList": rows}}}}}} for rows in bands]
    rogue = [{"details": {topic: {"choices": {"first": {"description": label}}}
                          for topic, label in rows.items()}} for rows in choices]
    stats = build_modes(rogue, data, strings, catalog)
    return catalog.rules, stats


class ModeTextTests(unittest.TestCase):
    def test_nested_levels_join_by_id_only(self):
        a = [{"level": 1, "effectDesc": "Farmer"}, {"level": 2, "effectDesc": "Merchant"},
             {"level": 3, "effectDesc": "Mismatched 12%"}]
        b = [{"level": 2, "effectDesc": "筹划经营"}, {"level": 1, "effectDesc": "精耕细作"},
             {"level": 3, "effectDesc": "效果15%"}]
        rows, stats = make((a, b), ({}, {}))
        self.assertEqual(rows["play.sandbox"], {"Farmer": "精耕细作", "Merchant": "筹划经营"})
        self.assertEqual(stats["different_values"], 1)
        a.append(a[0])
        self.assertNotIn("play.sandbox", make((a, b), ({}, {}))[0])

    def test_display_collisions_and_refresh(self):
        a = {"rogue_2": "<@ro2.get>Kettle</> –30%", "rogue_5": "Kettle -30%"}
        b = {"rogue_2": "热水壶-30%", "rogue_5": "水壶-30%"}
        rows, stats = make(([], []), (a, b))
        self.assertEqual(stats["topic_variants"], 2)
        self.assertEqual(rows["play.rogue"]["Kettle -30%"], "")
        self.assertEqual(rows["play.rogue#rogue_5"]["Kettle -30%"], b["rogue_5"])
        b["rogue_5"] = b["rogue_2"]
        current = Catalog()
        current.rules = make(([], []), (a, b))[0]
        current.retain(rows)
        self.assertEqual(current.rules["play.rogue"]["Kettle -30%"], b["rogue_2"])
        self.assertNotIn("play.rogue#rogue_5", current.rules)

    def test_punctuation_and_topic_guard(self):
        rows, stats = make(([], []), ({"rogue_5": "Toss", "rogue_4": "Toss"},
                                      {"rogue_5": "投出。（通宝）", "rogue_4": "投出（通宝）"}))
        self.assertEqual(rows["play.rogue"]["Toss"], "投出（通宝）")
        with self.assertRaises(ValueError):
            check_modes(dict(stats, topics={"rogue_5": 1}), stats)
        with self.assertRaises(ValueError):
            check_modes({}, stats)

    def test_implicit_starting_blueprint(self):
        a = [{"level": 1, "effectDesc": "・初期所持：設計図-道具×1"},
             {"level": 2, "effectDesc": "・初期所持：設計図-道具×10"}]
        b = [{"level": i, "effectDesc": "·初始携带道具图纸"} for i in (1, 2)]
        rows, _ = make((a, b), ({}, {}))
        self.assertEqual(rows["play.sandbox"], {a[0]["effectDesc"]: b[0]["effectDesc"]})

    def test_archive_headers(self):
        for kind in ("blank", "fight", "resource", "unsound", "treasure"):
            self.assertTrue(STANDALONE.fullmatch(f"rogue5_{kind}_icon"))
        self.assertFalse(STANDALONE.fullmatch("rogue5_unrelated_icon"))
