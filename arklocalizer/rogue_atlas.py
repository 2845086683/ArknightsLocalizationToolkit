"""Index CN UIAtlasObject subimages for Integrated Strategies from versioned resource data."""
from __future__ import annotations

import base64
import hashlib
import io
import re
import struct
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from .home_art import MAX_PNG
from .util import read_json


BUNDLE = re.compile(r"(?:ui/archivedynamiccomponent/\[uc\]archive_rogue_\d+|"
                    r"arts/ui/actarchiveskin/\[uc\]rogue_\d+|refs/rglktp_rogue_\d+(?:add)?|"
                    r"refs/rogue_cmnart\d+|ui/\[uc\]roguelikeentry|"
                    r"ui/rglktopic/rogue_\d+_update)\.[a-f0-9]{6}\.ab")
LABEL = re.compile(
    r"(?:^|_)(?:title|txt\d*|text|name|names|logo|label|hint|word|summary|result|confirm|"
    r"complete|completed|ending|upgrade|upgraded|overview|challengegroup|enter|failed)(?:_|$)"
    r"|^(?:ro\d*_ending_|(?:img_|relic_|buff_)group_(?:\d+|effect|location|suffix)|text_level_|"
    r"btn_(?:active|after_active|banned|skip|start|leave|confirm|confrim|certain|cancel|"
    r"refresh|purchase|get_all|switch_buy|switch_recycle|batch_recycle|detail|back$)|"
    r"ready_to|lab_(?:chars|items)_|sacrifice_btn_|record_lock|img_(?:speaker|end$|got|type_(?:copper|relic))|"
    r"img_(?:challenge_book|challenge_exp|node_progress|token_bkg|item_(?:sold|unaffordable)|"
    r"freeze_copper_selected|deco_locked|content_deco)|tip_click|image_fail|(?:dc_)?token_all|bg_token_count)")
ENTRY = {"rogue_1_common_mode", "rogue_2_atlas", "rogue_3_topic_entry_atlas",
         "rl01_entry_item", "rogue_3_entry", "rogue_4_entry_atlas"}
STANDALONE = re.compile(r"(?:endbook_card_rogue_\d+_\w+_title|rogue_\d+_wrath_\d+_name|"
                        r"rogue\d+_(?:blank|fight|resource|unsound|treasure)_icon|"
                        r"title_(?:luck|gild)|(?:pic|chat|avg|music|trap)_title)")


def selected(atlas, name):
    # Several plates have their captions baked directly into the background.
    if name in {"img_node_progress_bkg", "img_token_bkg", "record_requirement", "recruit_btn_tex",
                "goto_btn", "expedition_btn", "enter_btn_bg", "btn_back"}:
        return True
    if atlas == "sprite_roguelike_entry":
        return name.startswith(("img_btn_", "img_const_text_"))
    if name.endswith(("_shadow", "_mask", "_softmask", "_bkg", "_back", "_glow")):
        return False
    if name.endswith("_bg") and name != "btn_copper_icon_bg":
        return False
    if atlas in ENTRY:
        return name.startswith(("btn_", "img_")) or name in {
            "give_up_btn", "battlepass", "start_time_info", "wait_for_active", "title_back", "title_main"}
    if atlas == "atlas":  # Shared generic name. Lookup must also match the GUID.
        return name in {"title", "sign", "relic", "pic", "endbook", "record", "music", "desc",
                        "btn_game_new", "btn_game_continue", "btn_game_lock", "archive", "bank",
                        "month_task", "give_up", "outer_buff", "medal", "battlepass", "challenge",
                        "title_upper", "title_lift_left", "title_lift_right", "node_upgrade",
                        "node_upgrade_complete", "count_down", "arch_inner"}
    if atlas == "rogue_5_archive_entry":
        return bool(re.fullmatch(r"btn_\w+_(?:active|lock|logo)|btn_copper_icon_bg|title(?:_\w*text)?|stamp", name))
    return bool(LABEL.search(name))


