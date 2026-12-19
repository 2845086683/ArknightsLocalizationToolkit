"""Direct loader contracts. Fixtures do not require a game, network or .NET."""
import gzip
import hashlib
import json
import struct
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from arklocalizer.interop import DEST, PROFILE, SOURCE, normalize_metadata, refresh_input
from arklocalizer.launcher_backend import LauncherConfig, rebuild_commands
from arklocalizer.libraries import MANIFEST, identify, verify, word_entries
from arklocalizer.page_catalog import Catalog, PAGE_PATH, validate_catalog, compatible_v3, index_relic_conflicts
from arklocalizer.rogue_atlas import add_rogue_art, atlas_rows, selected
from arklocalizer.scan import _managed_translation_files
from arklocalizer.story_context import SEP, align, collect_context, parse_script
from arklocalizer.ui_context import build_building, build_formats, build_ui
from arklocalizer.display_scan import build_buff_tokens, build_home_conditions, build_profiles, build_relic_grades, scan_display
from arklocalizer.runtime import _matches_game
from arklocalizer.home_art import INDEX, build_art, valid_png
from arklocalizer.updates import update_library
from arklocalizer.util import write_json


def page_bytes(locale="en", schema=1, target="围攻"):
    data = dict(schema=schema, locale=locale, revision="different", rules={"home.tmName": {"Siege": target}})
    return gzip.compress(json.dumps(data).encode(), mtime=0)


