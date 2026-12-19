"""Replay aligned online main-story lines through the compiled C# lookup."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from arklocalizer.story_context import NICK, accept, align, key, parse_script
from arklocalizer.display_scan import display_escapes
from arklocalizer.page_catalog import plain, supplement
from arklocalizer.mode_tips import MODE_TIPS
from arklocalizer.util import relative_files


def cases(data, locale, stream):
    files = [relative_files(data / region / "gamedata/story", "*.txt") for region in (locale, "cn")]
    common = sorted(k for k in files[0].keys() & files[1].keys() if k.startswith("obt/main/"))
    if not common:
        raise ValueError("未找到两服共有的主线脚本")
    skipped = unpaired = 0
    for path in common:
        left, right = (parse_script(index[path].read_text(encoding="utf-8-sig")) for index in files)
        _, pairs = align(left, right)
        unpaired += len(left[0]) - len(pairs)
        for s, t in pairs:
            if s.kind == "decision":
                continue
            src, dst = s.parts[0], t.parts[0]
            if s.kind == "sticker" and (bar := re.search(r"(\s*■(?:\s*■)*)$", src)) and "■" not in dst:
                dst += bar[1]
            if not accept(key(src), dst):
                skipped += 1
                continue
            row = [path[:-4], s.line, src.replace(NICK, "TestPlayer"), dst.replace(NICK, "TestPlayer")]
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"scripts={len(common)} unpaired_beats={unpaired} excluded_lines={skipped}", flush=True)


def ui_cases(data, locale, stream):
    """Derive expectations from paired table records, independently of the page catalog."""
    def load(name):
        return [json.loads((data / region / "gamedata/excel" / f"{name}.json").read_text(encoding="utf-8-sig"))
                for region in (locale, "cn")]

    def compare(a, b, fields):
        ignored = 0
        for ident in sorted(a.keys() & b.keys()):
            for field, role in fields.items():
                source, target = a[ident].get(field), b[ident].get(field)
                if not source or not target or plain(source) == plain(target):
                    continue
                if re.fullmatch(r"(?:UNUSED|dummy text)(?:[ _-]*\d+)?", source.strip(), re.I):
                    ignored += 1
                    continue
                stream.write(json.dumps([role, ident, source, display_escapes(target).strip()],
                                        ensure_ascii=False) + "\n")
        return ignored

    left, right = load("building_data")
    skipped = compare(left["buffs"], right["buffs"], {"buffName": "building-skill",
                                                      "description": "building-description"})
    left, right = load("stage_table")
    skipped += compare(left["stages"], right["stages"], {"name": "stage-name",
                                                         "description": "stage-description"})
    folders = [data / region / "gamedata/story/[uc]info" for region in (locale, "cn")]
    summaries = [{p.relative_to(root).as_posix().casefold(): p for p in root.rglob("*.txt")} for root in folders]
    for path in sorted(summaries[0].keys() & summaries[1].keys()):
        x, y = (rows[path].read_text(encoding="utf-8-sig").strip() for rows in summaries)
        if x and y and x != y:
            stream.write(json.dumps(["brief-body", path[:-4], x.replace("{@nbs}", " "),
                                     display_escapes(y).replace("{@nbs}", "\u00a0")], ensure_ascii=False) + "\n")
    def mode_hints(topic, a, b):
        def matches(row, prefix):
            return [r["tip"] for r in row.get("battleLoadingTips") or row.get("buildTipData") or []
                    if r["tip"].startswith(prefix)]
        for en, jp, cn in MODE_TIPS.get(topic, ()):
            x, y = matches(a, jp if locale == "jp" else en), matches(b, cn)
            if len(x) == len(y) == 1:
                stream.write(json.dumps(["loading-tip", topic, x[0], display_escapes(y[0]).strip()],
                                        ensure_ascii=False) + "\n")

    left, right = [table["details"] for table in load("roguelike_topic_table")]
    for topic in sorted(left.keys() & right.keys()):
        mode_hints(topic, left[topic], right[topic])
        skipped += compare(left[topic].get("items", {}), right[topic].get("items", {}),
                           {field: "rogue.items." + field for field in
                            ("name", "description", "usage", "shortUsage", "unlockCondDesc")})
        for stage in ("luckyLevels", "copperTypes"):
            a, b = (((r[topic].get("archiveComp") or {}).get("copper") or {}).get(stage, {}) for r in (left, right))
            skipped += compare(a, b, {field: "play.rogue" for field in
                                       ("luckyName", "luckyUsage", "luckyDesc", "typeName")})
    source, target = load("sandbox_perm_table")
    if not source["detail"].get("SANDBOX_V3", {}).get("sandbox_2"):
        source = supplement(locale, data)
    a, b = (r["detail"]["SANDBOX_V3"]["sandbox_2"] for r in (source, target))
    for name, topic in (("SANDBOX_V2", "sandbox_1"), ("SANDBOX_V3", "sandbox_2")):
        mode_hints(topic, source["detail"][name][topic], target["detail"][name][topic])
    skipped += compare(a["stageData"], b["stageData"], {"name": "sb2.stageData.name",
                                                       "description": "sb2.stageData.description"})
    skipped += compare(a["bandDataMap"], b["bandDataMap"], {"name": "play.sandbox"})
    for ident in a["bandDataMap"].keys() & b["bandDataMap"].keys():
        x, y = ({str(t["level"]): t for t in r["bandDataMap"][ident]["levelList"]} for r in (a, b))
        skipped += compare(x, y, {"effectDesc": "play.sandbox", "unlockCondDesc": "play.sandbox"})
    print(f"ui_placeholder_rows_excluded={skipped}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="Online data root containing en, jp and cn")
    parser.add_argument("runtime", type=Path, help="Directory containing BepInEx or its Translation and ArkLocalizer subtrees")
    parser.add_argument("--locale", choices=("en", "jp"), default="en")
    parser.add_argument("--ui", action="store_true", help="Also check permanent UI display cases")
    args = parser.parse_args()
    root = args.runtime.resolve()
    if (root / "BepInEx").is_dir():
        root /= "BepInEx"
    with tempfile.TemporaryDirectory() as tmp:
        fixture = Path(tmp) / "lines.jsonl"
        with fixture.open("w", encoding="utf8") as stream:
            cases(args.data, args.locale, stream)
        if args.ui:
            with fixture.with_name("ui.jsonl").open("w", encoding="utf8") as stream:
                ui_cases(args.data, args.locale, stream)
        return subprocess.run([
            "dotnet", "run", "--project", str(PROJECT / "tools/StoryReplay"), "-c", "Release", "--",
            str(PROJECT / "tools/runtime/direct/ArknightsLocalization.RichTextFix.dll"),
            str(root), args.locale, str(fixture), *(["--ui"] if args.ui else [])
        ], cwd=PROJECT).returncode


if __name__ == "__main__":
    raise SystemExit(main())
