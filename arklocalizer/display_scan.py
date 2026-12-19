"""Audit paired UI resources and index complete, safe display variants."""
from __future__ import annotations

import re
from collections import Counter

from .mapping import parse_string_map, strip_display_markup
from .util import contains_han, read_json, walk_paired
from .xunity import decode_translation_line

# Unity substitutes alternative dashes in several fonts. Only fold them in
# complete UI candidates, keeping the original values for rendering.
DASHES = str.maketrans("‐‑‒–—−－", "-------")
SLOT = re.compile(r"\{\d\}")
TASK = re.compile(r"(?:mission|task|quest|achievement|challenge|unlock|objective|condition|milestone)", re.I)


def display_escapes(text):
    # A second layer of escaping survives JSON parsing in game string tables.
    # Only interpret the controls used by the UI, never arbitrary Unicode escapes.
    return (text.replace(r"\r\n", "\n").replace(r"\n", "\n").replace("\r\n", "\n")
            .replace(r'\"', '"').replace(r"\'", "'"))


def canonical(text):
    return " ".join(strip_display_markup(display_escapes(text)).translate(DASHES).split())


def build_home_conditions(tables, strings, catalog):
    prefix = "HOME_BACKGROUND_UNLOCK_CONDITION_PRE"
    for section, field in (("themeList", "id"), ("homeBgDataList", "bgId")):
        a, b = ({r[field]: r for r in table["homeBackgroundData"].get(section, [])} for table in tables)
        for key in a.keys() & b.keys():
            left, right = (row.get("unlockDesList") or [] for row in (a[key], b[key]))
            if len(left) != len(right):
                continue
            for src, dst in zip(left, right):
                if not src or not dst:
                    continue
                catalog.pair("ui.condition", canonical(src), dst, key)
                if all(lang.get(prefix) for lang in strings):
                    text = canonical(strings[0][prefix] + " - " + src)
                    catalog.pair("ui.condition", text, strings[1][prefix] + " - " + dst, key)


def build_buff_tokens(tables, catalog):
    a, b = (table.get("customizeData", {}) for table in tables)
    for topic in a.keys() & b.keys():
        left, right = ((t[topic] or {}).get("developments") or {} for t in (a, b))
        for key in left.keys() & right.keys():
            # List order differs between servers. Never pair tokens by position.
            def index(row):
                entries = row.get("buffDisplayInfo") or []
                result = {(v.get("displayType"), v.get("displayForm")): v for v in entries}
                return result if len(result) == len(entries) else {}
            x, y = index(left[key]), index(right[key])
            for ident in x.keys() & y.keys():
                if ident[0] and x[ident].get("tokenDesc"):
                    catalog.pair("ui.buff", canonical(x[ident]["tokenDesc"]), y[ident].get("tokenDesc"), topic)


def build_relic_grades(tables, catalog):
    """Pair the difficulty, era and grade by ID before composing the label."""
    def index(rows):
        return {(v.get("modeDifficulty"), v["grade"]): v for v in rows or []
                if isinstance(v.get("grade"), int)}

    a, b = (t.get("details", {}) for t in tables)
    for topic in a.keys() & b.keys():
        tips = [(t[topic].get("gameConst") or {}).get("dsBuffActiveTips") for t in (a, b)]
        if not all(fmt and "{0}" in fmt and "{1}" in fmt for fmt in tips):
            continue
        names = [index(t[topic].get("difficulties")) for t in (a, b)]
        eras = [index((t.get("customizeData", {}).get(topic) or {}).get("difficulties")) for t in tables]
        ranges = {}
        for key in names[0].keys() & names[1].keys():
            labels = tuple(v[key].get("name") for v in names)
            if not all(labels):
                continue
            era = tuple(v.get(key, {}).get("relicDevLevel") for v in eras)
            ranges.setdefault((key[0], labels, era), []).append(key[1])
        for (_, labels, era), grades in ranges.items():
            spans = [str(n) for n in grades]
            if len(grades) > 1 and max(grades) - min(grades) + 1 == len(grades):
                spans.append(f"{min(grades)}-{max(grades)}")
            for span in spans:
                dst = tips[1].replace("{0}", labels[1]).replace("{1}", span)
                for sep in ("·", "・", " ", ""):
                    src = tips[0].replace("{0}·{1}", "{0}" + sep + "{1}")
                    src = canonical(src.replace("{0}", labels[0]).replace("{1}", span))
                    catalog.pair("ui.rogueGrade", src, dst)
                    if all(era):
                        for colon in (": ", "：", ":"):
                            catalog.pair("ui.rogueGrade", canonical(era[0] + colon + src), era[1] + "：" + dst)


