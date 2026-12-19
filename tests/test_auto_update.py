"""Portable publication-safety tests (stdlib only, including the real builder)."""
from __future__ import annotations

import copy
import gzip
import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from arklocalizer import auto_update as updater
from arklocalizer import updates
from arklocalizer.interop import PROFILE
from arklocalizer.launcher_backend import LauncherConfig
from arklocalizer.libraries import (MANIFEST, METADATA, REPOSITORY, identify, official_id, official_relative,
                                    v3_relative, validate_feed, verify)
from arklocalizer.library_migration import PAGE_PREVIEW_IDS
from arklocalizer.util import read_json, sha256_file, write_json
from arklocalizer.xunity import validate_translation_pack, write_translation_file


def file_hashes(root: Path) -> dict:
    return {path.relative_to(root).as_posix(): sha256_file(path)
            for path in root.rglob("*") if path.is_file()}


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.page_stats = dict(events={"stage_paired": 2}, gameplay={"sandbox": 2}, id_scopes=1)
        def build_pages(data, locale, destination, **kwargs):
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(gzip.compress(json.dumps(dict(
                schema=1, locale=locale, rules={"id:1": {"old": "中文"}}, **self.page_stats
            )).encode(), mtime=0))
            return self.page_stats
        builder = patch.object(updater, "build_catalog", side_effect=build_pages)
        builder.start()
        self.addCleanup(builder.stop)
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.project = Path(self.temporary.name)
        self.data = self.project / "data"
        self.work = self.project / "work"
        self.work.mkdir()
        package = self.project / "arklocalizer"
        package.mkdir()
        (package / "mapping.py").write_text("# fixture builder\n", encoding="utf-8")
        workflow = self.project / ".github/workflows/update-wordlibraries.yml"
        workflow.parent.mkdir(parents=True)
        workflow.write_text("# fixture workflow\n", encoding="utf-8")
        self.data.mkdir()
        strings = {
            "en": ("Start Game", "Sample Material", "Welcome back, Doctor."),
            "jp": ("ゲームスタート", "テスト素材", "お帰りなさい、ドクター。"),
            "cn": ("开始游戏", "测试材料", "欢迎回来，博士。"),
        }
        for locale, (ui, item, story) in strings.items():
            root = self.data / locale
            write_json(root / "hot_update_list.json", {"versionId": f"26-11-03-{locale}"})
            (root / "i18n").mkdir(parents=True)
            (root / "i18n/string_map.txt").write_text(f"[start]{ui}\n", encoding="utf-8")
            write_json(root / "gamedata/excel/item_table.json", {"items": {"item_1": {"name": item}}})
            write_json(root / "gamedata/excel/main_text.json", {})
            (root / "gamedata/story").mkdir(parents=True)
            (root / "gamedata/story/start.txt").write_text(story + "\n", encoding="utf-8")
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "core.autocrlf", "false")
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")
        self.snapshot = {"repository": updater.UPSTREAM, "ref": updater.UPSTREAM_REF,
                         "commit": self.git("rev-parse", "HEAD"),
                         "trees": {locale: self.git("rev-parse", f"HEAD:{locale}")
                                   for locale in ("en", "cn")}}
        for locale in updater.LOCALES:
            runtime = self.project / v3_relative(locale)
            text = runtime / "BepInEx" / updater.TEXT
            for index, name in enumerate(updater.PACK_FILES):
                pairs = [] if name == "15_format_regex.txt" else [(f"old {locale} {index}", "旧译文")]
                write_translation_file(text / name, pairs, "Baseline")
            (runtime / "WORDLIBRARY.json").write_text('{"id":"keep-me"}', encoding="utf-8")
            (runtime / "plugin.dll").write_bytes(b"unchanged plugin")
            entries = [{"path": path.relative_to(runtime).as_posix(), "bytes": path.stat().st_size,
                        "sha256": sha256_file(path)} for path in sorted(text.glob("*.txt"))]
            pages = runtime / updater.PAGE_PATH
            build_pages(self.data, locale, pages)
            entries.append({"path": updater.PAGE_PATH, "bytes": pages.stat().st_size, "sha256": sha256_file(pages)})
            write_json(runtime / updater.MANIFEST,
                       {"source_locale": locale, "interop_profile": PROFILE,
                        "wordlibrary": updater.v3_marker(), "page_catalog": self.page_stats,
                        "offline_only": True, "font": "keep-font", "files": entries})
        self.plan = {"schema": 3, "locale": "en", "upstream": self.snapshot, "builder_sha256": updater.builder_digest(self.project)}
        write_json(self.work / "build-plan.json", self.plan)

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.data), *args], text=True).strip()

    def test_real_build_preserves_runtime_and_is_repeatable(self):
        before = {locale: read_json(self.project / v3_relative(locale) / updater.MANIFEST)
                  for locale in updater.LOCALES}
        updater.build(self.project, self.data, self.work, "en")
        self.assertEqual(read_json(self.project / updater.STATE / "v3" / "en.json")["upstream"], self.plan["upstream"])
        for locale in updater.LOCALES:
            runtime = self.project / v3_relative(locale)
            manifest = read_json(runtime / updater.MANIFEST)
            self.assertEqual(manifest["font"], "keep-font")
            self.assertEqual(manifest["files"][-1], before[locale]["files"][-1])
            self.assertEqual((runtime / "plugin.dll").read_bytes(), b"unchanged plugin")
            self.assertEqual((runtime / "WORDLIBRARY.json").read_text(), '{"id":"keep-me"}')
            for entry in manifest["files"]:
                self.assertEqual(entry["sha256"], sha256_file(runtime / entry["path"]))
                self.assertEqual(entry["bytes"], (runtime / entry["path"]).stat().st_size)
            validation = validate_translation_pack(runtime / "BepInEx")
            self.assertTrue(validation["ok"])
            self.assertGreaterEqual(validation["mappings"], 3)
            if locale == "en":
                self.assertEqual(manifest["wordlibrary_build"]["resource_versions"]["en"], "26-11-03-en")
        hashes = file_hashes(self.project / "wordlibraries")
        updater.build(self.project, self.data, self.work, "en")
        self.assertEqual(hashes, file_hashes(self.project / "wordlibraries"))

    def test_en_can_publish_when_jp_data_is_broken(self):
        jp = self.project / v3_relative("jp")
        hashes = file_hashes(jp)
        shutil.rmtree(self.data / "jp")
        self.git("add", "-A")
        self.git("commit", "-qm", "JP unavailable")
        self.plan["upstream"]["commit"] = self.git("rev-parse", "HEAD")
        write_json(self.work / "build-plan.json", self.plan)
        updater.build(self.project, self.data, self.work, "en")
        self.assertEqual(hashes, file_hashes(jp))
        self.assertTrue((self.project / updater.STATE / "v3" / "en.json").exists())
        self.assertFalse((self.project / updater.STATE / "v3" / "jp.json").exists())

    def test_check_skips_unrelated_commit_but_rebuilds_cn_and_code_changes(self):
        write_json(self.project / updater.STATE / "v3" / "en.json", self.plan)
        with patch.object(updater, "upstream_snapshot", return_value=self.snapshot):
            self.assertFalse(updater.needs_build(self.plan, updater.check(self.project, self.work, "en")))
        unrelated = copy.deepcopy(self.plan)
        unrelated["upstream"]["commit"] = "a" * 40
        self.assertFalse(updater.needs_build(self.plan, unrelated))
        for locale in ("en", "cn"):
            changed = copy.deepcopy(self.plan)
            changed["upstream"]["trees"][locale] = "b" * 40
            self.assertTrue(updater.needs_build(self.plan, changed))
        changed = dict(self.plan, builder_sha256="changed")
        self.assertTrue(updater.needs_build(self.plan, changed))
        self.assertTrue(updater.needs_build({}, self.plan))

    def test_jp_build_has_its_own_state_and_version(self):
        en = self.project / v3_relative("en")
        hashes = file_hashes(en)
        plan = copy.deepcopy(self.plan)
        plan["locale"] = "jp"
        plan["upstream"]["trees"] = {region: self.git("rev-parse", f"HEAD:{region}")
                                       for region in ("jp", "cn")}
        write_json(self.work / "build-plan.json", plan)
        updater.build(self.project, self.data, self.work, "jp")
        self.assertEqual(hashes, file_hashes(en))
        self.assertFalse((self.project / updater.STATE / "v3" / "en.json").exists())
        self.assertEqual(read_json(self.project / updater.STATE / "v3" / "jp.json")["resource_versions"],
                         {"jp": "26-11-03-jp", "cn": "26-11-03-cn"})

    def test_snapshot_ignores_other_server(self):
        tree = {"tree": [{"type": "tree", "path": region, "sha": region * 20}
                         for region in ("en", "jp", "cn", "tw")]}
        with patch.object(updater, "github_json", side_effect=[{"object": {"sha": "a" * 40}}, tree]):
            self.assertEqual(set(updater.upstream_snapshot("en")["trees"]), {"en", "cn"})

    def test_client_regex_survives_and_new_rule_takes_precedence(self):
        pack = self.work / "pack"
        runtime = self.project / v3_relative("en")
        old_only = (r'r:"\Aold (?<p0>.*?)\z"', '"旧${p0}"')
        old_shared = (r'r:"\Ashared (?<p0>.*?)\z"', '"原${p0}"')
        new_shared = (old_shared[0], '"新${p0}"')
        write_translation_file(runtime / "BepInEx" / updater.TEXT / "15_format_regex.txt",
                               [old_only, old_shared], "old")
        write_translation_file(pack / updater.TEXT / "15_format_regex.txt", [new_shared], "new")
        self.assertEqual(updater.retain_runtime_formats(pack, runtime, "en"), 1)
        validation = validate_translation_pack(pack)
        self.assertTrue(validation["ok"])
        self.assertEqual(validation["mappings"], 2)
        from arklocalizer.xunity import decode_translation_line
        lines = (pack / updater.TEXT / "15_format_regex.txt").read_text(encoding="utf-8").splitlines()[2:]
        self.assertEqual([decode_translation_line(line) for line in lines], [old_only, new_shared])

    def test_hash_mismatch_aborts(self):
        path = self.project / v3_relative("en") / "BepInEx" / updater.TEXT / "10_i18n.txt"
        path.write_text("tampered=value\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Baseline manifest hash mismatch"):
            updater.build(self.project, self.data, self.work, "en")
        self.assertFalse((self.project / updater.STATE / "v3" / "en.json").exists())

    def test_wrong_commit_or_dirty_upstream_aborts(self):
        wrong = copy.deepcopy(self.plan)
        wrong["upstream"]["commit"] = "a" * 40
        with self.assertRaisesRegex(ValueError, "pinned build plan"):
            updater.validate_inputs(self.data, wrong)
        (self.data / "cn/i18n/string_map.txt").write_text("changed", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "local changes"):
            updater.validate_inputs(self.data, self.plan)

    def test_missing_story_aborts_even_with_updated_plan(self):
        shutil.rmtree(self.data / "cn/gamedata/story")
        self.git("add", "-A")
        self.git("commit", "-qm", "incomplete upstream")
        plan = copy.deepcopy(self.plan)
        plan["upstream"]["commit"] = self.git("rev-parse", "HEAD")
        plan["upstream"]["trees"]["cn"] = self.git("rev-parse", "HEAD:cn")
        with self.assertRaisesRegex(ValueError, "Missing gamedata/story: cn"):
            updater.validate_inputs(self.data, plan)

    def test_category_drop_cannot_hide_behind_total_growth(self):
        baseline = {"ok": True, "files": [{"name": name, "mappings": 100} for name in updater.PACK_FILES]}
        current = copy.deepcopy(baseline)
        current["files"][0]["mappings"] = 10000
        current["files"][-1]["mappings"] = 89
        with self.assertRaisesRegex(ValueError, "mappings dropped"):
            updater.validate_counts(current, baseline, "en")
        current["files"][-1]["mappings"] = 90
        updater.validate_counts(current, baseline, "en")

    def test_empty_pack_conflicts_and_unexpected_files_fail(self):
        baseline = {"ok": True, "files": [{"name": name, "mappings": 0} for name in updater.PACK_FILES]}
        with self.assertRaisesRegex(ValueError, "mappings dropped"):
            updater.validate_counts(baseline, baseline, "en")
        with self.assertRaisesRegex(ValueError, "invalid translation"):
            updater.validate_counts(dict(baseline, ok=False), baseline, "en")
        with self.assertRaisesRegex(ValueError, "file set"):
            updater.validate_counts(dict(baseline, files=[]), baseline, "en")


class PageFeedTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name)
        self.root = self.project / official_relative("en")
        self.commit = "c" * 40
        self.calls = []
        self.downloads = []
        self.config = LauncherConfig(check_software_updates=False, selected_libraries={"en": PAGE_PREVIEW_IDS["en"]})
        self.payload = {f"BepInEx/{updater.TEXT.as_posix()}/{name}": name.encode() for name in updater.PACK_FILES}
        stats = dict(events={"stage_paired": 2}, gameplay={"sandbox": 2}, id_scopes=1)
        self.payload[updater.PAGE_PATH] = gzip.compress(json.dumps(dict(
            schema=1, locale="en", rules={"id:1": {"old": "中文"}}, **stats)).encode())
        files = []
        for key, data in self.payload.items():
            file = self.root / key
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
            files.append(dict(path=key, bytes=len(data), sha256=sha256_file(file)))
        self.feed = dict(source_locale="en", interop_profile=PROFILE, files=files, page_catalog=stats,
                         wordlibrary={"schema": 3, "version": "preview"})
        write_json(self.root / MANIFEST, self.feed)
        # v2 software updaters used the conventional runtime path even for incoming v3 packages.
        write_json(self.root / METADATA, dict(id=official_id("en"), name="test", locale="en",
                   repository=REPOSITORY, remote_path=official_relative("en")))

    def json(self, url, **kwargs):
        if url.endswith("/commits/main"):
            return {"sha": self.commit}
        if url.endswith(MANIFEST):
            self.calls.append(url)
            self.assertIn(f"/{self.commit}/wordlibraries/v3/en/", url)
            return self.feed
        return {"default_branch": "main"}

    def download(self, url, path, size, sha):
        key = url.split("/wordlibraries/v3/en/")[1]
        self.downloads.append(key)
        path.write_bytes(self.payload[key])

    def log(self, text):
        pass

    def cancelled(self):
        return False

    def test_incremental_update_preserves_selection_and_verifies_all_data(self):
        before = updates.check_updates(self.project, self.config, client=self)
        self.assertEqual(self.config.selected_libraries["en"], official_id("en"))
        self.assertFalse(before["libraries"][0]["available"])
        entry = self.feed["files"][0]
        data = self.payload[entry["path"]] = b"translated"
        entry.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        item, = updates.check_updates(self.project, self.config, client=self)["libraries"]
        self.assertTrue(item["available"])
        lib = updates.update_library(identify(self.root), item, self)
        self.assertEqual(lib.remote_path, v3_relative("en"))
        self.assertEqual(self.downloads, [entry["path"]])
        self.assertEqual(verify(self.root)["files"], self.feed["files"])
        self.assertFalse(updates.check_updates(self.project, self.config, client=self)["libraries"][0]["available"])

    def test_no_fallback_or_silent_channel_switch(self):
        original = self.feed
        for self.feed in (None, dict(original, files=original["files"][:-1]),
                          dict(original, wordlibrary={"schema": 3, "version": "3.0.0"}),
                          dict(original, page_catalog={}), dict(original, interop_profile="other")):
            result = updates.check_updates(self.project, self.config, client=self)
            self.assertFalse(result["libraries"])
            self.assertIn(official_id("en"), result["skipped"])
        self.assertEqual(len(self.calls), 5)
        self.assertEqual(verify(self.root), original)
        with self.assertRaises(ValueError):
            updates.update_library(identify(self.root), dict(id=official_id("en"), locale="en",
                remote_path=v3_relative("en"), manifest=self.feed), self)
        self.assertFalse(self.downloads)

    def test_no_plugin_or_wrong_region_in_feed(self):
        validate_feed(self.feed, "en")
        with self.assertRaises(ValueError):
            validate_feed(self.feed, "jp")
        self.feed["files"].append(dict(path="plugin.dll"))
        with self.assertRaises(ValueError):
            validate_feed(self.feed, "en")

    def test_promotion_and_retirement(self):
        with patch.object(updates, "WORDLIBRARY_VERSION", "preview"):
            self.assertTrue(updates.software_available(dict(tag_name=updates.__version__)))
            self.assertFalse(updates.software_available(dict(tag_name="v99.0", prerelease=True)))
        with patch.object(updates, "WORDLIBRARY_VERSION", updates.__version__):
            self.assertFalse(updates.software_available(dict(tag_name=updates.__version__)))
        self.assertEqual(updates.version_key("v3.0"), (3, 0, 0))
        with patch.object(updater, "upstream_snapshot") as read:
            self.assertEqual(updater.check(self.project, self.project, "en", generation="v2", force=True), {})
            read.assert_not_called()
        with self.assertRaises(ValueError):
            updater.state_path(self.project, "en", "v2")


if __name__ == "__main__":
    unittest.main()