def atlas_rows(env):
    """Read the name, sprite GUID, atlas page and bottom-left rect of a UIAtlasObject."""
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        data = obj.get_raw_data()
        if len(data) < 80 or any(data[:12]):
            continue
        n = struct.unpack_from("<I", data, 28)[0]
        title = data[32:32+n]
        offset = 32 + ((n + 3) & ~3)
        if n > 110 or not re.fullmatch(rb"[a-zA-Z0-9_]+", title) or offset + 4 > len(data):
            continue
        count = struct.unpack_from("<I", data, offset)[0]
        offset += 4
        if not 0 < count < 1800:
            continue
        for _ in range(count):
            if offset + 4 > len(data):
                break
            size = struct.unpack_from("<I", data, offset)[0]
            name = data[offset+4:offset+4+size]
            offset += 4 + ((size + 3) & ~3)
            if size > 256 or offset + 60 > len(data) or not re.fullmatch(rb"[\w. -]+", name):
                break
            guid = data[offset+4:offset+36]
            if not re.fullmatch(rb"[a-f0-9]{32}", guid):
                break
            values = struct.unpack_from("<6i", data, offset + 36)
            offset += 60
            yield title.decode(), name.decode(), guid.decode(), *values


def bundle_data(row, version, folder):
    name, size, digest = row["name"], row["abSize"], row["md5"]
    if not 0 < size <= 64 * 1024 * 1024 or not 0 < row["totalSize"] <= 64 * 1024 * 1024:
        raise ValueError("Invalid bundle size")
    filename = re.sub(r"\.[a-f0-9]{6}\.ab$", ".ab", name.replace("/", "_"))
    path = folder / filename
    if path.is_file() and path.stat().st_size == size:
        data = path.read_bytes()
        if hashlib.md5(data).hexdigest() == digest:
            return data
    key = name.replace("/", "_")[:-3] + ".dat"
    url = "https://ak.hycdn.cn/assetbundle/official/Android/assets/" + version + "/" + urllib.parse.quote(key)
    for attempt in range(2):
        try:
            with urllib.request.urlopen(url, timeout=20) as response:
                raw = response.read(row["totalSize"] + 1)
            if len(raw) != row["totalSize"]:
                raise OSError("Incomplete download")
            break
        except OSError:
            if attempt:
                raise
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if archive.getinfo(name).file_size != size:
            raise ValueError("Unexpected bundle length")
        data = archive.read(name)
    if len(data) != size or hashlib.md5(data).hexdigest() != digest:
        raise ValueError("Incorrect resource hash")
    folder.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data


def encode(image):
    w, h = image.size
    if not (0 < w <= 2048 and 0 < h <= 1024):
        return None
    stream = io.BytesIO()
    image.save(stream, "PNG")
    data = stream.getvalue()
    if len(data) <= MAX_PNG:
        return {"w": w, "h": h, "png": base64.b64encode(data).decode("ascii")}


def extract(data, topic, archive, selector=selected):
    from . import extractor  # Register the game's Unity bundle compression format.
    import UnityPy
    from PIL import Image

    env = UnityPy.load(data)
    textures = {o.peek_name(): o for o in env.objects if o.type.name == "Texture2D"}
    pages, rows, sprites = {}, {}, {}
    for atlas, name, guid, page, x, y, w, h, rotated in atlas_rows(env):
        if not selector(atlas, name) or min(x, y, page) < 0 or min(w, h) < 1 or rotated not in (0, 1):
            continue
        key = f"{atlas}#{page}"
        if key not in textures:
            continue
        if key not in pages:
            sheet = textures[key].read().image.convert("RGBA")
            if key + "a" in textures:
                sheet.putalpha(textures[key + "a"].read().image.getchannel("R"))
            pages[key] = sheet
        sheet = pages[key]
        if x + w > sheet.width or y + h > sheet.height:
            continue
        # Unity stores bottom-left coordinates and packs rotated subimages counterclockwise.
        image = sheet.crop((x, sheet.height - y - h, x + w, sheet.height - y))
        if rotated:
            image = image.transpose(Image.Transpose.ROTATE_270)
        if record := encode(image):
            rows[atlas + "/" + guid] = dict(record, name=name, topic=topic, archive=archive)
    if archive:
        for obj in env.objects:
            if obj.type.name != "Sprite" or not STANDALONE.fullmatch(obj.peek_name() or ""):
                continue
            if record := encode(obj.read().image):
                sprites["mode/rl" + topic + "/" + obj.peek_name()] = dict(record, archive=True)
    return rows, sprites


