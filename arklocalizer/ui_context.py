"""Compose visible UI labels from matching record IDs and official formats."""
from __future__ import annotations

import re
from collections import Counter

from .mapping import parse_string_map, strip_display_markup
from .display_scan import display_escapes
from .util import read_json


# Argument roles are specific to the text ID. Never treat a player name or
# an arbitrary substring as an operator, even when it looks like a name.
FORMATS = {
    "num,item,num,item": "EXCHANGE_DIAMOND_TEXT GACHA_BUY_DIAMOND_SHARD SHOP_NODIAMOND_SHD_COMMON",
    "item": """SHOP_GP_TICKET_JUDGE_DIALOG_TIP_FORMAT ACTIVITY_POTENTIAL_DESC
              SHOP_CANNONT_AFFORD SHOP_ROUTE_TO_CASH_SHOP SHOP_RANDOMSKIN_GETALL2""",
    "skin": "SHOP_SKIN_COMMON BUY_SKIN_ENSURE_2",
    "op,skin": "SHOP_BUY_SKIN",
    "item,num": "SHOP_MONTHLY_SUB_START SHOP_MONTHLY_SUB_PERDAY",
    "num,item": "RECRUIT_UNLOCK_BUILD_SLOT",
    "num,item,num": "AP_BUY_TEXT_WITHOUT_REMAINTIMES",
    "num,item,num,num": "AP_BUY_TEXT",
    "op": """POTENTIAL_FAIL POTENTIAL_SUCC ACTIVITY_POTENTIAL_UP ACTIVITY_POTENTIAL_FULL
             FULL_POTENTIAL_CHARACTER_FORMAT SQUAD_ASSIST_INVALID UNIEQUIP_COMMON_CHAR
             SHOP_SKIN_CHAR_NAME SHOP_CHAR_COMMON SHOP_DETAIL_CHAR_COMMON SHOP_CHAR_FORMAT
             SHOP_SKIN_SELECT_PAGE_CHARACTER_NAME_FORMAT SP_CHAR_MISSION_LOCKED_DESC
             CHAR_SHOW_UNIEQUIP_UNLOCK_HINT ALERT_NOT_ENOUGH RL02_EXPEDITION_SELECT_DESC_NO_MUTATION
             ROGUE_5_DLC1_UI_EXPEDITION_SELECTED_TIP_ENDINGFOUR
             ACT1VHALFIDLE_ASSIST_ADD_SUCC_TOAST ACT1VHALFIDLE_ASSIST_CLEAR_SUCC_TOAST
             ACT1VHALFIDLE_COMMON_ASSIST_TOAST""",
    "op,num": "ALERT_EVOLVE_NOT_ENOUGH_LEVEL_TEMPLATE",
    "op,voice": "VOICELANG_SETTING_SINGLE_SWITCH VOICELANG_SETTING_ALREADY_SELECT",
    "op,story": "CHAR_STORY_UNLOCK_TIP",
    "op,module": "TOAST_UNIEQUIP_MISSION_UPDATE",
    "module": "UNIEQUIP_UNLOCK_CONFIRM_INFO ROGUELIKE_TOPIC_ENDING_SP_OPERATOR_INFO_UNIEQUIP_ACTIVE",
    "module,num": "UNIEQUIP_LEVELUP_CONFIRM_INFO",
    "skillname": "CHAR_EVOLVE_NEW_SKILL DESC_UPLEVEL_SKILL_UNLOCK",
    "skillname,num": "BUILDING_TRAIN_FINISH_FULL",
    "talent": """CHAR_EVOLVE_UP_TALENT CHAR_EVOLVE_NEW_TALENT EVOLVE_NEW_TALENT_REMAIN
                 EVOLVE_NEW_TALENT DESC_UPLEVEL_TALENT_UNLOCK UNIEQUIP_UNLOCK_INFO_TALENT
                 UNIEQUIP_LEVELUP_TALENT UNIEQUIP_LEVELUP_NEW_TALENT""",
}


def build_formats(strings, catalog):
    for signature, names in FORMATS.items():
        for name in names.split():
            src, dst = [display_escapes(lang.get(name, "")) for lang in strings]
            src = " ".join(strip_display_markup(src).split())
            slots = re.findall(r"\{(\d)\}", src)
            if (set(slots) != {str(n) for n, _ in enumerate(signature.split(","))}
                    or Counter(slots) != Counter(re.findall(r"\{(\d)\}", dst))
                    or re.search(r"[{}]", re.sub(r"\{\d\}", "", src + dst))
                    or "\x1f" in src + dst or len(src + dst) > 1024):
                continue
            catalog.rules.setdefault("ui.formats", {})[name] = "\x1f".join((signature, src, dst))


