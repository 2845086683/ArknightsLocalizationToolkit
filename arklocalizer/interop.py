"""Prepare a private Cpp2IL input for the Windows v29 type layout."""
from __future__ import annotations

import configparser
import hashlib
import os
import struct
import tempfile
from pathlib import Path

from .util import PROJECT_ROOT, is_within, read_json, sha256_file, write_json

SOURCE = "Arknights_Data/il2cpp_data/Metadata/global-metadata.dat"
DEST = "BepInEx/interop-input/meta-v29.dat"
PROFILE = "unity-v29-ark-1"
CORE = "BepInEx/core/BepInEx.Core.dll"
CONFIG = "BepInEx/config/BepInEx.cfg"
# The v2 archive is labelled pre.2, its actual Core DLL reports be.697.
LEGACY_CORE_SHA256 = "25098c1d5d71341c0dc07184a06ce3a43f8c2398249741e31cdd7946d1ab27f2"
OLD_RUNTIME = "检测到旧版 BepInEx be.697"
REPAIR_HINT = "请选择对应区服的 v3 页面词库，点击「安装 / 修复并启动」。"
UNITY_LIBS = "BepInEx/unity-libs/2021.3.39.zip"
UNITY_ZIP = PROJECT_ROOT / "tools/runtime/unity-libs" / Path(UNITY_LIBS).name
UNITY_SHA256 = "241633520b0aa252215efca4eced19e3f3c43aaaa083a32f801a65da0461cbb0"


def _metadata_configured(root: Path) -> bool:
    parser = configparser.ConfigParser(interpolation=None, empty_lines_in_values=False)
    try:
        parser.read_string((root / CONFIG).read_text(encoding="utf-8-sig"))
        return parser.get("IL2CPP", "GlobalMetadataPath", fallback="").replace("\\", "/") == DEST
    except (OSError, UnicodeError, configparser.Error):
        return False


def check_stage(stage: Path, manifest: dict) -> None:
    """Never reinstall the frozen v2 loader from an old library or a source checkout."""
    files = {Path(f["path"]).as_posix().casefold(): f for f in manifest["files"]}
    core = files.get(CORE.casefold())
    if not core:
        if manifest.get("wordlibrary", {}).get("schema") == 3:
            raise ValueError("词库缺少启动组件，请解压完整 Release 附件后安装。")
        return
    if core["sha256"] == LEGACY_CORE_SHA256 or manifest.get("interop_profile") != PROFILE:
        raise ValueError("所选词库包含旧版运行时，无法用于当前客户端。" + REPAIR_HINT
                         + "如无可选词库，请完整解压 Release 附件，勿使用 Source code。")
    if CONFIG.casefold() not in files or not _metadata_configured(stage):
        raise ValueError("所选词库的互操作配置不完整，请重新解压完整发布包。")


def startup_issue(game: Path, install: dict | None) -> str:
    """Check the active loader, independently of the selected pack and past log files."""
    core = game / CORE
    if not install:
        if (game / "winhttp.dll").is_file() and core.is_file() and sha256_file(core) == LEGACY_CORE_SHA256:
            return OLD_RUNTIME
        return ""
    staged = install.get("staging_manifest", {})
    tracked = {f["path"].casefold(): f for f in install.get("files", [])}
    expected = tracked.get(CORE.casefold())
    if not expected and not core.is_file():
        return ""
    actual = sha256_file(core) if core.is_file() else None
    if actual == LEGACY_CORE_SHA256:
        return OLD_RUNTIME
    if not expected or actual != expected.get("sha256"):
        return "游戏目录的 BepInEx 核心文件缺失或已更改"
    if staged.get("interop_profile") != PROFILE:
        return "游戏目录仍使用旧版汉化运行时"
    if not _metadata_configured(game):
        return "游戏目录未启用兼容元数据"
    row = tracked.get(DEST.casefold())
    path = game / DEST
    if (not row or not row.get("source_sha256") or not path.is_file()
            or path.is_symlink() or not is_within(path.resolve(), game.resolve())
            or sha256_file(path) != row.get("sha256")):
        return "兼容元数据缺失或已更改"
    return ""