def entry(name, data):
    return {"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


class PageTests(unittest.TestCase):
    def test_base_status_skill_and_composed_unlock_are_scoped(self):
        with tempfile.TemporaryDirectory() as tmp:
            roots = [Path(tmp) / loc for loc in ("en", "cn")]
            for root, names in zip(roots, [("Waste Not, Want Not",) * 2, ("“物尽其用”", "余料利用")]):
                write_json(root / "gamedata/excel/building_data.json", {
                    "buffs": {key: {"buffName": name} for key, name in zip(("dorm", "device"), names)}})
            cat = Catalog()
            build_building(roots, [
                {"BUILDING_BROOM_TRAINING_FINISH": "Done", "BUILDING_BROOM_HIRE_FINISH_STATE": "Done",
                 "BUILDING_BUFF_UNLOCK_EVOLVE_PHASE": "Elite {0}", "BUILDING_BUFF_UNLOCK_LEVEL": "Lv.{0}",
                 "BUILDING_BUFF_UNLOCK_DESC": " to unlock"},
                {"BUILDING_BROOM_TRAINING_FINISH": "训练完成", "BUILDING_BROOM_HIRE_FINISH_STATE": "联络完成",
                 "BUILDING_BUFF_UNLOCK_EVOLVE_PHASE": "精英阶段{0}", "BUILDING_BUFF_UNLOCK_LEVEL": "等级{0}",
                 "BUILDING_BUFF_UNLOCK_DESC": "后解锁"}], cat)
            self.assertEqual(cat.rules["base.room"]["Done"], "")
            self.assertEqual(cat.rules["base.room#HIRE"]["Done"], "联络完成")
            self.assertEqual(cat.rules["base.room#TRAINING"]["Done"], "训练完成")
            self.assertEqual(cat.rules["base.skill"]["Waste Not, Want Not"], "")
            self.assertEqual(cat.rules["base.skill#dorm"]["Waste Not, Want Not"], "“物尽其用”")
            self.assertEqual(cat.rules["base.skill#device"]["Waste Not, Want Not"], "余料利用")
            self.assertEqual(cat.rules["base.unlock"]["Elite {0} to unlock"], "精英阶段{0}后解锁")
            self.assertEqual(cat.rules["base.unlock"]["Elite {0} Lv.{1} to unlock"], "精英阶段{0} 等级{1}后解锁")

    def test_ui_display_escapes_and_preserved_backslashes(self):
        cat = Catalog()
        cat.pair("prompt", r'Leave?\r\n\"Settings\"', r'确认离开？\n(可在\"设置\"中修改)\path')
        self.assertEqual(cat.rules["prompt"], {'Leave?\n"Settings"': '确认离开？\n(可在"设置"中修改)\\path'})

    def test_same_relic_text_can_depend_on_topic_and_record(self):
        def items(**texts):
            return {"items": {key: {"usage": text} for key, text in texts.items()}}
        left = {"rogue_3": items(a="frozen"), "rogue_5": items(b="frozen", c="frozen")}
        right = {"rogue_3": items(a="冰冻"), "rogue_5": items(b="冻结", c="已冻结")}
        cat = Catalog()
        for topic in left:
            cat.records("rogue.items", left[topic]["items"], right[topic]["items"], "usage")
        index_relic_conflicts(left, right, cat)
        self.assertEqual(cat.rules["rogue.items.usage"]["frozen"], "")
        self.assertEqual(cat.rules["rogue.items.usage#rogue_3"]["frozen"], "冰冻")
        self.assertEqual(cat.rules["rogue.items.usage#rogue_5"]["frozen"], "")
        self.assertEqual(cat.rules["rogue.items.usage#b"]["frozen"], "冻结")
        self.assertEqual(cat.rules["rogue.items.usage#c"]["frozen"], "已冻结")

    def test_rogue_atlas_records_boundaries_and_selectors(self):
        from types import SimpleNamespace

        def packed(value):
            return struct.pack("<I", len(value)) + value + b"\0" * (-len(value) % 4)
        prefix = bytes(28) + packed(b"rogue_5_relic_atlas") + struct.pack("<I", 1)
        blob = prefix + packed(b"img_title") + packed(b"a" * 32) + struct.pack("<6i", 0, 502, 936, 200, 52, 0)
        def read(data):
            obj = SimpleNamespace(type=SimpleNamespace(name="MonoBehaviour"), get_raw_data=lambda: data)
            return list(atlas_rows(SimpleNamespace(objects=[obj])))
        self.assertEqual(read(blob), [("rogue_5_relic_atlas", "img_title", "a" * 32, 0, 502, 936, 200, 52, 0)])
        self.assertFalse(read(blob[:-1]))
        self.assertFalse(read(blob.replace(b"a" * 32, b"z" * 32)))
        for atlas, name in [("rogue_1_common_mode", "btn_new_game"), ("rogue_2_outer_buff", "img_token_bkg"),
                            ("rogue_3_topic_entry_atlas", "btn_game_continue"), ("atlas", "archive"),
                            ("rogue_5_relic_atlas", "img_title"), ("rogue_6_relic_hub", "img_title")]:
            self.assertTrue(selected(atlas, name))
        self.assertFalse(selected("atlas", "sprite_white"))

    def test_rogue_bundle_failure_preserves_cached_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = "refs/rglktp_rogue_2add.123abc.ab"
            write_json(root / "cn/hot_update_list.json", {"versionId": "a-b", "abInfos": [
                {"name": bundle}, {"name": "../rogue_2.123abc.ab"}]})
            old = {"atlas": {"key": {"topic": "2", "archive": False}}}
            art = {}
            with patch("arklocalizer.rogue_atlas.bundle_data", side_effect=OSError("offline")) as fetch:
                stats = add_rogue_art(root, root, art, old)
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(stats["missing"], [bundle])
            self.assertEqual(art["atlas"], old["atlas"])

    def test_process_guard_checks_the_selected_installation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for locale in ("en", "jp"):
                (root / locale).mkdir()
                (root / locale / "Arknights.exe").touch()
            with patch("arklocalizer.runtime._process_image", return_value=root / "jp/Arknights.exe"):
                self.assertFalse(_matches_game(root / "en", "1"))
                self.assertTrue(_matches_game(root / "jp", "1"))
            with patch("arklocalizer.runtime._process_image", return_value=None):
                self.assertTrue(_matches_game(root / "en", "1"))

    def test_profile_sections_require_matching_unlock_gates(self):
        def profile(gate, body):
            return {"handbookDict": {"char_x": {"storyTextAudio": [
                {"stories": [{"storyText": body, "unLockType": gate}]}]}}}
        cat = Catalog()
        src = profile("DIRECT", "Line one\nLine two")
        build_profiles([src, profile("TRUST", "另一段")], cat)
        self.assertNotIn("ui.profile", cat.rules)
        build_profiles([src, profile("DIRECT", "第一行\n第二行")], cat)
        self.assertEqual(cat.rules["ui.profile"]["Line one Line two"], "第一行\n第二行")

    def test_real_module_and_typed_operator_formats(self):
        cat = Catalog()
        cat.pair("ui.module", "Unused Boxing Gloves", "闲置的拳击手套")
        cat.pair("ui.module", "UNUSED_9", "废弃")
        self.assertEqual(cat.rules["ui.module"], {"Unused Boxing Gloves": "闲置的拳击手套"})
        build_formats([{"POTENTIAL_SUCC": "<color=#fff>{0}</color> Potential upgraded!",
                        "ALERT_EVOLVE_NOT_ENOUGH_LEVEL_TEMPLATE": "Promote {0} at {1}"},
                       {"POTENTIAL_SUCC": "{0}潜能提升成功！",
                        "ALERT_EVOLVE_NOT_ENOUGH_LEVEL_TEMPLATE": "{0}提升"}], cat)
        self.assertEqual(cat.rules["ui.formats"], {
            "POTENTIAL_SUCC": "op\x1f{0} Potential upgraded!\x1f{0}潜能提升成功！"})

    def test_home_buttons_and_permanent_images(self):
        entries = json.loads(INDEX.read_text(encoding="utf8"))["files"]
        keys = set()
        for path, width, height, en, cn in entries:
            key = (path.split("/")[0], Path(path).stem)
            self.assertNotIn(key, keys)
            keys.add(key)
            self.assertTrue(width > 0 and height > 0 and en != cn)
        self.assertIn(("[uc]tm_rogue_5", "btn_squad"), keys)
        self.assertFalse(valid_png(b"invalid image", ""))
        index = json.loads(INDEX.read_text(encoding="utf8"))
        mode_names = ["mode/" + row[0] + "/" + Path(row[1]).stem for row in index["modes"]]
        self.assertEqual(len(mode_names), len(set(mode_names)))
        self.assertIn("mode/so/rogue_5", mode_names)
        self.assertTrue(set(index["routes"]) <= set(mode_names))
        for topic in range(1, 6):
            self.assertIn(f"mode/rl{topic}/sign", mode_names)
        for button in ("archieve", "bank", "battlepass", "continue", "give_up",
                       "medal", "month_task", "outer_buff", "start"):
            self.assertIn("mode/rl5/btn_" + button, index["routes"])
        self.assertEqual(index["progress"]["tm_rogue_5"], [59.1, 19.6, 67, 32])
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            data = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", 100, 40) + b"\0"*16
            blob = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
            (cache / "home-buttons").mkdir()
            (cache / "home-buttons" / (blob + ".png")).write_bytes(data)
            fixture = dict(en="e", cn="c", files=[["[uc]tm_a/button.png", 80, 60, "e", blob]],
                           modes=[["so", "path/rogue_5.png", 120, 40, "e", blob]])
            with patch("arklocalizer.home_art.read_json", return_value=fixture), \
                    patch("urllib.request.urlopen", side_effect=AssertionError("network")):
                for loc in ("en", "jp"):
                    result = build_art(loc, {"tm_a"}, cache, {})
                    self.assertEqual(set(result["buttons"]), {"mode/so/rogue_5", "tm_a/button"})
                    self.assertEqual(set(build_art(loc, set(), cache, {})["buttons"]), {"mode/so/rogue_5"})

    def test_global_scan_progress_typed_items_and_collision_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            roots = [Path(tmp) / locale for locale in ("jp", "cn")]
            cat = Catalog()
            for i, root in enumerate(roots):
                excel = root / "gamedata/excel"
                excel.mkdir(parents=True)
                (root / "i18n").mkdir()
                template = ["{1}{0}個を{3}{2}個に変換しますか？", "是否花费{0}{1}兑换{2}{3}"][i]
                (root / "i18n/string_map.txt").write_text("[EXCHANGE_DIAMOND_TEXT]" + template, encoding="utf8")
                write_json(excel / "item_table.json", {"items": {
                    "4002": {"name": ["純正源石", "至纯源石"][i]}, "4003": {"name": "合成玉"}}})
                write_json(excel / "new_table.json", {
                    "monthSquad": {"a": {"taskDes": ["Use a skill–twice", "使用两次技能"][i]}},
                    "label": ["Cheered {0} times", "助威{0}次"][i],
                    "other": ["Cheered {0} times", "喝彩{0}次"][i],
                    "bad": ["Missing {0} slot", "这个没有占位符"][i]})
            build_ui(roots, cat)
            stats = scan_display(roots, Path(tmp), cat)
            self.assertEqual(stats["shared_tables"], 2)
            self.assertEqual(cat.rules["ui.progress"]["Use a skill-twice"], "使用两次技能")
            self.assertEqual(cat.rules["ui.numeric"], {"Cheered {0} times": ""})
            self.assertEqual(cat.rules["ui.item"], {"純正源石": "至纯源石", "合成玉": "合成玉"})
            self.assertTrue(cat.rules["ui.formats"]["EXCHANGE_DIAMOND_TEXT"].startswith("num,item,num,item\x1f"))

    def test_shop_formats_in_main_and_init_with_item_name_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            roots = [Path(tmp) / loc for loc in ("en", "cn")]
            cat = Catalog()
            for i, root in enumerate(roots):
                (root / "i18n").mkdir(parents=True)
                (root / "i18n/string_map.txt").touch()
                excel = root / "gamedata/excel"
                excel.mkdir(parents=True)
                write_json(excel / "main_text.json", {
                    "SHOP_SKIN_SELECT_PAGE_CHARACTER_NAME_FORMAT": ["Operator {0} Outfit", "干员 {0} 时装"][i],
                    "REWARD": ["Furniture Part", "家具散件"][i]})
                write_json(excel / "init_text.json", {
                    "SHOP_MONTHLY_SUB_START": ["Get {0} x{1}", "获得{0}x{1}"][i]})
                write_json(excel / "item_table.json", {"items": {
                    "id": {"name": ["Furniture Part", "家具零件"][i]}}})
            cat.pair("ui.literal", "Furniture Part", "家具散件")
            build_ui(roots, cat)
            scan_display(roots, Path(tmp), cat)
            self.assertEqual(cat.rules["ui.item"]["Furniture Part"], "家具零件")
            self.assertEqual(cat.rules["ui.literal"]["Furniture Part"], "")
            self.assertEqual(len(cat.rules["ui.formats"]), 2)

    def test_relic_era_joins_shuffled_grades_and_rejects_gaps(self):
        def table(name, era, grades, suffix):
            rows = [{"modeDifficulty": "NORMAL", "grade": n} for n in grades]
            return {"details": {"topic": {
                "gameConst": {"dsBuffActiveTips": "<{0}·{1}>" + suffix},
                "difficulties": [dict(row, name=name) for row in rows]}},
                "customizeData": {"topic": {"difficulties": [
                    dict(row, relicDevLevel=era) for row in reversed(rows)]}}}
        left = table("Guided Tour", "Modern", [0, 1, 2], " in effect")
        key = "Modern: <Guided Tour 0-2> in effect"
        for grades in ([2, 0, 1], [0, 2]):
            cat = Catalog()
            build_relic_grades((left, table("请君入园", "现代的", grades, "生效")), cat)
            self.assertEqual(cat.rules["ui.rogueGrade"].get(key),
                             "现代的：<请君入园·0-2>生效" if len(grades) == 3 else None)

    def test_buff_tokens_and_home_conditions_use_stable_ids(self):
        cat = Catalog()
        def topic(rows):
            return {"customizeData": {"rogue_1": {"developments": {"a": {"buffDisplayInfo": [
                {"displayType": tag, "tokenDesc": text} for tag, text in rows]}}}, "rogue_2": None}}
        build_buff_tokens([topic([("x", "Score–to–Candle"), ("y", "Life")]),
                           topic([("y", "生命"), ("x", "蜡烛")])], cat)
        self.assertEqual(cat.rules["ui.buff#rogue_1"], {"Score-to-Candle": "蜡烛", "Life": "生命"})
        build_home_conditions([{"homeBackgroundData": {"themeList": [{"id": "a", "unlockDesList": [label]}]}}
                               for label in ("Reward", "奖励")],
                              [{"HOME_BACKGROUND_UNLOCK_CONDITION_PRE": s} for s in ("Unlock", "解锁")], cat)
        self.assertEqual(cat.rules["ui.condition#a"]["Unlock - Reward"], "解锁 - 奖励")

    def test_difficulty_is_chosen_from_the_stage_pair(self):
        with tempfile.TemporaryDirectory() as temp:
            roots = tuple(Path(temp) / loc for loc in ("en", "cn"))
            for root in roots:
                excel = root / "gamedata/excel"
                excel.mkdir(parents=True)
                write_json(excel / "stage_table.json", {"stages": {
                    "a": {"code": "9-2", "diffGroup": "NORMAL", "stageType": "MAIN"},
                    "b#s": {"code": "16-8", "diffGroup": "NONE", "stageType": "MAIN", "difficulty": "SIX_STAR"}}})
            from unittest.mock import patch
            labels = ("ZONE_NORMAL_SHORT", "STAGE_SIX_STAR_BASE_DROP_JUMP_NAME", "STAGE_SIX_STAR_ADVANCE_DROP_JUMP_NAME")
            with patch("arklocalizer.ui_context.parse_string_map", side_effect=[
                    dict(zip(labels, ("Standard", "Standard", "Adverse"))),
                    dict(zip(labels, ("标准", "常规", "险地")))]):
                cat = Catalog()
                build_ui(roots, cat)
            self.assertEqual(cat.rules["ui.drop"], {
                "Standard 9-2": "标准 9-2", "Standard 16-8": "常规 16-8", "Adverse 16-8": "险地 16-8"})

    def test_script_deletion_does_not_shift_remaining_speech(self):
        left = parse_script('[name="A"]One\n[Background(image="street")]\n'
                            '[name="A"]Two\n[name="A"]Extra\n[PlaySound(key="door")]\nThree')
        right = parse_script('[name="甲"]一\n[Background(image="street")]\n'
                             '[name="甲"]二\n[PlaySound(key="door")]\n三')
        mode, pairs = align(left, right)
        self.assertEqual(mode, "anchored")
        self.assertEqual([(s.parts[0], t.parts[0]) for s, t in pairs], [("One", "一"), ("Three", "三")])

    def test_menu_with_semicolon_or_missing_option_does_not_drop_spoken_line(self):
        left = parse_script('[name="A"]Hello\n[Decision(options="A;B;C; more",values="1;2;3")]')
        right = parse_script('[name="甲"]你好\n[Decision(options="甲;乙;丙",values="1;2;3")]')
        self.assertEqual(align(left, right)[1][1][0].parts, ("A", "B", "C; more"))
        broken = parse_script('[name="A"]Hello\n[Decision(options="A;B",values="1;2;3")]')
        self.assertEqual([s.kind for s, t in align(broken, right)[1]], ["name"])

    def test_hidden_progress_frames_and_extra_sound_do_not_shift_following_text(self):
        left = parse_script('[PlaySound(key="click")]\n[Sticker(id="st1",text="Progress: ■ ■")]\n'
                            '[PlaySound(key="end")]\n[name="Jane"]Finished.')
        right = parse_script('[Sticker(id="st1",text="预计进度：")]\n[Sticker(id="st2",text="■")]\n'
                             '[Delay(time=0.3)]\n[Sticker(id="st3",text="■")]\n'
                             '[PlaySound(key="end")]\n[name="小珍"]结束了。')
        self.assertEqual([(s.line, t.line) for s, t in align(left, right)[1]], [(2, 1), (4, 6)])

    def test_story_context_keeps_chapter_role_position_and_full_menu(self):
        with tempfile.TemporaryDirectory() as temp:
            roots = tuple(Path(temp) / loc for loc in ("en", "cn"))
            for root, a, b in (
                (roots[0], '[name="Jane"]Wait!\nWait!\n[Decision(options="Go;Wait!")]\nDr. {@Nickname}...',
                 'Wait!\n[Decision(options="Help;Wait!")]\nBack home.'),
                (roots[1], '[name="小珍"]等下！\n请等一下！\n[Decision(options="走;先等等")]\nDr.{@nickname}……',
                 '慢着！\n[Decision(options="帮忙;稍候")]\n回家。')
            ):
                folder = root / "gamedata/story/obt/main"
                folder.mkdir(parents=True)
                for name, script in (("a", a), ("b", b)):
                    (folder / (name + ".txt")).write_text(script, encoding="utf8")
            base = Path(temp) / "text"
            base.mkdir()
            (base / "30_story.txt").write_text("Back home.=回家。\n", encoding="utf8")
            cat = Catalog()
            old = {"avg.line": {"Back home.": "旧译", "Missing": "旧内容"}}
            collect_context(roots, base, cat.rules, old)
            cat.retain(old)
            rules = cat.rules
            self.assertEqual(rules["avg.line"]["Wait!"], "")
            self.assertEqual(rules["avg.line:obt/main/a:at"]["2" + SEP + "Wait!"], "请等一下！")
            self.assertEqual(rules["avg.line:obt/main/b"]["Wait!"], "慢着！")
            self.assertEqual(rules["avg.group"]["Go" + SEP + "Wait!"], "走" + SEP + "先等等")
            self.assertEqual(rules["avg.choice:obt/main/b"]["Wait!"], "稍候")
            self.assertEqual(rules["avg.speaker"]["Jane"], "小珍")
            self.assertEqual(rules["avg.line:obt/main/a"]["Dr. {@nickname}..."], "Dr.{@nickname}……")
            self.assertNotIn("Back home.", rules["avg.line"])
            self.assertEqual(rules["avg.line"]["Missing"], "旧内容")

    def test_composed_page_names_require_matched_ids_and_stage_codes(self):
        with tempfile.TemporaryDirectory() as temp:
            roots = tuple(Path(temp) / loc for loc in ("en", "cn"))
            for root, name, module, other in ((roots[0], "Bearer", "Award", "4-5"),
                                               (roots[1], "执剑者", "奖章", "4-6")):
                (root / "i18n").mkdir(parents=True)
                (root / "i18n/string_map.txt").write_text("", encoding="utf8")
                excel = root / "gamedata/excel"
                excel.mkdir(parents=True)
                write_json(excel / "stage_table.json", {"stages": {
                    "a": {"code": "15-2", "name": name}, "b": {"code": other, "name": name}}})
                write_json(excel / "uniequip_table.json", {"equipDict": {"m": {"uniEquipName": module}}})
            cat = Catalog()
            build_ui(roots, cat)
            self.assertEqual(cat.rules["ui.stage"], {"15-2 Bearer": "15-2 执剑者"})
            self.assertEqual(cat.rules["ui.module"], {"Award": "奖章"})

    def test_ambiguous_source_is_blocked_except_for_known_entity(self):
        cat = Catalog()
        cat.pair("home.tmName", "Siege", "围攻", "theme1")
        cat.pair("home.tmName", "Siege", "另一主题", "theme2")
        cat.pair("operator", "Siege", "推进之王")
        self.assertEqual(cat.rules["home.tmName"]["Siege"], "")
        self.assertEqual(cat.rules["home.tmName#theme1"]["Siege"], "围攻")
        self.assertEqual(cat.rules["operator"]["Siege"], "推进之王")
        cat.retain({"home.tmName": {"Siege": "过期", "Old": "旧内容"}})
        self.assertEqual(cat.rules["home.tmName"], {"Siege": "", "Old": "旧内容"})

    def test_templates_preserve_slots_and_reject_unresolved_markup(self):
        cat = Catalog()
        cat.pair("task", "Deliver Wood (<color=#ffa200>{0}</color>/{1})", "交付木材（{0}/{1}）")
        cat.pair("task", "Deliver {0}", "交付{1}")
        cat.pair("task", "Deliver {0} {0}", "交付{0}")
        cat.pair("task", "Welcome {@nickname}", "欢迎{@nickname}")
        self.assertEqual(cat.rules["task"], {"Deliver Wood ({0}/{1})": "交付木材（{0}/{1}）"})

    def test_supplement_matches_anchors_without_a_version_lock(self):
        primary = {"basicInfo": {"sandbox_2": dict(topicId="sandbox_2", topicName="Topic", priceItemId="p")},
                   "itemData": {f"sandbox_2_{n}": {"itemName": str(n)} for n in range(110)}}
        old = json.loads(json.dumps(primary))
        old["itemData"].pop("sandbox_2_109")
        self.assertTrue(compatible_v3(primary, old))
        old["itemData"]["sandbox_2_0"]["itemName"] = "other"
        self.assertFalse(compatible_v3(primary, old))

    def test_offline_rebuild_does_not_extract_client_words(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            (project / ".conda-env").mkdir()
            (project / ".conda-env/python.exe").touch()
            _, commands = rebuild_commands(project, LauncherConfig(), include_repository_update=True)
            args = [arg for _, command in commands for arg in command]
            self.assertIn("--words-only", args)
            self.assertIn("build-pack", args)
            for key in ("extract-client", "--local-source-root", "--local-story-root"):
                self.assertNotIn(key, args)

    def test_metadata_conversion_is_idempotent_and_rejects_unknown_layouts(self):
        buf = bytearray(320)
        struct.pack_into("<II", buf, 0, 0xFAB11BAF, 29)
        struct.pack_into("<4I", buf, 160, 176, 92, 268, 40)
        struct.pack_into("<I", buf, 176 + 64, 123)
        struct.pack_into("<I", buf, 176 + 88, 0x02000001)
        struct.pack_into("<I", buf, 268 + 12, 1)
        normal = normalize_metadata(bytes(buf))
        self.assertEqual(struct.unpack_from("<I", normal, 164)[0], 88)
        self.assertEqual(normal[268:], buf[268:])
        self.assertEqual(normalize_metadata(normal), normal)
        buf[176 + 68] = 1
        with self.assertRaises(ValueError):
            normalize_metadata(bytes(buf))

    def test_intact_legacy_install_is_not_launchable_or_reinstallable(self):
        from arklocalizer import interop, runtime, scan
        from arklocalizer.launcher_backend import launch_game
        from arklocalizer.util import sha256_file
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            (game / "Arknights.exe").touch()
            (game / "Arknights_Data").mkdir()
            core = game / interop.CORE
            core.parent.mkdir(parents=True)
            core.write_bytes(b"be.697")
            cfg = LauncherConfig(game_executable=str(game / "Arknights.exe"))
            row = dict(path=interop.CORE, sha256=sha256_file(core))
            stage = dict(source_locale="en", files=[row])
            write_json(game / MANIFEST, stage)
            write_json(game / "ArknightsLocalizationToolkit.install.json",
                       dict(staging_manifest=stage, files=[row]))
            with patch.object(interop, "LEGACY_CORE_SHA256", row["sha256"]), patch("subprocess.Popen") as spawn:
                result = scan._installed_runtime(game)
                self.assertEqual((result["verified"], result["modified"]), (1, 0))
                self.assertEqual(result["state"], "needs_repair")
                self.assertIn("be.697", result["startup_issue"])
                with self.assertRaisesRegex(ValueError, "697"):
                    launch_game(cfg)
                with self.assertRaisesRegex(ValueError, "旧版"):
                    runtime.install_runtime(game, game, apply=True)
                spawn.assert_not_called()
                self.assertEqual(sha256_file(core), row["sha256"])

    def test_startup_uses_active_core_config_and_private_input_not_old_log(self):
        from arklocalizer import interop
        from arklocalizer.util import sha256_file
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            core, cfg, meta = (game / rel for rel in (interop.CORE, interop.CONFIG, DEST))
            for path in (core, cfg, meta):
                path.parent.mkdir(parents=True, exist_ok=True)
            core.write_bytes(b"current")
            meta.write_bytes(b"private")
            (game / "BepInEx/LogOutput.log").write_text("BepInEx 6.0.0-be.697")
            stage = dict(interop_profile=PROFILE)
            install = dict(staging_manifest=stage, files=[
                dict(path=interop.CORE, sha256=sha256_file(core)),
                dict(path=DEST, sha256=sha256_file(meta), source_sha256="previous")])
            cfg.write_text("[IL2CPP]\nGlobalMetadataPath = original.dat")
            self.assertTrue(interop.startup_issue(game, install))
            cfg.write_text("[IL2CPP]\nGlobalMetadataPath = " + DEST)
            self.assertFalse(interop.startup_issue(game, install))
            core.write_bytes(b"replaced")
            self.assertTrue(interop.startup_issue(game, install))
            core.write_bytes(b"current")
            meta.write_bytes(b"corrupted")
            self.assertTrue(interop.startup_issue(game, install))
            meta.unlink()
            self.assertTrue(interop.startup_issue(game, install))
            self.assertFalse(interop.startup_issue(game, None))

    def test_unity_libs_are_installed_locally_and_repairs_preserve_warm_cache(self):
        from arklocalizer import interop, runtime
        from arklocalizer.util import sha256_file
        import zipfile

        with tempfile.TemporaryDirectory() as tmp, patch.object(runtime, "_running_game_processes", return_value=[]):
            game, stage = Path(tmp) / "game", Path(tmp) / "stage"
            data = struct.pack("<II", 0xFAB11BAF, 31) + bytes(2048)
            (game / SOURCE).parent.mkdir(parents=True)
            (game / SOURCE).write_bytes(data)
            (game / "Arknights.exe").touch()
            (game / "GameAssembly.dll").touch()
            write_json(stage / MANIFEST, dict(source_locale="en", interop_profile=PROFILE, files=[]))
            runtime.install_runtime(stage, game, apply=True)
            cache = game / interop.UNITY_LIBS
            self.assertEqual(sha256_file(cache), interop.UNITY_SHA256)
            with zipfile.ZipFile(cache) as archive:
                self.assertIn("UnityEngine.CoreModule.dll", archive.namelist())
                self.assertIsNone(archive.testzip())
            marker = game / "BepInEx/interop/assembly-hash.txt"
            marker.parent.mkdir(parents=True)
            marker.write_bytes(b"warm")
            result = runtime.install_runtime(stage, game, apply=True)
            self.assertEqual(result["unchanged"], 2)
            self.assertEqual(marker.read_bytes(), b"warm")
            (game / SOURCE).write_bytes(data + b"new")
            cache.write_bytes(b"interrupted download")
            runtime.install_runtime(stage, game, apply=True)
            self.assertFalse(marker.exists())
            self.assertEqual(sha256_file(cache), interop.UNITY_SHA256)
            self.assertEqual((game / SOURCE).read_bytes(), data + b"new")
            with patch.object(interop, "UNITY_ZIP", game / SOURCE):
                with self.assertRaisesRegex(ValueError, "Unity"):
                    runtime.plan_install(stage, game)
            runtime.uninstall_runtime(game, apply=True)
            self.assertFalse(cache.exists())
            self.assertEqual((game / SOURCE).read_bytes(), data + b"new")

    def test_update_replaces_only_allowed_files_and_rejects_bad_page_layer(self):
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp) / "pack"
            text = "BepInEx/Translation/zh/Text/20_tables.txt"
            plugin = "BepInEx/plugins/direct.dll"
            files = {PAGE_PATH: page_bytes(), text: b"key=old", plugin: b"local"}
            for name, data in files.items():
                path = stage / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            meta = dict(source_locale="en", files=[entry(k, v) for k, v in files.items()])
            write_json(stage / MANIFEST, meta)
            lib = identify(stage)
            self.assertEqual(len(word_entries(meta)), 2)
            self.assertEqual(len(_managed_translation_files(meta)), 2)

            class Client:
                def log(self, msg): pass
                def cancelled(self): return False
                def download(self, url, path, size, digest):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(remote[url.split("/pack/")[1]])

            def update(remote):
                listing = dict(source_locale="en", files=[entry(k, v) for k, v in remote.items()])
                update_library(lib, dict(id=lib.id, locale="en", commit="f" * 40, manifest=listing,
                                          remote_path="pack"), Client())

            for bad in (page_bytes("jp"), page_bytes(schema=2), b"not-gzip"):
                remote = {text: b"key=new", PAGE_PATH: bad}
                with self.assertRaises((ValueError, OSError)):
                    update(remote)
                self.assertEqual((stage / text).read_bytes(), files[text])
                verify(stage)
            remote = {text: b"key=new", plugin: b"remote", PAGE_PATH: page_bytes(target="新内容")}
            update(remote)
            self.assertEqual((stage / plugin).read_bytes(), b"local")
            self.assertEqual((stage / text).read_bytes(), b"key=new")
            remote = {text: b"key=another"}
            update(remote)
            self.assertEqual(validate_catalog(stage / PAGE_PATH, "en")["rules"]["home.tmName"]["Siege"], "新内容")
            verify(stage)

    def test_client_update_only_refreshes_local_input(self):
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp)
            data = struct.pack("<II", 0xFAB11BAF, 31) + bytes(2048)
            for name, content in ((SOURCE, data), (DEST, b"old"), (PAGE_PATH, b"keep"),
                                  ("BepInEx/interop/assembly-hash.txt", b"cached")):
                (game / name).parent.mkdir(parents=True, exist_ok=True)
                (game / name).write_bytes(content)
            row = dict(entry(DEST, b"old"), source_sha256="previous")
            write_json(game / "ArknightsLocalizationToolkit.install.json",
                       dict(staging_manifest=dict(interop_profile=PROFILE), files=[row],
                            managed_roots={"BepInEx": {"existed_before": False}}))
            self.assertTrue(refresh_input(game))
            self.assertFalse(refresh_input(game))
            self.assertEqual((game / SOURCE).read_bytes(), data)
            self.assertEqual((game / DEST).read_bytes(), data)
            self.assertEqual((game / PAGE_PATH).read_bytes(), b"keep")
            self.assertFalse((game / "BepInEx/interop/assembly-hash.txt").exists())
