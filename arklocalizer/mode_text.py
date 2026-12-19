"""Index rendered labels within a game mode, retaining topic-specific collisions."""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from .display_scan import display_escapes
from .event_text import ID_FIELDS, fields, key, quantities
from .mode_tips import MODE_TIPS
from .util import contains_han

LABEL = re.compile(r"^summary[A-Z]\w*|(?:name|title|desc(?:ription)?|des|text|usage|tips?|hint|message|"
                   r"rhythm|endingScene|status|info|toast|warning|descriptionDetail|"
                   r"label|summary|content|rule|obtainApproach|dialog|slogan|intro)\d*$", re.I)
ROW_IDS = ID_FIELDS + ("bandId", "level", "grade", "choiceId", "sceneId", "relicId",
                      "squadId", "endingId", "trapId", "conditionId", "typeId", "modeId",
                      "avgId", "baseLevelId", "challengeDay", "monthlyRushId", "textId", "chatZoneId")
TOPIC = re.compile(r"^(rogue_\d+|sandbox_\d+)(?:_|$)")


def merge(rows, source, target):
    old = rows.setdefault(source, target)
    if old == target:
        return
    # The buff and normal versions of a coin may only differ in punctuation.
    # Never fold a different value, word or sign. Prefer the authored styling.
    def wording(s):
        return key(s).replace("。（", "（").rstrip("。")
    if old and target and wording(old) == wording(target):
        rows[source] = min((old, target), key=lambda s: ("<" not in s, len(s), s))
    else:
        rows[source] = ""


def labels(a, b, path=()):
    if isinstance(a, dict) and isinstance(b, dict):
        if any(a[k] != b[k] for k in ("id", "bandId", "itemId", "stageId") if k in a and k in b):
            return
        for name in a.keys() & b.keys():
            src, dst = a[name], b[name]
            if isinstance(src, (dict, list)):
                yield from labels(src, dst, (*path, name))
            elif isinstance(src, str) and isinstance(dst, str) and LABEL.search(name):
                yield (*path, name), src, dst
    elif isinstance(a, list) and isinstance(b, list):
        if path and path[-1] == "difficulties":
            def modes(rows):
                return {str((r["modeDifficulty"], r["grade"])): r for r in rows
                        if isinstance(r, dict) and "modeDifficulty" in r and "grade" in r}
            left, right = modes(a), modes(b)
            if len(left) == len(a) and len(right) == len(b):
                yield from labels(left, right, path)
            return
        ids = ("type",) if path and path[-1] == "variants" else ROW_IDS
        for ident, src, dst in fields(a, b, ids):
            yield from labels(src, dst, (*path, ident))


def mode_tips(rogue, sandbox, locale, catalog):
    def tips(r, s):
        tables = dict(r.get("details", {}))
        for branch in s.get("detail", {}).values():
            tables.update(branch)
        return {topic: [item["tip"] for item in (table.get("buildTipData") or table.get("battleLoadingTips") or [])
                        if isinstance(item.get("tip"), str)] for topic, table in tables.items()}

    left, right = [tips(r, s) for r, s in zip(rogue, sandbox)]
    count = 0
    for topic, anchors in MODE_TIPS.items():
        for en, jp, cn in anchors:
            x = [s for s in left.get(topic, []) if s.startswith(en if locale == "en" else jp)]
            y = [s for s in right.get(topic, []) if s.startswith(cn)]
            if len(x) == len(y) == 1:
                catalog.pair("loading.tip", key(x[0]), y[0])
                count += 1
    return count


