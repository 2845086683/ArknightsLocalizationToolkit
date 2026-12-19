"""Build the optional, region-specific UI layer from two online data trees."""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import urllib.request
from collections import Counter
from pathlib import Path

from .mapping import parse_string_map, strip_display_markup
from .home_art import build_art
from .event_text import build_events
from .mode_text import build_modes, check_modes
from .rogue_atlas import add_event_art, add_rogue_art
from .display_scan import display_escapes
from .display_scan import build_buff_tokens, build_home_conditions, build_relic_grades, canonical, scan_display
from .story_context import collect_context
from .ui_context import build_ui
from .util import contains_han, read_json

PAGE_PATH = "BepInEx/ArkLocalizer/pages.json.gz"
MAX_BYTES = 96 * 1024 * 1024
SLOT = re.compile(r"\{[0-9]\}")
SUPPLEMENT = "07413b2e7d3aced2f6077170601948121668854e"
SUPPLEMENT_HASH = {
    "en": "c103028b3673c7c5640aaf77222738f6b068b0e9efd2dc84a911ee38a5cccad5",
    "jp": "a9b5df14cc785c44d3058d51c47dc4f084099d25ec28161fac4ed340c8a3f9ff",
}


def supplement(locale: str, cache: Path) -> dict:
    code = {"en": "en_US", "jp": "ja_JP"}[locale]
    path = cache / f"{code}-sandbox_perm_table.json"
    if path.exists():
        data = path.read_bytes()
    else:
        url = ("https://raw.githubusercontent.com/PuppiizSunniiz/ArknightsGameData_YoStar/"
               f"{SUPPLEMENT}/{code}/gamedata/excel/sandbox_perm_table.json")
        with urllib.request.urlopen(url, timeout=45) as response:
            data = response.read(MAX_BYTES + 1)
    if hashlib.sha256(data).hexdigest() != SUPPLEMENT_HASH[locale]:
        raise ValueError("生息演算补充数据校验失败")
    if not path.exists():
        cache.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return json.loads(data)


def compatible_v3(primary: dict, extra: dict) -> bool:
    # A later client may have added items. Require agreement on the shared
    # anchors and only use the supplement for the missing detail branch.
    a, b = (x.get("basicInfo", {}).get("sandbox_2", {}) for x in (primary, extra))
    if not all(a.get(k) and a[k] == b.get(k) for k in ("topicId", "topicName", "priceItemId")):
        return False
    left, right = primary["itemData"], extra["itemData"]
    common = {key for key in left.keys() & right.keys() if key.startswith("sandbox_2_")}
    fields = ("itemName", "itemUsage", "itemDesc", "obtainApproach")
    return len(common) >= 100 and all(left[k].get(f) == right[k].get(f) for k in common for f in fields)


def plain(text: str) -> str:
    return strip_display_markup(display_escapes(text)).strip()


class Catalog:
    def __init__(self):
        self.rules: dict[str, dict[str, str]] = {}

    def pair(self, scope: str, source: str, target: str, entity: str = "") -> None:
        if not isinstance(source, str) or not isinstance(target, str):
            return
        src = plain(source)
        dst = display_escapes(target).strip()
        if (not src or not contains_han(dst) or src == plain(dst) or len(src) > 8192
                or len(dst) > 16384 or re.fullmatch(r"(?:UNUSED|dummy text)(?:[ _-]*\d+)?", src, re.I)):
            return
        if "{" in src + dst or "}" in src + dst:
            # Numeric values are the only substitutions allowed in this layer.
            slots = SLOT.findall(src)
            if (not slots or len(slots) > 6 or Counter(slots) != Counter(SLOT.findall(dst))
                    or re.search(r"[{}]", SLOT.sub("", src + dst)) or not SLOT.sub("", src).strip()):
                return
        # Game macros are resolved by the display plugin. Reject unpaired
        # positional parameters rather than shipping literal template tokens.
        for key in ([scope, scope + "#" + entity] if entity else [scope]):
            group = self.rules.setdefault(key, {})
            if group.setdefault(src, dst) != dst:
                group[src] = ""  # permanent ambiguity within this scope

    def records(self, prefix: str, left, right, fields: str, *, keyed: bool = False) -> None:
        def by_id(rows):
            return {row["id"]: row for row in rows} if isinstance(rows, list) else rows
        a, b = by_id(left), by_id(right)
        for key in a.keys() & b.keys():
            for field in fields.split():
                self.pair(prefix + "." + field, a[key].get(field), b[key].get(field), key if keyed else "")

    def retain(self, previous: dict) -> int:
        # Only fill holes. New decisions, including ambiguity, always win.
        retained = 0
        for scope, rows in previous.items():
            if not rows:
                continue
            group = self.rules.get(scope, {})
            for src, dst in rows.items():
                if scope.startswith("play.") and "#" in scope and src in self.rules.get(scope.split("#")[0], {}):
                    continue
                if src not in group:
                    group[src] = dst
                    retained += 1
            if group:
                self.rules[scope] = group
        return retained