def build_profiles(tables, catalog):
    # A profile's arrays have no global record ID. Require the same operator,
    # section layout and unlock gates before accepting its long text.
    left, right = (t.get("handbookDict", {}) for t in tables)
    fields = ("unLockType", "unLockParam", "showType", "showParam", "patchIdList")
    for char in left.keys() & right.keys():
        a, b = (table[char].get("storyTextAudio") or [] for table in (left, right))
        if len(a) != len(b):
            continue
        for x, y in zip(a, b):
            src, dst = (v.get("stories") or [] for v in (x, y))
            if len(src) != len(dst) or any(p.get(k) != q.get(k) for p, q in zip(src, dst) for k in fields):
                continue
            catalog.pair("ui.profileTitle", x.get("storyTitle"), y.get("storyTitle"))
            for p, q in zip(src, dst):
                if p.get("storyText"):
                    catalog.pair("ui.profile", canonical(p["storyText"]), q.get("storyText"))


def scan_display(roots, text_root, catalog):
    """Scan all shared tables, including fields without explicit component roles.

    Reuse base translations when progress is appended. Only add missing
    progress bodies under task-specific paths. Numeric templates must have
    matching slots and enough literal text for an anchored runtime match.
    """
    base = {}
    for path in sorted(text_root.glob("*.txt")):
        if path.name not in {"10_i18n.txt", "20_tables.txt"}:
            continue
        with path.open(encoding="utf-8-sig") as stream:
            for line in stream:
                if not line.startswith("//"):
                    pair = decode_translation_line(line.rstrip("\r\n"))
                    if pair:
                        base.setdefault(*pair)
    stats, by_table = Counter(), {}
    fallback = catalog.rules.get("ui.literal", {})
    files = [{p.name.lower(): p for p in (root / "gamedata/excel").glob("*.json")} for root in roots]
    shared = files[0].keys() & files[1].keys()
    for name in ["string_map", *sorted(shared)]:
        if name == "string_map":
            data = [parse_string_map(root / "i18n/string_map.txt") for root in roots]
        else:
            data = [read_json(paths[name]) for paths in files]
        if name == "handbook_info_table.json":
            build_profiles(data, catalog)
        counts = Counter()
        for src, dst, path in walk_paired(*data):
            # Never promote a conflicting reward/category caption over a
            # proper item name or a different translation in another table.
            if src in fallback and fallback[src] and fallback[src] != dst.strip():
                fallback[src] = ""
            if not src or src == dst or not contains_han(dst):
                continue
            counts["paired"] += 1
            if src not in base and strip_display_markup(src) not in base:
                counts["outside_flat"] += 1
            if name == "charword_table.json" and path[-1:] == ("voiceText",):
                catalog.pair("ui.voiceLine", canonical(src), dst)
            if name == "uniequip_table.json" and path[-1:] == ("uniEquipDesc",):
                catalog.pair("ui.moduleText", canonical(src), dst)
            if "{" in src:
                counts["templates"] += 1
                x = canonical(src)
                literal = SLOT.sub(" ", x)
                if (len(x) <= 512 and SLOT.search(x) and len(re.findall(r"[^\W\d_]", literal)) >= 5
                        and not re.search(r"\}\s*\{", x) and re.search(r"[^\W\d_]{2}", literal)):
                    catalog.pair("ui.numeric", x, dst)
                continue
            if not 4 <= len(src) <= 1024 or "{" in dst:
                continue
            if TASK.search(name) or any(TASK.search(field) for field in path):
                x = canonical(src)
                if len(x) >= 4 and not re.fullmatch(r"[A-Z0-9_. -]{1,16}", x):
                    catalog.pair("ui.progress", x, dst)
                    counts["progress_candidates"] += 1
        stats.update(counts)
        by_table[name] = dict(counts)
    stats["shared_tables"] = len(shared)
    stats["source_only_tables"] = len(files[0].keys() - shared)
    return dict(stats, tables=by_table)
