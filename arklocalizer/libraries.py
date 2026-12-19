"""User-selected, region-specific runtime libraries with persistent identities."""
from __future__ import annotations

import json
import os
import re
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from . import WORDLIBRARY_VERSION
from .interop import PROFILE
from .util import sha256_file, write_json
from .page_catalog import PAGE_PATH, MAX_BYTES, validate_catalog

MANIFEST = "ARKLOCALIZER_MANIFEST.json"
METADATA = "WORDLIBRARY.json"
TRANSLATIONS = "BepInEx/Translation/"
REPOSITORY = "2845086683/ArknightsLocalizationToolkit"
PACK_FILES = ("10_i18n.txt", "15_format_regex.txt", "20_tables.txt", "30_story.txt")


def library_root(project: Path) -> Path:
    return project / "runtime"


def official_relative(locale: str) -> str:
    return f"runtime/{locale}-zh-offline-final"


def v3_relative(locale: str) -> str:
    return f"wordlibraries/v3/{locale}"


def v3_marker() -> dict:
    return {"schema": 3, "version": WORDLIBRARY_VERSION}


def validate_feed(manifest: dict, locale: str) -> None:
    """A v3 Git feed contains data only. Runtime manifests have additional files."""
    if (manifest.get("source_locale") != locale or manifest.get("interop_profile") != PROFILE
            or manifest.get("wordlibrary", {}).get("schema") != 3
            or not re.fullmatch(r"preview|\d+\.\d+\.\d+", str(manifest["wordlibrary"].get("version", "")))):
        raise ValueError("页面词库区服、版本或运行环境不匹配")
    expected = {f"{TRANSLATIONS}zh/Text/{name}" for name in PACK_FILES} | {PAGE_PATH}
    entries = word_entries(manifest)
    if (len(entries) != len(expected) or len(manifest["files"]) != len(expected)
            or {f["path"] for f in entries} != expected
            or any(not 0 < f["bytes"] < 100 * 1024**2 or not re.fullmatch(r"[0-9a-f]{64}", f["sha256"])
                   for f in entries)):
        raise ValueError("页面词库须包含四份通用词典及完整页面数据")
    if not all(manifest.get("page_catalog", {}).get(key) for key in ("events", "gameplay", "id_scopes")):
        raise ValueError("页面词库缺少活动、玩法或文本 ID 数据")


def official_id(locale: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"https://github.com/{REPOSITORY}/libraries/{locale}"))


def relative_path(relative: str) -> PurePosixPath:
    value = PurePosixPath(relative)
    if not relative or "\\" in relative or ":" in relative or value.is_absolute() or any(p in {".", ".."} or p.endswith((".", " ")) for p in value.parts):
        raise ValueError(f"不安全的文件路径：{relative}")
    if not value.parts: raise ValueError(f"无效的文件路径：{relative}")
    return value


def safe_child(root: Path, relative: str) -> Path:
    value = relative_path(relative)
    target = (root / Path(*value.parts)).resolve()
    if not target.is_relative_to(root.resolve()) or target == root.resolve():
        raise ValueError(f"文件超出目标目录：{relative}")
    return target


def read_manifest(path: Path) -> dict:
    data = json.loads((path / MANIFEST).read_text(encoding="utf-8-sig"))
    if data.get("source_locale") not in {"en", "jp"} or not isinstance(data.get("files"), list):
        raise ValueError(f"词库清单无效：{path}")
    seen = set()
    for entry in data["files"]:
        key = str(entry["path"])
        safe_child(path, key)
        if key.casefold() in seen:
            raise ValueError(f"清单包含重复路径：{key}")
        seen.add(key.casefold())
    return data


@dataclass(frozen=True)
class Library:
    id: str
    name: str
    locale: str
    path: Path
    repository: str = ""
    remote_path: str = ""
    commit: str = ""

    @property
    def label(self) -> str:
        return f"{self.name} · {self.locale.upper()} · {self.id[:8]}"


