"""Assemble and test a local Windows release. Never edits a runtime or pushes to Git."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from arklocalizer import LAUNCHER_VERSION, WORDLIBRARY_VERSION, __version__
from arklocalizer.interop import check_stage
from arklocalizer.libraries import (MANIFEST, METADATA, REPOSITORY, official_id, official_relative,
                                    v3_marker, v3_relative, validate_feed, verify, word_entries)
from arklocalizer.updates import EXE_NAME, extract_release, stage_release_runtimes, version_key
from arklocalizer.util import read_json, sha256_file

PRODUCT = "ArknightsLocalizationToolkit"
REGIONS = {"en": "美服", "jp": "日服"}
FILES = (EXE_NAME, "LICENSE", "pyproject.toml", "requirements.txt", "requirements-dev.txt",
         "launcher_entry.pyw", "tools/build_launcher.py", "tools/launcher.spec", "tools/launcher.ico",
         "tools/runtime/BepInEx.cfg", "tools/runtime/unity-libs/2021.3.39.zip",
         "tools/runtime/direct/ArknightsLocalization.RichTextFix.dll")


def encoded(obj: dict) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode()


def contents() -> dict[str, Path | bytes]:
    files = {name: ROOT / name for name in FILES}
    for pattern in ("*.py", "home_buttons.json", "event_reward.png", "launcher_*.png"):
        for path in (ROOT / "arklocalizer").glob(pattern):
            files[path.relative_to(ROOT).as_posix()] = path
    lines = [f"# 明日方舟 PC 汉化启动器 {LAUNCHER_VERSION}", "",
             f"内置美服和日服页面词库，版本为 **{WORDLIBRARY_VERSION}**。", "",
             "1. 将压缩包完整解压到独立目录，双击「明日方舟汉化启动器.exe」。",
             "2. 在首页选择区服、游戏程序及对应的页面词库。",
             "3. 首次安装、切换词库或更新后，退出游戏，点击「安装 / 修复并启动」。日常使用可点「仅启动游戏」。",
             "4. 在首页检查词库更新。「更新中心」可分别检查词库和启动器。", "",
             "已内置 Unity 2021.3.39 基础库。首次启动仍需在本机生成互操作程序集，之后会复用缓存。",
             "词库更新只下载变动的数据文件。软件更新会同时更新双服官方词库，保留自建词库和个人设置。", ""]
    if WORDLIBRARY_VERSION == "preview":
        lines += ["本次为预览发布。若提示远端尚未发布 v3 词库，可以继续使用内置版本。正式版发布后请通过软件更新升级。", ""]
    for locale, label in REGIONS.items():
        source = ROOT / official_relative(locale)
        runtime = verify(source)
        check_stage(source, runtime)
        feed_root = ROOT / v3_relative(locale)
        feed = verify(feed_root)
        validate_feed(feed, locale)
        if (runtime["source_locale"] != locale or runtime.get("interop_profile") != feed["interop_profile"]
                or feed["wordlibrary"] != v3_marker()
                or runtime["rich_text_plugin"]["sha256"] != sha256_file(ROOT / FILES[-1])):
            raise ValueError(f"{locale}: incompatible release runtime, version or plug-in")
        previous = word_entries(runtime)
        retained = [f for f in runtime["files"] if f not in previous]
        base = official_relative(locale) + "/"
        for folder, entries in ((source, retained), (feed_root, feed["files"])):
            for entry in entries:
                files[base + entry["path"]] = folder / entry["path"]
        for key in ("wordlibrary", "wordlibrary_build", "page_catalog"):
            runtime[key] = feed[key]
        runtime["files"] = sorted(retained + feed["files"], key=lambda f: f["path"])
        files[base + MANIFEST] = encoded(runtime)
        files[base + METADATA] = encoded(dict(schema=1, id=official_id(locale), locale=locale,
            name=f"{label} · 页面汉化 {WORDLIBRARY_VERSION}", version=WORDLIBRARY_VERSION,
            repository=REPOSITORY, remote_path=v3_relative(locale)))
        build = feed["wordlibrary_build"]
        lines.append(f"- {label}数据 {build['resource_versions'][locale]}，上游提交 {build['upstream_commit'][:12]}")
    files["README.md"] = ("\n".join(lines) + "\n").encode()
    return files


def package(archive: Path) -> None:
    with zipfile.ZipFile(archive, "x") as z:
        for name, data in sorted(contents().items()):
            info = zipfile.ZipInfo(PRODUCT + "/" + name)
            info.compress_type = zipfile.ZIP_STORED if name.endswith(".gz") else zipfile.ZIP_DEFLATED
            with z.open(info, "w") as target:
                if isinstance(data, bytes):
                    target.write(data)
                else:
                    if not data.resolve().is_relative_to(ROOT) or data.is_symlink():
                        raise ValueError(f"Invalid release input: {name}")
                    with data.open("rb") as stream:
                        shutil.copyfileobj(stream, target, 1024 * 1024)


def test_package(archive: Path, work: Path) -> None:
    with zipfile.ZipFile(archive) as z:
        if bad := z.testzip():
            raise ValueError(f"Damaged archive member: {bad}")
    project = work / "test"
    stage = project / "work/updates/verify"
    exe = extract_release(archive, stage / "verified")
    report = stage / "startup.json"
    subprocess.run([str(exe), "--startup-check", str(report)], cwd=exe.parent, check=True, timeout=60)
    startup = read_json(report)
    if not startup["ok"] or not startup["frozen"] or startup["build"] != f"{LAUNCHER_VERSION} / 词库 {WORDLIBRARY_VERSION}":
        raise ValueError("Rebuild the launcher before packaging")
    actions = stage_release_runtimes(project, archive, stage)
    if {item["locale"] for item in actions if item["locale"]} != set(REGIONS):
        raise ValueError("Incomplete software update plan")
    for item in actions:
        if locale := item["locale"]:
            path = Path(item["staging"])
            meta = read_json(path / METADATA)
            if (meta["remote_path"] != v3_relative(locale) or meta["id"] != official_id(locale)
                    or verify(path)["wordlibrary"] != v3_marker()):
                raise ValueError(f"{locale}: invalid staged feed")
    print("Verified CRC, startup and full software update plan for both regions.", flush=True)


def main() -> None:
    if tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"] != __version__:
        raise ValueError("Launcher and package versions differ")
    if WORDLIBRARY_VERSION != "preview":
        data, launcher = version_key(WORDLIBRARY_VERSION), version_key(__version__)
        if data[:2] != launcher[:2] or data > launcher:
            raise ValueError("Incompatible launcher and wordlibrary release versions")
    suffix = "-preview" if WORDLIBRARY_VERSION == "preview" else ""
    name = f"{PRODUCT}-v{__version__}{suffix}.zip"
    destination = ROOT / "dist" / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    (ROOT / "work").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "work", prefix="release-") as tmp:
        archive = Path(tmp) / name
        package(archive)
        test_package(archive, Path(tmp))
        digest = sha256_file(archive)
        checksum = archive.with_suffix(".zip.sha256")
        checksum.write_text(f"{digest}  {name}\n", encoding="ascii", newline="\n")
        os.replace(archive, destination)
        os.replace(checksum, destination.with_suffix(".zip.sha256"))
        print(f"{destination} ({destination.stat().st_size:,} bytes)\nSHA-256 {digest}")


if __name__ == "__main__":
    main()
