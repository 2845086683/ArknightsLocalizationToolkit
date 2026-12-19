"""Dialogue, narration and decision contexts for the direct UI loader.

Common, unambiguous lines already live in the flat dictionary. Store only
differences and collisions in the page layer, keeping every source check.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from .story import parse_story_line
from .util import RICH_TEXT_TAG_RE, contains_han, read_json, relative_files
from .xunity import decode_translation_line

SEP = "\x1f"
NICK = "{@nickname}"
NICK_TOKEN = re.compile(re.escape(NICK), re.I)
SPACE = re.compile(r"\s+")
BREAK = re.compile(r"<br\s*/?>", re.I)
CUES = {"background", "image", "character", "charslot", "playmusic", "playsound",
        "predicate", "blocker", "stopmusic", "dialog", "cameraeffect"}
TEXT = {"plain", "name", "dialog", "multiline", "popupdialog", "narration", "animtext",
        "voicewithin", "title", "subtitle", "sticker", "tutorial"}


def key(text: str) -> str:
    return SPACE.sub(" ", RICH_TEXT_TAG_RE.sub("", BREAK.sub(" ", text))
                     .replace("\\n", " ").replace("\\r", " ").replace("\u200b", "")).strip()


@dataclass(frozen=True, slots=True)
class Beat:
    line: int
    kind: str
    speaker: str
    parts: tuple[str, ...]
    branch: str


def parse_script(text: str):
    beats, cues, shapes = [], [], []
    for number, raw in enumerate(text.splitlines(), 1):
        row = parse_story_line(NICK_TOKEN.sub(NICK, raw) if "{" in raw else raw)
        tag = row.skeleton.split("|", 1)[0]
        shapes.append(row.skeleton)
        attr = row.attributes
        if tag in CUES and not row.tail:
            # Include non-translated asset references, not localized captions.
            cue = (tag, *(attr.get(k, "") for k in ("image", "name", "slot", "key", "references")))
            cues.append((len(beats), cue))
        if tag == "decision" and attr.get("options"):
            options = attr["options"]
            branch = attr.get("values", "")
            parts = options.split(";")
            # A semicolon followed by a space can be punctuation within an
            # English sentence. Only accept a split confirmed by branch IDs.
            if branch and len(parts) > len(branch.split(";")):
                candidate = re.split(r";(?!\s)", options)
                if len(candidate) == len(branch.split(";")):
                    parts = candidate
            beats.append(Beat(number, tag, "", tuple(s.strip() for s in parts), branch))
        elif tag in TEXT:
            value = row.tail or attr.get("text") or attr.get("content")
            # Some clients animate each progress square in a separate hidden
            # sticker. These frames have no localizable text of their own.
            if tag == "sticker" and value and re.fullmatch(r"[\s■]+", value):
                continue
            if value:
                speaker = attr.get("name", "") if tag in {"name", "multiline"} else ""
                if tag == "sticker" and attr.get("id"):
                    cues.append((len(beats), (tag, attr["id"])))
                beats.append(Beat(number, tag, speaker, (value.replace("\\n", "\n"),), ""))
                if tag == "sticker" and attr.get("id"):
                    cues.append((len(beats), ("end-sticker", attr["id"])))
    return beats, cues, shapes


def align(source, target):
    left, a, ls = source
    right, b, rs = target

    def same_structure(x, y, *, allow_bad_menu=False):
        return len(x) == len(y) and all(
            i.kind == j.kind and i.branch == j.branch
            and (len(i.parts) == len(j.parts) or allow_bad_menu and i.kind == "decision")
            for i, j in zip(x, y))

    if ls == rs and same_structure(left, right):
        return "exact", list(zip(left, right))
    # Bound a run by matching non-dialogue cues. Never stretch a translation
    # over a missing line or match arbitrary sequences of [name] commands.
    matcher = SequenceMatcher(None, [x[1] for x in a], [x[1] for x in b], autojunk=False)
    anchors = [(0, 0)]
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            anchors.append((a[block.a + offset][0], b[block.b + offset][0]))
    anchors.append((len(left), len(right)))
    pairs = []
    for (i, j), (ii, jj) in zip(anchors, anchors[1:]):
        x, y = left[i:ii], right[j:jj]
        if not x or not same_structure(x, y, allow_bad_menu=True):
            continue
        # The speaker transition pattern must agree even if the names differ.
        if len(set((s.speaker, t.speaker) for s, t in zip(x, y))) != len({s.speaker for s in x}):
            continue
        if len({s.speaker for s in x}) != len({t.speaker for t in y}):
            continue
        # A literal semicolon inside an option must not discard the dialogue
        # around it. Never realign the individual choices by index in that case.
        pairs.extend((s, t) for s, t in zip(x, y) if len(s.parts) == len(t.parts))
    return "anchored", pairs


def accept(source: str, target: str) -> bool:
    if not source or not target or max(len(source), len(target)) > 4096:
        return False
    if SEP in source + target or "\0" in source + target:
        return False
    if re.search(r"[{}]", (source + target).replace(NICK, "")):
        return False
    # CN sometimes says just 博士 where EN includes the player's name.
    if NICK in target and NICK not in source:
        return False
    if contains_han(target) or re.fullmatch(r"[\s…？！。，、—～·“”「」（）!?~.]+", target):
        return True
    # The CN script also uses Latin names, quoted foreign words and numerals.
    return source != target and (NICK in target or re.search(r"[…。？！—，“”]", target) is not None)


def put(rules, scope, src, dst):
    group = rules.setdefault(scope, {})
    if group.setdefault(src, dst) != dst:
        group[src] = ""


def collect_context(roots: tuple[Path, Path], text_root: Path, rules: dict, previous=None) -> dict:
    files = [relative_files(r / "gamedata/story", "*.txt") for r in roots]
    common = sorted(k for k in files[0].keys() & files[1].keys()
                    if not k.startswith("[uc]info/") and "report" not in Path(k).name.casefold())
    if not common:
        return {}
    base = {}
    for path in sorted(text_root.glob("*.txt")):
        with path.open(encoding="utf-8-sig") as stream:
            for line in stream:
                if line.startswith("//"):
                    continue
                parsed = decode_translation_line(line.rstrip("\r\n"))
                if parsed:
                    base.setdefault(*parsed)

    stats = Counter()
    missing_main = set()
    occurrences = defaultdict(list)
    aliases = {}
    anchors = {}
    for file in common:
        chapter = file[:-4]
        for alias in (chapter, chapter.rsplit("/", 1)[-1]):
            if aliases.setdefault(alias, chapter) != chapter:
                aliases[alias] = ""
        left, right = (parse_script(table[file].read_text(encoding="utf-8-sig")) for table in files)
        mode, pairs = align(left, right)
        # Learn whether this client counts source lines from 0 or 1 using
        # a few independent early lines, before interpreting adjacent repeats.
        samples = [(key(s.parts[0]), str(s.line)) for s in left[0]
                   if s.kind in {"name", "plain", "multiline"} and "{" not in s.parts[0]]
        seen = Counter(src for src, _ in samples)
        anchors[chapter] = [(src, number) for src, number in samples if 6 <= len(src) <= 300 and seen[src] == 1][:6]
        stats[mode + "_files"] += 1
        stats["unpaired_beats"] += len(left[0]) - len(pairs)
        if mode == "anchored" and pairs:
            stats["recovered_files"] += 1
        for s, t in pairs:
            decision = s.kind == "decision"
            if s.speaker and t.speaker and accept(s.speaker, t.speaker):
                occurrences["speaker", key(s.speaker)].append((chapter, s.line, t.speaker))
            if decision and len(s.parts) > 1:
                if (all(accept(key(x), y) or x == y for x, y in zip(s.parts, t.parts))
                        and max(sum(map(len, p)) for p in (s.parts, t.parts)) < 8100):
                    group = SEP.join(key(x) for x in s.parts)
                    put(rules, "avg.group", group, SEP.join(t.parts))
                    stats["groups"] += 1
            for src, dst in zip(s.parts, t.parts):
                source = key(src)
                if s.kind == "sticker" and (bar := re.search(r"(\s*■(?:\s*■)*)$", src)) and "■" not in dst:
                    dst += bar[1]
                if not accept(source, dst):
                    continue
                role = "choice" if decision else "line"
                occurrences[role, source].append((chapter, s.line, dst))
                stats[role + "s"] += 1
                if source not in base:
                    stats["missing_flat"] += 1
                    if chapter.startswith("obt/main/"):
                        stats["missing_main"] += 1
                        if role == "line":
                            missing_main.add(source)
                if mode == "anchored":
                    stats["recovered_segments"] += 1

    stats["distinct_main_lines_absent_from_flat"] = len(missing_main)
    for (role, source), rows in occurrences.items():
        scope = "avg." + role
        targets = {value for _, _, value in rows}
        if NICK in source:
            for chapter, number, value in rows:
                put(rules, scope + ":" + chapter, source, value)
                put(rules, scope + ":" + chapter + ":at", str(number) + SEP + source, value)
                if anchors[chapter]:
                    rules["avg.anchor:" + chapter] = dict(anchors[chapter])
        if len(targets) == 1:
            target = rows[0][2]
            # An identical JP/CN cue is also authoritative. Keep it ahead of
            # unrelated UI hits (e.g. shared Han words and stage directions).
            if role != "line" or NICK in source or base.get(source) != target:
                put(rules, scope, source, target)
            continue
        stats["collisions"] += 1
        # Block source-only guesses, including biased majority-vote matches.
        put(rules, scope, source, "")
        per_chapter = defaultdict(list)
        for chapter, number, value in rows:
            per_chapter[chapter].append((number, value))
        for chapter, matches in per_chapter.items():
            local = scope + ":" + chapter
            for number, value in matches:
                put(rules, local, source, value)
            if rules[local][source]:
                stats["resolved_by_chapter"] += 1
            else:
                if anchors[chapter]:
                    rules["avg.anchor:" + chapter] = dict(anchors[chapter])
                for number, value in matches:
                    put(rules, local + ":at", str(number) + SEP + source, value)
                    stats["position_candidates"] += 1
    review = roots[0] / "gamedata/excel/story_review_table.json"
    if review.is_file():
        for group in read_json(review).values():
            for row in group.get("infoUnlockDatas") or []:
                chapter = (row.get("storyTxt") or "").lower()
                alias = (row.get("storyId") or "").lower()
                if chapter in aliases and alias and aliases.setdefault(alias, chapter) != chapter:
                    aliases[alias] = ""
    if aliases:
        rules["avg.alias"] = aliases
    # A new unambiguous line can move back to the flat file. Do not let
    # retain() reintroduce an older override, line number or collision marker.
    for scope, group in (previous or {}).items():
        if scope.startswith("avg.anchor:") and scope[11:] in aliases:
            group.clear()
        if not scope.startswith(("avg.line", "avg.choice", "avg.speaker")):
            continue
        role, _, chapter = scope[4:].partition(":")
        if chapter and chapter.removesuffix(":at") not in aliases:
            continue
        for src in list(group):
            if (role, src.split(SEP, 1)[-1]) in occurrences:
                del group[src]
    return dict(stats)