def identify(path: Path) -> Library:
    manifest = read_manifest(path)
    meta_path = path / METADATA
    if not meta_path.exists():
        write_json(meta_path, {"schema": 1, "id": str(uuid.uuid4()), "name": path.name, "locale": manifest["source_locale"]})
    meta = json.loads(meta_path.read_text(encoding="utf-8-sig"))
    identifier = str(uuid.UUID(meta["id"]))
    if meta.get("locale") != manifest["source_locale"]:
        raise ValueError(f"词库区服与清单不一致：{path}")
    return Library(identifier, str(meta["name"]), meta["locale"], path.resolve(),
                   str(meta.get("repository", "")), str(meta.get("remote_path", "")), str(meta.get("commit", "")))


def discover(project: Path, locale: str | None = None) -> list[Library]:
    result = []
    seen = set()
    for path in sorted(library_root(project).glob(f"*/{MANIFEST}")):
        if path.parent.name.startswith("."):
            continue
        library = identify(path.parent)
        if library.id in seen:
            raise ValueError(f"发现重复词库 ID {library.id}，请移走重复副本：{library.path}")
        seen.add(library.id)
        if locale is None or library.locale == locale:
            result.append(library)
    return result


def verify(path: Path) -> dict:
    manifest = read_manifest(path)
    for entry in manifest["files"]:
        item = safe_child(path, entry["path"])
        if not item.is_file() or item.stat().st_size != entry["bytes"] or sha256_file(item) != entry["sha256"]:
            raise ValueError(f"词库文件校验失败：{entry['path']}")
    if any(entry["path"] == PAGE_PATH for entry in manifest["files"]):
        validate_catalog(path / PAGE_PATH, manifest["source_locale"])
    return manifest


def import_library(project: Path, source: Path, *, official: bool = False) -> Library:
    manifest = verify(source)
    locale = manifest["source_locale"]
    if source.resolve().parent == library_root(project).resolve():
        return identify(source)
    identifier = official_id(locale) if official else str(uuid.uuid4())
    name = f"官方中文词库（{'美服' if locale == 'en' else '日服'}）" if official else source.name
    metadata = {"schema": 1, "id": identifier, "name": name, "locale": locale}
    if official:
        metadata.update(repository=REPOSITORY, remote_path=official_relative(locale))
        if manifest.get("wordlibrary", {}).get("schema") == 3:
            metadata.update(remote_path=v3_relative(locale), version=manifest["wordlibrary"]["version"])
    elif (source / METADATA).exists():
        metadata = json.loads((source / METADATA).read_text(encoding="utf-8-sig"))
        identifier = str(uuid.UUID(metadata["id"]))
    if any(item.id == identifier for item in discover(project)):
        raise ValueError("此词库 ID 已存在，无需重复导入")
    destination = library_root(project) / (f"{locale}-zh-offline-final" if official else identifier)
    if destination.exists(): raise FileExistsError(destination)
    temporary = destination.with_name(".import-" + uuid.uuid4().hex)
    temporary.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copytree(source, temporary)
        write_json(temporary / METADATA, metadata)
        identify(temporary)
        os.replace(temporary, destination)
    finally:
        if temporary.exists(): shutil.rmtree(temporary)
    return identify(destination)


def migrate_legacy(project: Path, config=None) -> list[Library]:
    from .library_migration import migrate
    return migrate(project, config)


def translation_entries(manifest: dict) -> list[dict]:
    entries = [entry for entry in manifest["files"] if entry["path"].startswith(TRANSLATIONS)]
    if not entries or any(not entry["path"].endswith(".txt") for entry in entries):
        raise ValueError("远程词库没有有效的文本词典")
    return entries


def word_entries(manifest: dict) -> list[dict]:
    # A dictionary update never supplies assemblies, configuration or arbitrary
    # paths under ArkLocalizer. The optional layer has one fixed data path.
    pages = [entry for entry in manifest["files"] if entry["path"] == PAGE_PATH]
    if len(pages) > 1 or (pages and not 0 < pages[0]["bytes"] <= MAX_BYTES):
        raise ValueError("无效的页面词库清单")
    return translation_entries(manifest) + pages
