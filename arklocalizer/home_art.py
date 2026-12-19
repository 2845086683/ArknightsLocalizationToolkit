"""Optional home and permanent mode sprites from pinned resource snapshots."""
from __future__ import annotations

import base64
import hashlib
import struct
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

from .util import read_json


ASSET_ROOT = "assets/dyn/arts/ui/hometheme/"
INDEX = Path(__file__).with_name("home_buttons.json")
MAX_PNG = 512 * 1024


def valid_png(data, blob):
    if not (32 < len(data) <= MAX_PNG and data.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR")):
        return False
    width, height = struct.unpack(">II", data[16:24])
    return (0 < width <= 2048 and 0 < height <= 1024
            and hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() == blob)


def build_art(locale: str, themes: set[str], cache: Path, old: dict) -> dict:
    if locale not in {"en", "jp"}:
        return {}
    if not INDEX.is_file():
        return old
    manifest = read_json(INDEX)
    previous = old.get("buttons", {})
    buttons = dict(previous)
    unavailable = Event()

    def load(entry):
        if len(entry) == 6:
            scope, path, width, height, source_blob, blob = entry
            key = "mode/" + scope + "/" + Path(path).stem
        else:
            relative, width, height, source_blob, blob = entry
            theme = relative.split("/", 1)[0].removeprefix("[uc]")
            if theme not in themes:
                return None
            key = theme + "/" + Path(relative).stem
            path = ASSET_ROOT + relative
        record = previous.get(key, {})
        data = b""
        if record.get("cn") == blob:
            try:
                data = base64.b64decode(record["png"], validate=True)
            except (KeyError, ValueError, TypeError):
                pass
        file = cache / "home-buttons" / (blob + ".png")
        if not valid_png(data, blob):
            for candidate in (file, cache / "sample-cn" / path):
                if candidate.is_file() and candidate.stat().st_size <= MAX_PNG:
                    data = candidate.read_bytes()
                    if valid_png(data, blob):
                        break
        if not valid_png(data, blob):
            if unavailable.is_set():
                return None
            url = ("https://raw.githubusercontent.com/ArknightsAssets/ArknightsAssets2/"
                   + manifest["cn"] + "/" + urllib.parse.quote(path))
            try:
                with urllib.request.urlopen(url, timeout=12) as response:
                    data = response.read(MAX_PNG + 1)
            except OSError:
                unavailable.set()
                return None
            if not valid_png(data, blob):
                return None
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
        return key, {"w": width, "h": height, "en": source_blob, "cn": blob,
                     "png": base64.b64encode(data).decode("ascii")}

    with ThreadPoolExecutor(max_workers=6) as pool:
        for result in pool.map(load, manifest["files"] + manifest.get("modes", [])):
            if result:
                buttons[result[0]] = result[1]
    if not buttons:
        return {}
    return {"en": manifest["en"], "cn": manifest["cn"], "buttons": buttons,
            "routes": {**old.get("routes", {}), **manifest.get("routes", {})},
            "progress": {**old.get("progress", {}), **manifest.get("progress", {})}}