def build_modes(rogue, sandbox, strings, catalog, locale="en"):
    stats = Counter()
    stats["loading_tips"] = mode_tips(rogue, sandbox, locale, catalog)
    per_topic = defaultdict(dict)
    families = Counter()

    def emit(group, topic, src, dst, *, initial_items=False):
        if not src or not dst or not contains_han(dst):
            return
        source = key(src)
        target = display_escapes(dst.replace("{@nbs}", "\u00a0")).strip()
        if (not source or len(source) > 8192 or len(target) > 16384
                or "{" in source + target or "}" in source + target
                or re.fullmatch(r"(?:UNUSED|dummy text)(?:[ _-]*\d+)?", source, re.I)):
            return
        numeric_source = source
        if initial_items:
            # JP writes an explicit single starting blueprint. CN uses the
            # item name alone. Do not ignore x1 in costs, buffs or objectives.
            numeric_source = re.sub(r"(?m)^(・初期所持：設計図[^\n×]+)×1(?=\n|$)", r"\1", display_escapes(src))
        if quantities(numeric_source) != quantities(target):
            stats["different_values"] += 1
            return
        if source == key(target):
            target = ""
        merge(catalog.rules.setdefault(group, {}), source, target)
        if topic:
            merge(per_topic[group, topic], source, target)

    for mode, tables in (("rogue", rogue), ("sandbox", sandbox)):
        group = "play." + mode
        for path, src, dst in labels(*tables):
            topic = next((m[1] for part in path if (m := TOPIC.match(part))), "")
            initial = "bandDataMap" in path and path[-1] == "effectDesc"
            emit(group, topic, src, dst, initial_items=initial)
            if "bandDataMap" in path:
                families["tactics"] += 1
            if "archiveComp" in path:
                families["archives"] += 1
            if "stageData" in path or "bandDataMap" in path or "stages" in path:
                left, right = (display_escapes(t).splitlines() for t in (src, dst))
                if 1 < len(left) == len(right):
                    for x, y in zip(left, right):
                        emit(group, topic, x, y, initial_items=initial)
            if mode != "rogue" or path[-1] != "name" or len(path) < 2:
                continue
            if re.fullmatch(r"rogue_\d+_band_\d+", path[-2]):
                emit("play.band", topic, src, dst)
            for section, scope in (("zones", "zone"), ("endings", "ending"), ("difficulties", "difficulty")):
                if section in path:
                    emit("play." + scope, topic, src, dst)
        for left, right in strings:
            for ident in left.keys() & right.keys():
                if not ident.startswith(("ROGUE", "RL0") if mode == "rogue" else ("SANDBOX", "SAND_BOX")):
                    continue
                src, dst = left[ident], right[ident]
                if not isinstance(src, str) or not isinstance(dst, str):
                    continue
                emit(group + ".ui", "", src, dst)
                if ident.startswith("ROGUELIKE_INIT_"):
                    emit("play.init", "", src, dst)
                if ident == "ROGUELIKE_SHOP_CONFIRM_BUY_INVALID_FORMAT_GOLD":
                    for topic, a, b in fields(*(r["details"] for r in rogue)):
                        gold = topic + "_gold"
                        x, y = (r.get("items", {}).get(gold, {}).get("name") for r in (a, b))
                        if x and y:
                            emit("play.shop", topic, src.replace("{0}", x), dst.replace("{0}", y))
    # The common table holds unambiguous translations only. Store overrides
    # just for collisions so the loader does not allocate each theme twice.
    counts = {}
    for (group, topic), values in per_topic.items():
        common = catalog.rules[group]
        if group in ("play.rogue", "play.sandbox"):
            counts[topic] = sum(map(bool, values.values()))
        overrides = {s: t for s, t in values.items() if t and t != common[s]}
        if overrides:
            catalog.rules[group + "#" + topic] = overrides
            stats["topic_variants"] += len(overrides)
    for group in ("rogue", "sandbox"):
        stats[group] = sum(map(bool, catalog.rules.get("play." + group, {}).values()))
    return dict(stats, topics=counts, **families)


def check_modes(current, previous):
    for group in ("rogue", "sandbox", "tactics", "archives", "loading_tips"):
        if current.get(group, 0) < previous.get(group, 0) * 0.85:
            raise ValueError("玩法词库覆盖量异常下降 " + group)
    for topic, count in previous.get("topics", {}).items():
        if count and not current.get("topics", {}).get(topic):
            raise ValueError("玩法词库缺少已有主题 " + topic)