def build_building(roots, strings, catalog):
    left, right = strings
    for key in left.keys() & right.keys():
        if key.startswith("BUILDING_BROOM_"):
            catalog.pair("base.room", left[key], right[key], key.split("_")[2])
        if key.startswith("BUILDING_"):
            catalog.pair("base.ui", left[key], right[key])

    # The client concatenates three independent strings before setting Text.
    for joiner in ("", " "):
        variants = []
        for table in strings:
            phase, level, suffix = (table.get("BUILDING_BUFF_UNLOCK_" + name, "")
                                    for name in ("EVOLVE_PHASE", "LEVEL", "DESC"))
            rows = [phase + suffix if phase and suffix else "", level + suffix if level and suffix else ""]
            if phase and level and suffix:
                rows.append(phase + joiner + level.replace("{0}", "{1}") + suffix)
            variants.append(rows)
        for src, dst in zip(*variants):
            if src and dst:
                catalog.pair("base.unlock", src, dst)

    def buffs(root):
        path = root / "gamedata/excel/building_data.json"
        return read_json(path).get("buffs", {}) if path.is_file() else {}

    a, b = map(buffs, roots)
    for key in a.keys() & b.keys():
        for field, scope in (("buffName", "base.skill"), ("description", "base.desc")):
            src, dst = a[key].get(field), b[key].get(field)
            if src and src == dst:
                for group in (scope, scope + "#" + key):
                    catalog.rules.setdefault(group, {})[strip_display_markup(src).strip()] = ""
            else:
                catalog.pair(scope, src, dst, key)