def index_relic_conflicts(left, right, catalog):
    # Keep a compact secondary index only for text that has different CN
    # renderings across seasons or even within the same collection.
    shared = left.keys() & right.keys()
    for topic in shared:
        a, b = left[topic].get("items", {}), right[topic].get("items", {})
        for ident in a.keys() & b.keys():
            for field in ("name", "usage", "shortUsage", "description", "unlockCondDesc"):
                src, dst = a[ident].get(field), b[ident].get(field)
                if src and src == dst and plain(src) in catalog.rules.get("rogue.items." + field, {}):
                    catalog.rules["rogue.items." + field][plain(src)] = ""
    for topic in shared:
        a, b = left[topic].get("items", {}), right[topic].get("items", {})
        for ident in a.keys() & b.keys():
            for field in ("name", "usage", "shortUsage", "description", "unlockCondDesc"):
                scope = "rogue.items." + field
                src = a[ident].get(field)
                dst = b[ident].get(field)
                if isinstance(src, str) and catalog.rules.get(scope, {}).get(plain(src)) == "":
                    for key in (ident, topic):
                        if src == dst:
                            catalog.rules.setdefault(scope + "#" + key, {})[plain(src)] = ""
                        else:
                            catalog.pair(scope, src, dst, key)


def validate_catalog(path: Path, locale: str) -> dict:
    with gzip.open(path, "rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("页面词库超出大小限制")
    obj = json.loads(raw)
    if obj.get("schema") != 1 or obj.get("locale") != locale or not isinstance(obj.get("rules"), dict):
        raise ValueError("页面词库格式或区服错误")
    if not obj["rules"] or any(
        not key or not isinstance(group, dict) or not group or
        any(not src or not isinstance(dst, str) for src, dst in group.items())
        for key, group in obj["rules"].items()
    ):
        raise ValueError("页面词库缺少有效规则")
    return obj


def check_event_coverage(current: dict, previous: dict) -> None:
    # Check fresh matches before retaining history. Otherwise even an empty
    # checkout of the summary directory would look like a successful update.
    for field in ("brief_paired", "stage_paired", "activity_stages", "loading_paired"):
        count, old = current.get(field, 0), previous.get(field, 0)
        if old and count < 0.9 * old:
            raise ValueError(f"{field}: {old} -> {count}, 新数据配对数量下降超过 10%，保留原词库")
    # Seasonal content can shrink normally. Treat disappearance of a whole
    # table or loss of all nested captions as a broken input or schema.
    for field in ("activity_paired", "event.activity_fields", "world_tips"):
        if previous.get(field) and not current.get(field):
            raise ValueError(f"{field}: 新数据没有可配对的记录，保留原词库")


def build_catalog(data: Path, locale: str, output: Path, *, cache: Path,
                  previous: Path | None = None, revision: str = "") -> dict:
    catalog = Catalog()
    roots = (data / locale, data / "cn")

    def tables(name):
        return [read_json(root / "gamedata/excel" / (name + ".json")) for root in roots]

    strings = []
    for name in ("init_text", "main_text", "string_map"):
        a, b = ([parse_string_map(root / "i18n/string_map.txt") for root in roots]
                if name == "string_map" else tables(name))
        strings.append((a, b))
        for key in a.keys() & b.keys():
            if a[key] == b[key] and isinstance(a[key], str) and re.fullmatch(r"[A-Z][A-Z0-9. -]{1,15}", a[key]):
                catalog.rules.setdefault("id:" + key, {})[a[key]] = ""
                continue
            catalog.pair("id:" + key, a[key], b[key])
            if not isinstance(a[key], str) or not isinstance(b[key], str) or "{" in a[key] + b[key]:
                continue
            text = canonical(a[key])
            if not text or text.startswith(("UNUSED", "dummy text")):
                continue
            if key.startswith(("SHOP_", "COMMON_SHOP_", "BUY_SKIN_")):
                catalog.pair("ui.shop", text, b[key])
            if key.startswith(("ROGUE", "RL0")):
                catalog.pair("ui.rogue", text, b[key])
            # For unbound controls index complete sentences only. A CN string
            # retained in the original language also vetoes global substitution.
            if 12 <= len(text) <= 1024 and (" " in text or re.search("[ぁ-ヿ]", text)):
                if text == canonical(b[key]):
                    catalog.rules.setdefault("ui.literal", {})[text] = ""
                else:
                    catalog.pair("ui.literal", text, b[key])
    a, b = tables("display_meta_table")
    build_home_conditions((a, b), [parse_string_map(root / "i18n/string_map.txt") for root in roots], catalog)
    themes = set.intersection(*({t["id"] for t in table["homeBackgroundData"]["themeList"]} for table in (a, b)))
    catalog.records("home", a["homeBackgroundData"]["themeList"], b["homeBackgroundData"]["themeList"],
                    "tmName tmDes tmUsage", keyed=True)
    rogue = tables("roguelike_topic_table")
    build_buff_tokens(rogue, catalog)
    build_relic_grades(rogue, catalog)
    a, b = [table["details"] for table in rogue]
    for topic in a.keys() & b.keys():
        for section, fields in (("monthSquad", "teamName teamSubName teamDes taskDes"),
                                ("items", "name description usage shortUsage unlockCondDesc"),
                                ("choices", "title description lockedCoverDesc"),
                                ("choiceScenes", "title description"), ("stages", "name description eliteDesc"),
                                ("recruitGrps", "name desc unlockDesc"), ("endings", "name desc")):
            catalog.records("rogue." + section, a[topic].get(section, {}), b[topic].get(section, {}), fields)
    index_relic_conflicts(a, b, catalog)
    a, b = tables("sandbox_perm_table")
    detail = a["detail"]
    extra_revision = ""
    if not detail.get("SANDBOX_V3", {}).get("sandbox_2"):
        try:
            extra = supplement(locale, cache)
            if compatible_v3(a, extra):
                detail.setdefault("SANDBOX_V3", {})["sandbox_2"] = extra["detail"]["SANDBOX_V3"]["sandbox_2"]
                extra_revision = SUPPLEMENT
        except (OSError, ValueError, KeyError) as error:
            print(f"{locale}: optional sandbox supplement unavailable ({error})")
    for number in (1, 2):
        key = "sandbox_" + str(number)
        prefix = "sb" + str(number)
        items = {k: v for k, v in a["itemData"].items() if k.startswith(key + "_")}
        catalog.records(prefix + ".items", items, b["itemData"], "itemName itemUsage itemDesc", keyed=True)
        template = "SANDBOX_V" + str(number + 1)
        left = detail.get(template, {}).get(key, {})
        right = b["detail"].get(template, {}).get(key, {})
        for section, fields in (("questData", "questTitle questDesc questTargetDesc"),
                                ("eventSceneData", "title desc"), ("eventChoiceData", "title desc"),
                                ("taskData", "taskBaseDesc taskDesc taskTypeDesc"),
                                ("stageData", "name description"), ("achievementData", "name desc")):
            catalog.records(prefix + "." + section, left.get(section, {}), right.get(section, {}), fields,
                            keyed=section in {"questData", "taskData"})
    gameplay = build_modes(rogue, (a, b), strings, catalog, locale)
    build_ui(roots, catalog)
    events = build_events(roots, locale, catalog)
    text_root = output.parent.parent / "Translation/zh/Text"
    audit = scan_display(roots, text_root, catalog)
    prior = validate_catalog(previous, locale) if previous and previous.is_file() else {}
    check_event_coverage(events, prior.get("events", {}))
    check_modes(gameplay, prior.get("gameplay", {}))
    old = prior.get("rules", {})
    story = collect_context(roots, text_root, catalog.rules, old)
    kept = catalog.retain(old)
    info = {"schema": 1, "locale": locale, "revision": revision, "supplement": extra_revision,
            "rules": catalog.rules, "events": events, "gameplay": gameplay}
    art = build_art(locale, themes, cache, prior.get("homeArt", {}))
    rogue_art = add_rogue_art(data, cache, art, prior.get("homeArt", {}))
    events["images"] = add_event_art(data, cache, art, prior.get("homeArt", {}))
    if art:
        info["homeArt"] = art
    output.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(info, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if len(raw) > MAX_BYTES:
        raise ValueError("页面词库超出大小限制")
    output.write_bytes(gzip.compress(raw, compresslevel=6, mtime=0))
    validate_catalog(output, locale)
    return {"scopes": len(catalog.rules), "retained": kept, "supplement": extra_revision, "story": story,
            "display_scan": audit, "events": events, "gameplay": gameplay,
            "rogue_art": rogue_art,
            "mode_images": sum(k.startswith("mode/") for k in art.get("buttons", {})),
            "home_buttons": sum(not k.startswith("mode/") for k in art.get("buttons", {})),
            "id_scopes": sum(s.startswith("id:") for s in catalog.rules),
            "pairs": sum(bool(t) for group in catalog.rules.values() for t in group.values()),
            "ambiguous": sum(not t for group in catalog.rules.values() for t in group.values())}
