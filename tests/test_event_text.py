"""Regression tests for cross-region event calendars and rotating content."""
from collections import Counter
from pathlib import Path
import tempfile
import unittest

from arklocalizer.event_text import build_events, event_fields, loading
from arklocalizer.page_catalog import Catalog, check_event_coverage
from arklocalizer.util import write_json


class EventTests(unittest.TestCase):
    def test_event_dates_and_rewards_are_region_specific(self):
        cat, stats = Catalog(), Counter()
        event_fields({"title": "Ends March 21", "content": "Claim 12", "nodes": {"id": "x", "name": "Wrong"}},
                     {"title": "9月6日结束", "content": "领取<color=#123456>１２</color>个",
                      "nodes": {"id": "y", "name": "错误"}}, "event.activity", cat, stats)
        cat.retain({"event.activity": {"Ends March 21": "过期日期"}})
        self.assertEqual(cat.rules["event.activity"],
                         {"Ends March 21": "", "Claim 12": "领取<color=#123456>１２</color>个"})
        self.assertEqual(stats["event_id_conflicts"], 1)
        self.assertEqual(stats["event_number_conflicts"], 1)

    def test_reordered_missions_and_unknown_arrays(self):
        catalog = Catalog()
        left = {"missions": [dict(missionId="1", description="First"),
                             dict(missionId="2", description="Second")],
                "anonymous": [dict(title="Misaligned")]}
        right = {"missions": [dict(missionId="2", description="二"),
                              dict(missionId="3", description="三"),
                              dict(missionId="1", description="一")],
                 "anonymous": [dict(title="错配")]}
        event_fields(left, right, "event.activity", catalog, Counter())
        self.assertEqual(catalog.rules["event.activity"], {"First": "一", "Second": "二"})

    def test_updated_title_expired_activity_and_collisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            roots = tuple(Path(tmp) / locale for locale in ("en", "cn"))
            for root, labels in zip(roots, (("Shared", "Shared"), ("消耗品", "消耗"))):
                stages = {key: dict(stageId=key, stageType="ACTIVITY", levelId=key, name=name)
                          for key, name in zip(("new", "second"), labels)}
                stages["reuse"] = dict(stageId="reuse", levelId=root.name, name="Bad" if root == roots[0] else "错")
                write_json(root / "gamedata/excel/stage_table.json", dict(stages=stages))
            cat = Catalog()
            stats = build_events(roots, "en", cat)
            cat.retain({"stage.name": {"Past": "过去", "Shared": "旧译"},
                        "stage.name#new": {"Shared": "旧译"}})
            self.assertEqual(stats["activity_stages"], 2)
            self.assertEqual(stats["stage_conflicts"], 1)
            self.assertEqual(cat.rules["stage.name"], {"Shared": "", "Past": "过去"})
            self.assertEqual(cat.rules["stage.name#new"]["Shared"], "消耗品")
            self.assertEqual(cat.rules["stage.name#second"]["Shared"], "消耗")

    def test_brief_joins_renamed_asset_by_story_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            roots = tuple(Path(tmp) / region for region in ("jp", "cn"))
            for root, filename, message in zip(roots, ("new", "old"), ("前半{@nbs}後半", "前文{@nbs}后文")):
                folder = root / "gamedata/story/[uc]info/side"
                folder.mkdir(parents=True)
                (folder / (filename + ".txt")).write_text(message + "\n", encoding="utf8")
                row = dict(storyId="X", storyInfo="info/Side/" + filename)
                write_json(root / "gamedata/excel/story_review_table.json", {"act": {"infoUnlockDatas": [row]}})
            cat = Catalog()
            stats = build_events(roots, "jp", cat)
            self.assertEqual(stats["brief_paired"], 1)
            self.assertEqual(cat.rules["brief.body#side/new"], {"前半 後半": "前文\u00a0后文"})

    def test_unkeyed_tips_ignore_insertions_and_ambiguous_anchors(self):
        source = "The longer the Recruitment timer, the more likely it is to match the desired tags"
        target = "公开招募的时间越充足，越有可能找到符合要求的候选人"
        tip = lambda text: {"tip": text, "category": "GACHA"}
        a, b = {"tips": [tip(source)]}, {"tips": [tip("新增"), tip(target)]}
        cat = Catalog()
        loading((a, b), "en", cat, Counter())
        self.assertEqual(cat.rules["loading.tip"], {source: target})
        b["tips"].append(tip(target + "。"))
        cat = Catalog()
        loading((a, b), "en", cat, Counter())
        self.assertFalse(cat.rules)

    def test_new_tip_ids_and_crisis_fields_supersede_templates(self):
        with tempfile.TemporaryDirectory() as tmp:
            roots = tuple(Path(tmp) / region for region in ("en", "cn"))
            for root, text, desc in zip(roots, ("Never indexed before", "新增提示"),
                                        ("All enemies gain +60% ATK", "新赛季专用说明，攻击力+60%")):
                folder = root / "gamedata/excel"
                write_json(folder / "tip_table.json", {"tips": [dict(tipId="new", tip=text)]})
                write_json(folder / "crisis_v99_table.json", {"nodes": [dict(nodeId="n", desc=desc)]})
            cat = Catalog()
            build_events(roots, "en", cat)
            self.assertEqual(cat.rules["loading.tip"]["Never indexed before"], "新增提示")
            self.assertEqual(cat.rules["event.crisis"]["All enemies gain +60% ATK"], "新赛季专用说明，攻击力+60%")
            self.assertIn("All enemies gain {0}% ATK", cat.rules["crisis.live"])

    def test_coverage_guard_checks_fresh_data(self):
        check_event_coverage({"brief_paired": 91}, {"brief_paired": 100})
        for field in ("stage_paired", "brief_paired", "loading_paired", "activity_stages"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                check_event_coverage({}, {field: 100})
        for field in ("activity_paired", "event.activity_fields", "world_tips"):
            check_event_coverage({field: 60}, {field: 100})
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field.replace(".", r"\.")):
                check_event_coverage({field: 0}, {field: 100})
