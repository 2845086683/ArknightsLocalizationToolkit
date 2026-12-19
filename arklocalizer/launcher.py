from __future__ import annotations

import os
import queue
import subprocess
import threading
import time
from dataclasses import replace
import tkinter as tk
from pathlib import Path
from tkinter import filedialog
from typing import Any, Callable

from .launcher_backend import (
    LauncherConfig,
    cli_command,
    command_environment,
    config_path,
    configured_game,
    infer_locale,
    launch_game,
    load_config,
    project_root,
    rebuild_commands,
    record_runtime,
    runtime_for,
    save_config,
    scan_configured_client,
    setup_commands,
)
from .runtime import install_runtime, uninstall_runtime
from .util import write_json
from . import LAUNCHER_VERSION, WORDLIBRARY_VERSION
from .libraries import library_root, migrate_legacy, import_library, official_id
from .launcher_updates_ui import LibraryUpdatesUI
from .launcher_view import LauncherView, COLORS, enable_dpi

LAUNCHER_BUILD = f"{LAUNCHER_VERSION} / 词库 {WORDLIBRARY_VERSION}"


class LauncherApp(LauncherView, LibraryUpdatesUI, tk.Tk):
    def __init__(self, *, startup_check: bool = False) -> None:
        enable_dpi()
        super().__init__()
        if startup_check:
            self.withdraw()
        self.project = project_root()
        self.config_data = LauncherConfig() if startup_check else load_config()
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.current_process: subprocess.Popen[str] | None = None
        self.busy = False
        self.cancel_requested = False
        self.game_var = tk.StringVar(value=self.config_data.game_executable)
        self.locale_var = tk.StringVar(value="美服 / EN" if self.config_data.locale == "en" else "日服 / JP")
        self.proxy_var = tk.StringVar(value=self.config_data.proxy)
        self.update_var = tk.BooleanVar(value=self.config_data.update_repositories)
        self.status_var = tk.StringVar(value="等待配置")
        self.detail_var = tk.StringVar(value="选择 Arknights.exe 后即可扫描")
        self.library_var = tk.StringVar(value="正在读取词库…")
        self.library_detail = tk.StringVar(value="词库按区服独立选择")
        self.online_status = tk.StringVar(value="启动后检查词库与软件更新")
        self.libraries = []
        self.checking_updates = False
        self.online_result = {}
        self.on_done = None
        self._window()
        self._game_edited()
        self._append_log("启动器就绪。首次使用请选择游戏目录下的 Arknights.exe。", "accent")
        self._append_log("安装后的汉化会自动加载，可在「维护工具」中卸载。")
        self._append_log("启动游戏后请等待初始化完成，期间不要手动关闭游戏的控制台窗口。")
        if not startup_check:
            self.after(100, self._poll_events)
            self.after_idle(self._initial_scan)

    def _form_config(self) -> LauncherConfig:
        locale = "jp" if self.locale_var.get().startswith("日服") else "en"
        selected = dict(self.config_data.selected_libraries)
        library = self._selected_library()
        if library is not None and library.locale == locale:
            selected[locale] = library.id
        return replace(
            self.config_data,
            game_executable=self.game_var.get().strip(),
            locale=locale,
            update_repositories=self.update_var.get(),
            selected_libraries=selected,
            last_runtime=self.config_data.last_runtime if self.config_data.locale == locale else "",
        )

    def _save_from_form(self, *, show_message: bool = True) -> LauncherConfig | None:
        try:
            config = self._form_config()
            save_config(config)
            self.config_data = config
            if show_message:
                self._notice("配置已保存", "good")
                self._append_log(f"配置已保存：{config_path()}", "good")
            return config
        except Exception as error:
            self._error(f"配置无效。{error}")
            return None

    def _browse_game(self) -> None:
        current = Path(self.game_var.get()).expanduser() if self.game_var.get() else None
        initial = str(current.parent) if current and current.parent.is_dir() else str(Path.cwd())
        selected = filedialog.askopenfilename(
            parent=self,
            title="选择明日方舟客户端 Arknights.exe",
            initialdir=initial,
            filetypes=(("Arknights.exe", "Arknights.exe"), ("可执行文件", "*.exe")),
        )
        if not selected:
            return
        self.game_var.set(str(Path(selected).resolve()))
        if locale := infer_locale(Path(selected)):
            self.locale_var.set("日服 / JP" if locale == "jp" else "美服 / EN")
        self._refresh_libraries()
        self._save_from_form(show_message=False)
        self._scan_client()

    def _append_log(self, text: str, tag: str | None = None) -> None:
        self.log_text.configure(state="normal")
        stamp = time.strftime("%H:%M:%S")
        self.log_text.insert("end", f"[{stamp}] ", "accent")
        self.log_text.insert("end", text.rstrip() + "\n", tag or "")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _queue_log(self, text: str, tag: str | None = None) -> None:
        self.events.put(("log", (text, tag)))

    def _initial_scan(self) -> None:
        def worker():
            migrate_legacy(self.project, self.config_data)
            previous = None
            if not self.config_data.selected_libraries.get(self.config_data.locale):
                try:
                    previous = runtime_for(self.project, self.config_data)
                except (OSError, ValueError):
                    pass
                # A prior release's selected rebuild takes precedence during
                # migration even when official libraries have already been imported.
                if self.config_data.last_runtime:
                    candidate = Path(self.config_data.last_runtime)
                    try:
                        from .libraries import read_manifest

                        if read_manifest(candidate)["source_locale"] == self.config_data.locale:
                            previous = candidate
                    except (OSError, ValueError):
                        pass
            libraries = migrate_legacy(self.project)
            if previous is not None:
                legacy = library_root(self.project) / f"{self.config_data.locale}-zh-offline-final"
                selected = (
                    next(x for x in libraries if x.id == official_id(self.config_data.locale))
                    if previous.resolve() == legacy.resolve()
                    else next((x for x in libraries if x.path == previous.resolve()), None)
                )
                if selected is None:
                    selected = import_library(self.project, previous)
                self.events.put(("library_imported", selected))
            self.events.put(("libraries_changed", None))
            if self.config_data.game_executable and Path(self.config_data.game_executable).is_file():
                self.events.put(("scan", scan_configured_client(self.config_data)))

        self._start_task("词库初始化", worker)

    def _start_task(self, label: str, worker: Callable[[], Any], on_done=None) -> None:
        if self.busy or self.confirm_action:
            return
        self.busy = True
        self.cancel_requested = False
        self.on_done = on_done
        self._notice(f"正在执行   {label}…")
        self._task_state(True)

        def target() -> None:
            try:
                result = worker()
            except Exception as error:
                self.events.put(("error", (label, str(error))))
            else:
                self.events.put(("done", (label, result)))

        threading.Thread(target=target, daemon=True, name=f"arklocalizer-{label}").start()

    def _finish_task(self) -> None:
        self.busy = False
        self.current_process = None
        self.on_done = None
        self._dismiss()
        self._task_state(False)

    def _poll_events(self) -> None:
        try:
            while True:
                event, payload = self.events.get_nowait()
                if self._handle_online_event(event, payload):
                    continue
                if event == "log":
                    self._append_log(*payload)
                elif event == "scan":
                    self._apply_scan(payload)
                elif event == "done":
                    label, result = payload
                    callback = self.on_done
                    self._finish_task()
                    self._append_log(f"{label}完成。", "good")
                    self._notice("就绪" if label == "词库初始化" else f"{label}完成", "good")
                    if label == "词库初始化":
                        self._save_from_form(show_message=False)
                        self._check_online()
                    if label in {"导入并校验词库", "词表更新与重建"}:
                        self._refresh_libraries()
                        self._words_ready()
                    elif isinstance(result, dict) and "runtime" in result:
                        self._apply_scan(result)
                    if callback and not self.cancel_requested:
                        try:
                            callback(result)
                        except Exception as error:
                            self._error(str(error))
                    elif callback:
                        self._notice("已取消后续操作")
                elif event == "error":
                    label, detail = payload
                    self._finish_task()
                    self._error(f"{label}失败。{detail}")
                    if label == "词库初始化":
                        self._check_online()
        except queue.Empty:
            pass
        self.after(100, self._poll_events)

    def _run_command(self, label: str, command: list[str], config: LauncherConfig) -> None:
        if self.cancel_requested:
            raise RuntimeError("任务已取消")
        self._queue_log(f"▶ {label}", "accent")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        process = subprocess.Popen(
            command,
            cwd=self.project,
            env=command_environment(config, self.project),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=flags,
        )
        self.current_process = process
        assert process.stdout is not None
        for line in process.stdout:
            if line.strip():
                self._queue_log(line.rstrip())
        code = process.wait()
        self.current_process = None
        if self.cancel_requested:
            raise RuntimeError("任务已取消")
        if code != 0:
            raise RuntimeError(f"{label}返回错误代码 {code}")

    def _check_environment(self) -> None:
        config = self._save_from_form(show_message=False)
        if config is None:
            return

        def worker() -> dict[str, Any] | None:
            for label, command in setup_commands(self.project, config):
                self._run_command(label, command, config)
            if config.game_executable:
                command = cli_command(
                    self.project,
                    "doctor",
                    "--game-dir",
                    str(configured_game(config)[1]),
                    "--locale",
                    config.locale,
                )
                self._run_command("检查所选客户端", command, config)
                result = scan_configured_client(config)
                return result
            return None

        self._confirm(
            "初始化构建环境",
            "将下载运行组件并更新数据仓库，需要 Git、Conda 和数 GB 可用空间。",
            "开始初始化",
            lambda: self._start_task("构建环境初始化", worker),
        )

    def _scan_client(self) -> None:
        config = self._save_from_form(show_message=False)
        if config is None:
            return

        def worker() -> dict[str, Any]:
            result = scan_configured_client(config)
            runtime = result["runtime"]
            self._queue_log(
                f"客户端扫描：有效资源包 {result['effective_anon_bundles']}，"
                f"基础层 {result['base_layer']['files']}，热更新层 {result['hot_layer']['files']}。"
            )
            self._queue_log(
                f"运行时状态：{runtime['state']}；已验证 {runtime['verified']}，"
                f"修改 {runtime['modified']}，缺失 {runtime['missing']}，"
                f"运行期改写 {runtime.get('runtime_modified', 0)}，"
                f"运行期写入中 {runtime.get('runtime_pending', 0)}。"
            )
            translation_pack = result.get("translation_pack", {})
            if translation_pack.get("update_available"):
                self._queue_log(
                    "检测到客户端已安装词表与当前默认运行时不一致；"
                    "建议点击“安装 / 修复并启动”来启动游戏，以获取更佳体验。",
                    "accent",
                )
            if result["running_processes"]:
                self._queue_log(
                    "游戏正在运行，安装和卸载已锁定："
                    + ", ".join(f"PID {item['pid']}" for item in result["running_processes"]),
                    "danger",
                )
            return result

        self._start_task("客户端扫描", worker)

    def _rebuild(self) -> None:
        config = self._save_from_form(show_message=False)
        if config is None:
            return

        def worker() -> dict[str, Any]:
            initialized_now = False
            if not (self.project / ".conda-env" / "python.exe").is_file():
                for label, command in setup_commands(self.project, config):
                    self._run_command(label, command, config)
                initialized_now = True
            runtime, commands = rebuild_commands(
                self.project,
                config,
                # setup_commands already cloned/updated every repository.
                include_repository_update=config.update_repositories and not initialized_now,
            )
            for label, command in commands:
                self._run_command(label, command, config)
            record_runtime(self.project, config, runtime)
            self.config_data = config
            self._queue_log(f"新词表和运行时已生成：{runtime}", "good")
            return scan_configured_client(config) if config.game_executable else {}

        self._confirm(
            "重建当前区服词库",
            "将生成并校验通用词典和页面词库，保留原版本。通常需要数分钟。",
            "开始重建",
            lambda: self._start_task("词表更新与重建", worker),
        )

    def _preflight(self, action):
        config = self._save_from_form(show_message=False)
        if not config:
            return

        def worker():
            scan = scan_configured_client(config)
            runtime = scan["runtime"]
            repair = action == "launch" and runtime.get("startup_issue") and runtime["state"] == "needs_repair"
            stage = None
            if (action == "install" or repair) and not scan["running_processes"]:
                from .interop import check_stage
                from .libraries import read_manifest
                stage = runtime_for(self.project, config)
                check_stage(stage, read_manifest(stage))
            return scan, stage

        def ready(result):
            scan, stage = result
            self._apply_scan(scan)
            if scan["running_processes"]:
                self._error("游戏已在运行，请先关闭 Arknights.exe。")
                return
            state = scan["runtime"]["state"]
            issue = scan["runtime"].get("startup_issue")
            if action == "install" or (action == "launch" and stage is not None):
                if state == "orphaned":
                    self._error("请先在「维护工具」中卸载汉化，清理旧版残留。")
                    return
                self._append_log(f"准备安装 {stage} 到 {config.game_executable}")
                name = self._selected_library()
                title = f"安装并启动  ·  {config.locale.upper()}"
                short_name = name.name if name else stage.name
                if len(short_name) > 34:
                    short_name = short_name[:33] + "…"
                details = f"将安装或修复「{short_name}」，随后启动游戏。"
                if issue:
                    title = f"启动前需要修复  ·  {config.locale.upper()}"
                    details = f"{issue}。将使用「{short_name}」修复并启动。"

                def confirm_install():
                    self._confirm(title, details, "修复并启动" if issue else "安装并启动",
                                  lambda: self._install(config, stage))

                if state == "foreign":
                    self._confirm(
                        "检测到外部注入",
                        "继续操作可能覆盖其他工具的文件，建议先恢复原版客户端。",
                        "仍要继续",
                        confirm_install,
                        "danger",
                    )
                else:
                    confirm_install()
            elif action == "uninstall":
                if state not in {"installed", "needs_repair", "orphaned"}:
                    self._notice("没有找到本工具的安装清单，无需卸载。")
                    return
                details = (
                    "只清理可确认为本工具生成的旧版残留文件。"
                    if state == "orphaned"
                    else "按安装清单还原文件，移除本工具及其运行时生成的文件。"
                )
                self._confirm(
                    f"卸载并还原  ·  {config.locale.upper()}",
                    details,
                    "确认卸载",
                    lambda: self._remove(config),
                    "danger",
                )
            else:
                if issue:
                    self._error(f"{issue}，未找到本工具的安装清单。请先确认游戏目录，再选择「安装 / 修复并启动」。")
                    return

                def start():
                    def worker():
                        process = launch_game(config)
                        self._queue_log(f"游戏已启动，PID {process.pid}。", "good")

                    self._start_task("启动游戏", worker)

                if state not in {"installed", "needs_repair"}:
                    self._confirm(
                        "汉化尚未安装",
                        "当前客户端没有本工具的安装清单，直接启动可能不会加载中文。",
                        "仍然启动",
                        start,
                    )
                else:
                    start()

        self._start_task("检查客户端", worker, ready)

    def _install_and_launch(self):
        self._preflight("install")

    def _launch_only(self):
        self._preflight("launch")

    def _uninstall(self):
        self._preflight("uninstall")

    def _install(self, config, stage):
        def worker() -> dict[str, Any]:
            report = (
                config_path().parent
                / "reports"
                / f"{config.locale}-gui-install-{time.strftime('%Y%m%d-%H%M%S')}.json"
            )
            _, game_dir = configured_game(config)
            result = install_runtime(stage, game_dir, apply=True)
            write_json(report, result)
            from .interop import UNITY_LIBS
            if any(item["path"] == UNITY_LIBS for item in result["actions"]):
                self._queue_log("已校验本地 Unity 2021.3.39 基础库。首次启动需要在本机生成互操作程序集。", "good")
            self._queue_log(
                f"持久化安装完成：新建 {result['create']}，替换 {result['replace']}，"
                f"复用 {result['unchanged']}；报告 {report}",
                "good",
            )
            if self.cancel_requested:
                self._queue_log("安装已完成，已取消后续游戏启动。")
                return scan_configured_client(config)
            process = launch_game(config)
            self._queue_log(f"游戏已启动，PID {process.pid}。以后直接运行 Arknights.exe 也会加载汉化。", "good")
            return scan_configured_client(config)

        self._start_task("安装并启动", worker)

    def _remove(self, config):
        def worker() -> dict[str, Any]:
            report = (
                config_path().parent
                / "reports"
                / f"{config.locale}-gui-uninstall-{time.strftime('%Y%m%d-%H%M%S')}.json"
            )
            _, game_dir = configured_game(config)
            uninstall_result = uninstall_runtime(game_dir, apply=True)
            write_json(report, uninstall_result)
            counts: dict[str, int] = {}
            for action in uninstall_result["actions"]:
                key = action["action"]
                counts[key] = counts.get(key, 0) + 1
            self._queue_log(
                "卸载完成："
                + "，".join(f"{key} {value}" for key, value in sorted(counts.items()))
                + f"；报告 {report}",
                "good",
            )
            return scan_configured_client(config)

        self._start_task("卸载汉化", worker)

    def _words_ready(self):
        self._notice("词库已就绪，请点击「安装 / 修复并启动」应用到游戏。", "good")
        self.status_var.set("新词库待应用")
        self.detail_var.set("安装或修复后生效")
        self.banner.itemconfigure(self.status_item, fill=COLORS["accent"])

    def _apply_scan(self, result: dict[str, Any]) -> None:
        runtime = result["runtime"]
        mapping = {
            "clean": ("原版客户端 / 待安装", COLORS["accent"], "未检测到注入文件"),
            "foreign": ("检测到外部注入", "#FF9886", "建议先恢复原版客户端"),
            "orphaned": ("检测到旧版卸载残留", "#FF9886", "可点击“卸载汉化”彻底清理"),
            "installed": (
                "离线汉化已安装",
                "#79E5BD",
                f"已验证 {runtime['verified']} 个文件"
                + (
                    f" · 运行期改写 {runtime.get('runtime_modified', 0)}"
                    if runtime.get("runtime_modified", 0)
                    else ""
                ),
            ),
            "needs_repair": (
                "汉化需要修复",
                "#FF9886",
                f"修改 {runtime['modified']} / 缺失 {runtime['missing']}",
            ),
        }
        title, color, detail = mapping.get(runtime["state"], (runtime["state"], "#D1D9DF", ""))
        if issue := runtime.get("startup_issue"):
            title, color, detail = "启动前需要修复", "#FF9886", issue
        if runtime.get("runtime_pending"):
            detail = "运行期配置写入中"
        if result.get("translation_pack", {}).get("update_available") and runtime["state"] == "installed":
            title, color, detail = "新词库待应用", COLORS["accent"], "安装或修复后生效"
        if result.get("running_processes"):
            title += "  ·  游戏运行中"
        self.status_var.set(title)
        self.detail_var.set(detail)
        self.banner.itemconfigure(self.status_item, fill=color)

    def _cancel_task(self) -> None:
        if not self.busy:
            return
        self.cancel_requested = True
        self.cancel_button.configure(state="disabled")
        self._notice("已请求取消，等待当前步骤结束…")
        process = self.current_process
        if process is not None and process.poll() is None:
            process.terminate()
        self._append_log("正在取消当前步骤……", "danger")

    def _open_outputs(self) -> None:
        destination = library_root(self.project)
        destination.mkdir(parents=True, exist_ok=True)
        os.startfile(destination)

    def _on_close(self):
        if self.busy:
            self._confirm(
                "任务仍在运行", "现在关闭会中断任务并终止当前子进程。", "确认关闭", self._close_now, "danger"
            )
        else:
            self.destroy()

    def _close_now(self):
        self._cancel_task()
        self.destroy()


def main() -> int:
    app = LauncherApp()
    app.mainloop()
    return 0