def unity_libraries() -> bytes:
    """BE 793 selects the cache by Unity major.minor.build, before HTTP."""
    data = UNITY_ZIP.read_bytes()
    if hashlib.sha256(data).hexdigest() != UNITY_SHA256:
        raise ValueError("内置 Unity 基础库校验失败，请重新解压完整发布包")
    return data


def invalidate_owned_cache(game: Path, install: dict) -> None:
    # GameAssembly is part of BepInEx's cache key, the metadata input isn't.
    marker = game / "BepInEx/interop/assembly-hash.txt"
    if (install.get("managed_roots", {}).get("BepInEx", {}).get("existed_before") is False
            and is_within(marker.resolve(), game.resolve()) and not marker.is_symlink()):
        marker.unlink(missing_ok=True)


def normalize_metadata(raw: bytes) -> bytes:
    """Leave every other table at its original offset. Never write to the client."""
    if len(raw) < 176:
        raise ValueError("客户端元数据不完整")
    h = struct.unpack_from("<44I", raw)
    if h[0] != 0xFAB11BAF:
        raise ValueError("无法识别的 IL2CPP 文件头")
    if h[1] != 29:
        # Only the observed v29 layout needs adaptation. Let the installed
        # Cpp2IL version decide whether it supports other Unity formats.
        return raw
    start, size, images, image_size = h[40:44]
    if (start < 176 or images < start + size or not image_size or image_size % 40
            or images + image_size > len(raw)):
        raise ValueError("IL2CPP 类型表边界错误")
    count = sum(struct.unpack_from("<I", raw, p + 12)[0] for p in range(images, images + image_size, 40))
    if not count or size not in (88 * count, 92 * count):
        raise ValueError("IL2CPP 类型记录长度与程序集清单不一致")
    width = size // count
    # The extra 32-bit field precedes the eight ushort member counts.
    # Check all member totals, not just divisibility by the record size.
    totals = [0] * 8
    result = bytearray(raw)
    for index in range(count):
        pos = start + index * width
        if raw[pos + width - 1] != 2:
            raise ValueError("无效的 IL2CPP 类型标记")
        for k, value in enumerate(struct.unpack_from("<8H", raw, pos + width - 24)):
            totals[k] += value
        if width == 92:
            dest = start + index * 88
            result[dest:dest + 88] = raw[pos:pos + 64] + raw[pos + 68:pos + 92]
    tables = [(13, 32), (11, 20), (25, 12), (9, 24), (33, 4), (37, 4), (35, 4), (39, 8)]
    if any(total * stride != h[key] for total, (key, stride) in zip(totals, tables)):
        raise ValueError("IL2CPP 成员计数不匹配，已停止生成兼容副本")
    if width == 88:
        return raw
    struct.pack_into("<I", result, 164, count * 88)
    result[start + count * 88:start + size] = bytes(count * 4)
    return bytes(result)


def prepare_input(game: Path) -> tuple[bytes, str]:
    raw = (game / SOURCE).read_bytes()
    return normalize_metadata(raw), hashlib.sha256(raw).hexdigest()


def refresh_input(game: Path) -> bool:
    """Refresh the toolkit-owned Cpp2IL input independently of all word files."""
    path = game / "ArknightsLocalizationToolkit.install.json"
    if not path.is_file():
        return False
    install = read_json(path)
    if install.get("staging_manifest", {}).get("interop_profile") != PROFILE:
        return False
    row = next((item for item in install["files"] if item["path"] == DEST), None)
    if not row or row.get("source_sha256") == sha256_file(game / SOURCE):
        return False
    dest = game / DEST
    if (not dest.is_file() or dest.is_symlink() or not is_within(dest.resolve(), game.resolve())
            or sha256_file(dest) != row["sha256"]):
        raise ValueError("互操作缓存已被更改，请使用安装 / 修复功能")
    data, digest = prepare_input(game)
    with tempfile.NamedTemporaryFile(delete=False, dir=dest.parent) as temp:
        staged = Path(temp.name)
        temp.write(data)
    try:
        invalidate_owned_cache(game, install)
        os.replace(staged, dest)
        row.update(source_sha256=digest, sha256=hashlib.sha256(data).hexdigest())
        write_json(path, install)
    finally:
        staged.unlink(missing_ok=True)
    return True