def add_rogue_art(data: Path, cache: Path, art: dict, old: dict) -> dict:
    path = data / "cn/hot_update_list.json"
    prior = {k: v for k, v in old.get("atlas", {}).items() if v.get("topic") != "crisis"}
    if not path.is_file():
        if prior:
            art["atlas"] = prior
        return {}
    metadata = read_json(path)
    version = metadata.get("versionId", "")
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}", version):
        if prior:
            art["atlas"] = prior
        return {}
    rows = {}
    loaded_names = set()
    missing, total, loaded = [], 0, 0
    for row in metadata.get("abInfos", []):
        name = row.get("name", "")
        if not BUNDLE.fullmatch(name):
            continue
        total += 1
        number = re.search(r"rogue_(\d+)", name)
        topic = number[1] if number else "common"
        try:
            raw = bundle_data(row, version, cache / "cn-rogue-atlas")
            images, sprites = extract(raw, topic, "archive" in name)
            bundle = name.rsplit(".", 2)[0]
            for image in images.values():
                image["bundle"] = bundle
            if images:
                loaded_names.add(bundle)
            rows.update(images)
            if sprites:
                art.setdefault("buttons", {}).update(sprites)
            loaded += 1
        except Exception as error:
            # Older resource snapshots can disappear from the CDN. Retain
            # previously verified subimages and report the missing bundle.
            missing.append(name)
            print(f"Rogue UI bundle unavailable: {name} ({type(error).__name__}: {error})")
    for key, image in prior.items():
        if image.get("bundle") not in loaded_names:
            rows.setdefault(key, image)
    if rows:
        art["atlas"] = rows
    counts = {}
    for record in rows.values():
        kind = "archive" if record["archive"] else "mode"
        count = counts.setdefault(record["topic"], {"archive": 0, "mode": 0})
        count[kind] += 1
    return {"bundles": total, "loaded": loaded, "missing": missing, "topics": counts, "sprites": len(rows)}


def add_event_art(data: Path, cache: Path, art: dict, old: dict) -> dict:
    """Stage difficulty ribbon and CC captions use two different Unity image paths."""
    path = data / "cn/hot_update_list.json"
    metadata = read_json(path) if path.is_file() else {}
    version = metadata.get("versionId", "")
    key = "mode/stage/btn_dangerrate"
    ribbon = old.get("buttons", {}).get(key)
    captions = {k: v for k, v in old.get("atlas", {}).items() if v.get("topic") == "crisis"}
    failed = []
    if re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}", version):
        for row in metadata.get("abInfos", []):
            name = row.get("name", "")
            if not re.fullmatch(r"ui/(?:stage/dynres/preview/preview_normal_part|\[uc\]crisisv2)\.[a-f0-9]{6}\.ab", name):
                continue
            try:
                raw = bundle_data(row, version, cache / "cn-stage")
                if name.startswith("ui/stage/"):
                    from . import extractor  # Register game compression.
                    import UnityPy
                    sprites = [o for o in UnityPy.load(raw).objects if o.type.name == "Sprite"
                               and o.peek_name() == "btn_dangerrate"]
                    if len(sprites) != 1 or not (record := encode(sprites[0].read().image)):
                        raise ValueError("Missing stage recommendation sprite")
                    ribbon = record
                else:
                    allowed = {("map_atlas", "caption_rewards"),
                               ("crisis_v2_battle_finish_atlas", "text_new_record_big"),
                               ("crisis_v2_battle_finish_atlas", "text_new_record_small")}
                    rows, _ = extract(raw, "crisis", False, lambda atlas, n: (atlas, n) in allowed)
                    # Even the CN map uses an English decorative caption. Use
                    # the toolkit's text label in the original image bounds.
                    for image in rows.values():
                        if image["name"] == "caption_rewards":
                            label = Path(__file__).with_name("event_reward.png").read_bytes()
                            w, h = struct.unpack(">II", label[16:24])
                            image.update(w=w, h=h, png=base64.b64encode(label).decode("ascii"))
                    captions.update(rows)
                    if len(rows) < len(allowed):
                        failed.append(name)
            except Exception as error:
                failed.append(name)
                print(f"Event captions unavailable: {name} ({type(error).__name__}: {error})")
    if ribbon:
        art.setdefault("buttons", {})[key] = ribbon
    if captions:
        art.setdefault("atlas", {}).update(captions)
    return {"stage_ribbon": bool(ribbon), "crisis_captions": len(captions), "missing": failed}