def build_ui(roots, catalog):
    def load_strings(root):
        result = parse_string_map(root / "i18n/string_map.txt")
        for table in ("init_text", "main_text"):
            path = root / "gamedata/excel" / (table + ".json")
            if path.is_file():
                result.update({k: v for k, v in read_json(path).items() if isinstance(v, str)})
        return result

    strings = list(map(load_strings, roots))
    left, right = strings
    build_formats(strings, catalog)
    build_building(roots, strings, catalog)
    # The regional string ID was retired in CN. Use the matching pre-vault
    # confirmation only in the token dialog (the JP question is generic).
    key = "SHOP_DECOMPOSE_POTENTIAL"
    target = right.get(key) or right.get("&&gi2gu068oopfyqvy")
    if target and "信物" in target:
        catalog.pair("ui.exchangeTokens", left.get(key), target)
        catalog.pair("id:" + key, left.get(key), target)
        if left.get(key) == "Exchange excess Tokens for certificates?":
            catalog.pair("ui.literal", left[key], target)
    for name in left.keys() & right.keys():
        if name.startswith("TAG_SKILL_"):
            catalog.pair("ui.skill", left[name], right[name])
        elif name.startswith("ATTR_"):
            catalog.pair("ui.attribute", left[name], right[name])

    def records(table, section=None):
        def load(root):
            path = root / "gamedata/excel" / (table + "_table.json")
            data = read_json(path) if path.is_file() else {}
            return data.get(section, {}) if section else data
        a, b = map(load, roots)
        for ident in a.keys() & b.keys():
            yield a[ident], b[ident]

    for a, b in records("item", "items"):
        x, y = a.get("name"), b.get("name")
        if x and x == y and len(x) <= 128 and not any(c in x for c in "{}<>"):
            # JP and CN share spellings such as 合成玉. Keep these as valid
            # arguments, never as global replacements.
            items = catalog.rules.setdefault("ui.item", {})
            if items.setdefault(x, y) != y:
                items[x] = ""
        elif x and y and len(x) <= 128 and not any(c in x + y for c in "{}<>"):
            catalog.pair("ui.item", x, y)

    for a, b in records("skin", "charSkins"):
        if a.get("charId") == b.get("charId"):
            catalog.pair("ui.skin", *((v.get("displaySkin") or {}).get("skinName") for v in (a, b)))

    for a, b in records("character"):
        if (a.get("isNotObtainable") is False and b.get("isNotObtainable") is False
                and a.get("profession") not in {"TOKEN", "TRAP"}):
            catalog.pair("ui.op", a.get("name"), b.get("name"))
            for sa, sb in zip(a.get("talents") or [], b.get("talents") or []):
                ca, cb = sa.get("candidates") or [], sb.get("candidates") or []
                if len(ca) == len(cb):
                    for x, y in zip(ca, cb):
                        catalog.pair("ui.talent", x.get("name"), y.get("name"))
        src, dst = (row.get("tagList") or [] for row in (a, b))
        if src and len(src) == len(dst) and all(src + dst):
            catalog.pair("ui.tags", " ".join(src), " ".join(dst))
            for x, y in zip(src, dst):
                catalog.pair("ui.tag", x, y)

    for a, b in records("skill"):
        if a.get("levels") and b.get("levels"):
            catalog.pair("ui.skillname", a["levels"][0].get("name"), b["levels"][0].get("name"))
    for a, b in records("charword", "voiceLangTypeDict"):
        catalog.pair("ui.voice", a.get("name"), b.get("name"))
    for a, b in records("story_review"):
        if (a.get("id") or "").startswith("story_"):
            catalog.pair("ui.story", a.get("name"), b.get("name"))

    for a, b in records("uniequip", "missionList"):
        catalog.pair("ui.mission", a.get("desc"), b.get("desc"))
    for a, b in records("uniequip", "equipDict"):
        names = [row.get("uniEquipName") for row in (a, b)]
        if not all(names):
            continue
        catalog.pair("ui.module", *names)
        for action, levels in (("UNLOCK", [""]), ("LEVELUP", ["2", "3"])):
            key = "UNIEQUIP_" + action + "_CONFIRM_INFO"
            for level in levels:
                if all("{0}" in lang.get(key, "") for lang in strings):
                    catalog.pair("ui.confirm", *(lang[key].replace("{0}", name).replace("{1}", level)
                                                for lang, name in zip(strings, names)))

    for a, b in records("zone", "zones"):
        key = "STAGE_WEEKLY_COMMON_NAME"
        if (a.get("type") == b.get("type") == "WEEKLY" and all(lang.get(key) for lang in strings)
                and a.get("zoneNameSecond") and b.get("zoneNameSecond")):
            catalog.pair("ui.drop", *(f"<{lang[key]}>{row['zoneNameSecond']}"
                                      for lang, row in zip(strings, (a, b))))
    def locked(code, events=None):
        key = "TOAST_UNIEQUIP_MISSION_STAGE_LOCKED"
        if events:
            key += "_IN_RETRO"
        if not left.get(key) or not right.get(key):
            return
        for sep in (("", " ") if events else ("",)):
            catalog.pair("ui.toast", *(lang[key].replace("{0}", event).replace("{1}", code)
                         for lang, event in zip(strings, (events[0] + sep, events[1]) if events else (code, code))))

    for a, b in records("stage", "stages"):
        code = a.get("code")
        if not code or code != b.get("code"):
            continue
        if a.get("name") and b.get("name"):
            catalog.pair("ui.stage", code + " " + a["name"], code + " " + b["name"])
        if a.get("stageType") == b.get("stageType") == "MAIN":
            locked(code)
            # Newer main stages have parallel NORMAL and SIX_STAR records,
            # both with diffGroup NONE. They use different CN labels.
            if a.get("diffGroup") == b.get("diffGroup") == "NONE" and a.get("difficulty") == b.get("difficulty") == "SIX_STAR":
                for kind in ("BASE", "ADVANCE"):
                    label = "STAGE_SIX_STAR_" + kind + "_DROP_JUMP_NAME"
                    if left.get(label) and right.get(label):
                        catalog.pair("ui.drop", left[label] + " " + code, right[label] + " " + code)
        key = f"ZONE_{a.get('diffGroup')}_SHORT"
        if a.get("diffGroup") == b.get("diffGroup") and left.get(key) and right.get(key):
            catalog.pair("ui.drop", left[key] + " " + code, right[key] + " " + code)

    paths = [root / "gamedata/excel/retro_table.json" for root in roots]
    if all(path.is_file() for path in paths):
        tables = [read_json(path) for path in paths]
        stages = [t.get("stageList") or {} for t in tables]
        for stage in stages[0].keys() & stages[1].keys():
            a, b = (s[stage] for s in stages)
            ids = [t["zoneToRetro"].get(x.get("zoneId")) for t, x in zip(tables, (a, b))]
            if ids[0] and ids[0] == ids[1] and a.get("code") and a["code"] == b.get("code"):
                events = [t["retroActList"].get(ids[0], {}).get("name") for t in tables]
                if all(events):
                    locked(a["code"], events)
