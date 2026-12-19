"""Page-specific text from event records, story briefs and loading screens."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from pathlib import Path

from .display_scan import canonical, display_escapes
from .mapping import AUTO_CHESS_DEBUG_TARGET_RE
from .tip_links import TIP_LINKS
from .util import contains_han, read_json, relative_files

# Some releases reuse the same background for a different world entry.
# The former CN record still describes the subject shown in EN and JP.
LUNGMEN = {
    "title": "龙门", "description": "由魏彦吾治理的移动城邦，楼宇林立，交通发达，是炎国重要经济中心之一。",
    "tip": "龙门——由贵族魏彦吾领导的移动城邦；开放、包容、自由是其最大的特征。",
}
ID_FIELDS = ("id", "key", "storyId", "stageId", "missionId", "zoneId", "activityId", "actId",
             "runeId", "slotPackId", "taskId", "groupId", "itemId", "nodeId", "mapId", "tipId")
CAPTION = re.compile(r"(?:[Nn]ame|[Tt]itle|[Tt]ext|[Dd]esc(?:ription)?|[Tt]ips?|[Ss]ummary|"
                     r"[Mm]essage|[Rr]ule\d*|[Cc]ontent|[Hh]int|[Ll]abel|[Ss]logan)$")


def key(text):
    return canonical(text.replace("{@nbs}", " ").translate(str.maketrans("‘’", "''"))
                     .replace("\u200b", "").replace("\ufeff", "").replace("\u00ad", ""))


def quantities(text):
    # Compare the visible values, excluding color codes and rich tags. A
    # different calendar, reward or patch balance must not be copied from CN.
    normalized = unicodedata.normalize("NFKC", key(text))
    return Counter(re.findall(r"\d+(?:\.\d+)?", normalized))


def fields(left, right, ids=ID_FIELDS):
    """Join lists by a common, unique key. Never zip two event calendars."""
    if isinstance(left, dict) and isinstance(right, dict):
        for ident in left.keys() & right.keys():
            a, b = left[ident], right[ident]
            if isinstance(a, dict) and isinstance(b, dict):
                yield ident, a, b
    elif isinstance(left, list) and isinstance(right, list) and left and right:
        for name in ids:
            if not all(isinstance(x, dict) and isinstance(x.get(name), (str, int))
                       and str(x[name]) for rows in (left, right) for x in rows):
                continue
            a, b = ({str(r[name]): r for r in rows} for rows in (left, right))
            if len(a) == len(left) and len(b) == len(right):
                yield from fields(a, b)
                return


def publish(catalog, scope, src, dst, ident=""):
    if not isinstance(src, str) or not isinstance(dst, str):
        return
    source = key(src)
    target = display_escapes(dst.replace("{@nbs}", "\u00a0")).strip()
    if not source:
        return
    if source == key(target):
        # Shared JP/CN labels must not acquire another entity's translation.
        for group in ([scope, scope + "#" + ident] if ident else [scope]):
            catalog.rules.setdefault(group, {})[source] = ""
    else:
        catalog.pair(scope, source, target, ident)


def loading(tables, locale, catalog, stats):
    left, right = (t.get("tips", []) for t in tables)
    linked = set()

    def add(a, b):
        if a.get("category") == b.get("category") and a.get("tip") and b.get("tip"):
            publish(catalog, "loading.tip", a["tip"], b["tip"])
            linked.add(a["tip"])

    for _, a, b in fields(left, right, ("tipId", "id")):
        add(a, b)
    # Older tables have no IDs. Require a unique match on both sides. Do not
    # promote position or weight to identity when either region inserts a tip.
    for category, en, jp, cn in TIP_LINKS:
        def find(rows, prefix):
            return [t for t in rows if t.get("category") == category and t.get("tip", "").startswith(prefix)]
        matches = find(left, en if locale == "en" else jp)
        targets = find(right, cn)
        if not targets and LUNGMEN["tip"].startswith(cn):
            targets = [dict(LUNGMEN, category=category)]
        if len(matches) == len(targets) == 1 and matches[0]["tip"] not in linked:
            add(matches[0], targets[0])
    stats.update(loading_paired=len(linked), loading_unpaired=len(left) - len(linked))
    for ident, a, b in fields(*(t.get("worldViewTips", []) for t in tables), ids=("backgroundPicId",)):
        if ident == "worldtip_lungmen" and a.get("title") in ("Lungmen", "龍門") and b.get("title") == "炎国":
            b = LUNGMEN
        for name in ("title", "description"):
            publish(catalog, "loading.tip", a.get(name), b.get(name))
        stats["world_tips"] += 1


def briefs(roots, reviews, catalog, stats):
    # storyInfo points to a separate plain-text asset, not an AVG script.
    files = [relative_files(root / "gamedata/story/[uc]info", "*.txt") for root in roots]
    links = {}
    for _, a, b in fields(*reviews):
        publish(catalog, "brief.chapter", a.get("name"), b.get("name"))
        for _, x, y in fields(a.get("infoUnlockDatas"), b.get("infoUnlockDatas"), ("storyId",)):
            for field, scope in (("storyName", "brief.title"), ("avgTag", "brief.tag")):
                publish(catalog, scope, x.get(field), y.get(field))
            if x.get("storyInfo") and y.get("storyInfo"):
                def path(row):
                    return row["storyInfo"].replace("\\", "/").casefold().removeprefix("[uc]").removeprefix(
                        "info/").removesuffix(".txt") + ".txt"
                src, dst = path(x), path(y)
                if links.setdefault(src, dst) != dst:
                    links[src] = ""
    for name, source in files[0].items():
        target = files[1].get(links.get(name, name))
        if not target:
            stats["brief_missing"] += 1
            continue
        x, y = (p.read_text(encoding="utf-8-sig").strip() for p in (source, target))
        if not x or not y:
            stats["brief_blank"] += 1
            continue
        publish(catalog, "brief.body", x, y, name[:-4])
        stats["brief_paired"] += 1


def event_fields(left, right, scope, catalog, stats):
    # Nested event types have different field layouts, but the same semantics
    # for ID maps and caption fields. Ignore anonymous arrays and asset IDs.
    if isinstance(left, list) and isinstance(right, list):
        for _, a, b in fields(left, right):
            event_fields(a, b, scope, catalog, stats)
    elif isinstance(left, dict) and isinstance(right, dict):
        if left.get("id") is not None and right.get("id") is not None and left["id"] != right["id"]:
            stats["event_id_conflicts"] += 1
            return
        for name in left.keys() & right.keys():
            a, b = left[name], right[name]
            if isinstance(a, (dict, list)):
                event_fields(a, b, scope, catalog, stats)
            elif (isinstance(a, str) and isinstance(b, str) and a and b and CAPTION.search(name)
                  and contains_han(b) and not re.fullmatch(r"[a-z0-9]+(?:[_/][a-z0-9]+)+", a)):
                if AUTO_CHESS_DEBUG_TARGET_RE.match(b):
                    stats["event_debug_skipped"] += 1
                    continue
                if quantities(a) != quantities(b):
                    # Explicit veto also blocks stale translations retained from
                    # an earlier season or an unscoped table dictionary.
                    src = key(a)
                    if src and len(src) <= 8192 and "{" not in src and "}" not in src:
                        catalog.rules.setdefault(scope, {})[src] = ""
                    stats["event_number_conflicts"] += 1
                    continue
                publish(catalog, scope, a, b)
                stats[scope + "_fields"] += 1


def crisis_templates(locale, catalog):
    # Current seasonInfoDataMap contains season metadata only. These bounded
    # display templates cover recurring live modifiers without fixing a season
    # number, an attack percentage or a score. Published exact rows win.
    def add(source, target):
        if key(source) not in catalog.rules.get("event.crisis", {}):
            catalog.pair("crisis.live", key(source), target)

    jp = locale == "jp"
    for en, ja, cn in (("Powerful Enemy", "凶敵", "恶敌"), ("Weakness", "衰退", "衰退")):
        add(("指標グループ：" + ja) if jp else ("Objective Set: " + en), "指标集：" + cn)
    for en, ja, cn in (("REWARDS", "報酬", "奖励"), ("Rewards", "報酬", "奖励")):
        add(ja if jp else en, cn)
    for en, ja, cn in (
        ("All enemies gain {0}% ATK", "全ての敵の攻撃力{0}%", "所有敌人的攻击力{0}%"),
        ("All enemies gain {0}% Max HP", "全ての敵の最大HP{0}%", "所有敌人的最大生命值{0}%"),
        ("All enemies gain {0} DEF", "全ての敵の防御力{0}", "所有敌人的防御力{0}"),
        ("All enemies gain {0} RES", "全ての敵の術耐性{0}", "所有敌人的法术抗性{0}"),
        ("All enemies take {0}% Physical damage", "全ての敵の受ける物理ダメージ{0}%", "所有敌人受到的物理伤害{0}%"),
        ("All enemies take {0}% Arts damage", "全ての敵の受ける術ダメージ{0}%", "所有敌人受到的法术伤害{0}%"),
        ("All friendly units gain {0}% ATK", "全ての味方の攻撃力{0}%", "所有我方单位的攻击力{0}%"),
        ("All friendly units gain {0}% Max HP", "全ての味方の最大HP{0}%", "所有我方单位的最大生命值{0}%"),
        ("All friendly units gain {0}% Redeployment Time", "全ての味方の再配置時間{0}%", "所有我方单位的再部署时间{0}%"),
    ):
        source = ja if jp else en
        add(source, cn)
        for suffix in (("（同類効果は重複可能）", " （同類効果は重複可能）") if jp
                       else (" (stacks with similar effects)",)):
            add(source + suffix, cn + "（同类效果叠加）")


def build_events(roots: tuple[Path, Path], locale, catalog):
    stats = Counter()

    def tables(name):
        paths = [root / "gamedata/excel" / name for root in roots]
        return [read_json(path) if path.is_file() else {} for path in paths]

    loading(tables("tip_table.json"), locale, catalog, stats)
    briefs(roots, tables("story_review_table.json"), catalog, stats)
    stages = [t.get("stages", {}) for t in tables("stage_table.json")]
    for ident, a, b in fields(*stages):
        if any(a.get(k) != b.get(k) for k in ("stageId", "stageType", "levelId")):
            stats["stage_conflicts"] += 1
            continue
        for name in ("name", "description"):
            publish(catalog, "stage." + name, a.get(name), b.get(name), ident if name == "name" else "")
        stats["stage_paired"] += 1
        if a.get("stageType") == "ACTIVITY":
            stats["activity_stages"] += 1
    # Store per-stage overrides for descriptions only when needed.
    for ident, a, b in fields(*stages):
        if (a.get("description") and catalog.rules.get("stage.description", {}).get(key(a["description"])) == ""
                and all(a.get(k) == b.get(k) for k in ("stageId", "stageType", "levelId"))):
            publish(catalog, "stage.description", a["description"], b.get("description"), ident)
    for label in (("Recommend Operator Lv.", "Recommend Operator Lv", "Recommended Operator Lv.")
                  if locale == "en" else ("推奨平均レベル", "推奨レベル")):
        catalog.pair("stage.label", label, "推荐平均等级")
    acts = tables("activity_table.json")
    for _, a, b in fields(*(t.get("basicInfo", {}) for t in acts)):
        publish(catalog, "brief.chapter", a.get("name"), b.get("name"))
        stats["activity_paired"] += 1
    event_fields(*acts, "event.activity", catalog, stats)
    shared = set.intersection(*({p.name for p in (r / "gamedata/excel").glob("crisis*.json")} for r in roots))
    for name in sorted(shared):
        event_fields(*tables(name), "event.crisis", catalog, stats)
    crisis_templates(locale, catalog)
    return dict(stats)
