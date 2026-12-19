from __future__ import annotations

import threading
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog

from . import LAUNCHER_VERSION
from .libraries import REPOSITORY, discover, import_library, official_id, read_manifest
from .launcher_backend import normalize_proxy, save_config
from .updates import (
    GitHub,
    check_updates,
    normalize_mirror,
    prepare_software_update,
    schedule_software_install,
    update_library,
)

PROXY_MODES = {"auto": "自动：代理不可用时重试直连", "direct": "不使用代理", "custom": "仅使用填写的代理"}


class LibraryUpdatesUI:
    def _refresh_libraries(self) -> None:
        self._paint_region()
        locale = "jp" if self.locale_var.get().startswith("日服") else "en"
        try:
            self.libraries = discover(self.project, locale)
        except Exception as error:
            self.libraries = []
            self.library_combo.configure(values=[])
            self.library_var.set("词库读取失败，请检查执行记录")
            self.library_detail.set(str(error))
            self._error(str(error))
            self._sync_library(None)
            return
        selected = self.config_data.selected_libraries.get(locale)
        library = next((item for item in self.libraries if item.id == selected), None)
        if library is None and not selected and self.libraries:
            library = next((item for item in self.libraries if item.id == official_id(locale)), self.libraries[0])
        self.library_combo.configure(values=[item.label for item in self.libraries])
        self.library_var.set(
            library.label if library else "请选择词库" if self.libraries else "此区服暂无词库，请导入"
        )
        self._sync_library(library)
        if not library:
            self.library_detail.set("词库按区服独立保存，可直接导入已有词库目录。")
            return
        manifest = read_manifest(library.path)
        build = manifest.get("wordlibrary_build", {})
        revision = str(build.get("upstream_commit", ""))[:10] or library.commit[:10] or "本地版本"
        if manifest.get("interop_profile"):
            pages = manifest.get("page_catalog", build.get("pages", {}))
            status = f"页面词库 · {pages['id_scopes']:,} 个文本 ID" if pages.get("id_scopes") else "通用词典"
            self.library_detail.set(f"直连模式  ·  {status}  ·  数据源 {revision}")
        elif any(f["path"].casefold() == "bepinex/core/bepinex.core.dll" for f in manifest["files"]):
            self.library_detail.set("旧运行时不可安装，请改选 v3 页面词库")
        else:
            self.library_detail.set(f"ID：{library.id}  ·  Git：{revision}")

    def _selected_library(self):
        return next((item for item in self.libraries if item.label == self.library_var.get()), None)

    def _sync_library(self, library):
        tree = self.library_tree
        tree.delete(*tree.get_children())
        for item in self.libraries:
            source = "GitHub" if item.repository == REPOSITORY and item.remote_path else "本地"
            tree.insert("", "end", iid=item.id, values=(item.name, source, item.id[:8]))
        self.library_name.set(library.name if library else "尚未选择词库")
        if library:
            tree.selection_set(library.id)
            tree.see(library.id)
        self.target_combo.configure(values=[item.label for item in self.libraries])
        self.update_target.set(self.library_var.get())
        self._refresh_update_details()

    def _tree_changed(self, _event=None):
        ids = self.library_tree.selection()
        library = self._selected_library()
        if not ids or (library and library.id == ids[0]) or self.busy or self.confirm_action:
            return
        item = next((item for item in self.libraries if item.id == ids[0]), None)
        if item:
            self.library_var.set(item.label)
            self._library_changed()

    def _library_changed(self, _event=None):
        if self._save_from_form(show_message=False):
            self._game_edited()
            self._notice("已选择词库，安装或修复后应用到游戏。", "good")
        self._refresh_libraries()

    def _region_changed(self, _event=None):
        self._refresh_libraries()
        self._game_edited()
        if self._save_from_form(show_message=False):
            self._notice("已切换区服，请核对游戏程序路径。")

    def _import_library(self):
        selected = filedialog.askdirectory(parent=self, title="选择包含 ARKLOCALIZER_MANIFEST.json 的词库目录")
        if not selected:
            return

        def worker():
            item = import_library(self.project, Path(selected))
            self.events.put(("library_imported", item))

        self._start_task("导入并校验词库", worker)

    def _check_online(self, *, force=False):
        if self.checking_updates or self.busy or self.confirm_action:
            return
        try:
            config = self._form_config()
        except Exception as error:
            self.online_status.set("更新配置无效，请检查更新设置")
            self._error(str(error))
            return
        if not force and not (config.check_library_updates or config.check_software_updates):
            self.online_result = {}
            self._refresh_update_details()
            return
        self.checking_updates = True
        self._refresh_update_details()

        def worker():
            try:
                result = check_updates(
                    self.project, config, force=force, client=GitHub(config, log=self._queue_log)
                )
            except Exception as error:
                result = {"libraries": [], "software": None, "errors": [str(error)]}
            self.events.put(("online_checked", result))

        threading.Thread(target=worker, daemon=True, name="ark-update-check").start()

    def _handle_online_event(self, event, payload):
        if event == "online_checked":
            self.checking_updates = False
            self.online_result = payload
            for error in payload["errors"]:
                self._append_log(error, "danger")
            self._refresh_update_details()
        elif event == "library_imported":
            self._game_edited()
            self.config_data.selected_libraries[payload.locale] = payload.id
            self.locale_var.set("日服 / JP" if payload.locale == "jp" else "美服 / EN")
            self._refresh_libraries()
            self._save_from_form(show_message=False)
        elif event == "libraries_changed":
            if payload:
                for item in self.online_result.get("libraries", []):
                    if item["id"] == payload:
                        item["available"] = False
            self._refresh_libraries()
            if payload:
                updated = next((item for item in self.libraries if item.id == payload), None)
                if updated:
                    self.update_target.set(updated.label)
                    self._refresh_update_details()
        else:
            return False
        return True

    def _save_update_settings(self, *, check=False):
        try:
            config = replace(
                self._form_config(),
                check_library_updates=self.check_words_var.get(),
                check_software_updates=self.check_app_var.get(),
                proxy=normalize_proxy(self.proxy_var.get()),
                update_proxy_mode=next(
                    key for key, label in PROXY_MODES.items() if label == self.proxy_mode_var.get()
                ),
                update_source="mirror" if self.source_var.get() == "GitHub 镜像" else "github",
                mirror_url=normalize_mirror(self.mirror_var.get()),
            )
            save_config(config)
        except Exception as error:
            self._error(f"更新设置无效，未保存。{error}")
            return
        self.config_data = config
        self.mirror_var.set(config.mirror_url)
        self._notice("更新设置已保存", "good")
        self._refresh_update_details()
        if check:
            self._show("updates")
            self._check_online(force=True)

    def _target_library(self):
        return next((item for item in self.libraries if item.label == self.update_target.get()), None)

    def _current_update(self, library):
        return next(
            (
                x
                for x in self.online_result.get("libraries", [])
                if library and x["id"] == library.id and x["locale"] == library.locale
            ),
            None,
        )

    def _update_buttons(self):
        enabled = not (self.checking_updates or self.busy or self.confirm_action)
        current = self._current_update(self._selected_library())
        words = bool(current and current["available"])
        software = self.online_result.get("software")
        target = self._current_update(self._target_library())
        ready = enabled and target and target["available"]
        self.words_button.configure(state="normal" if ready else "disabled", bg="#FFCA36" if ready else "#E8EDF2")
        self.quick_update.configure(font=self._font(14, words))
        self.software_button.configure(
            state="normal" if enabled and software and software["available"] else "disabled"
        )
        for button in (self.quick_update, self.check_button, self.save_and_check):
            button.configure(state="normal" if enabled else "disabled")
        self.quick_update.configure(
            text="检查中…" if self.checking_updates else "更新词库" if words else "检查更新",
            fg="#11664B" if words else "#37566D",
        )
        self.check_button.configure(text="检查中…" if self.checking_updates else "检查更新")

    def _refresh_update_details(self):
        result = self.online_result
        libraries = result.get("libraries", [])
        errors = result.get("errors", [])
        library = self._selected_library()
        current = self._current_update(self._selected_library())
        software = result.get("software")
        count = sum(item["available"] for item in libraries)
        other = count - int(bool(current and current["available"]))
        app_update = bool(software and software["available"])
        alerts = []
        if count:
            alerts.append(f"{count} 个词库可更新")
        if app_update:
            alerts.append("软件可更新")
        if errors:
            alerts.append("检查未完成")
        if self.checking_updates:
            headline = "正在检查在线更新…"
        elif alerts:
            headline = " · ".join(alerts)
        elif not result:
            headline = (
                "等待检查"
                if self.config_data.check_library_updates or self.config_data.check_software_updates
                else "启动检查已关闭"
            )
        else:
            headline = "检查完成，暂无可用更新"
        self.online_status.set(headline)
        if not library:
            status = "尚未选择词库"
        elif current:
            status = "当前词库可更新" if current["available"] else "当前词库与线上一致"
        elif library.repository != REPOSITORY or not library.remote_path:
            status = "本地词库，未关联在线来源"
        elif library.id in result.get("skipped", {}):
            status = "当前词库暂无兼容更新"
        elif errors:
            status = "词库检查未完成"
        elif not self.config_data.check_library_updates:
            status = "词库自动检查已关闭"
        elif result:
            status = "暂无匹配的在线词库"
        else:
            status = "词库尚未检查"
        if other:
            status += f"  ·  另有 {other} 个词库可更新"
        if app_update:
            status += "  ·  软件可更新"
        self.home_update.set(headline if self.checking_updates else status)
        self.update_caption.configure(fg="#167454" if count or app_update else "#596878")
        if count or app_update:
            self.update_dot.place(in_=self.nav["updates"], relx=0.91, rely=0.5, anchor="center")
        else:
            self.update_dot.place_forget()
        self._update_buttons()
        details = self.update_details
        details.configure(state="normal")
        details.delete("1.0", "end")

        def line(text, tag=""):
            details.insert("end", text + "\n", tag)

        target = self._target_library()
        match = self._current_update(target)
        line("词库更新", "title")
        if target:
            reason = result.get("skipped", {}).get(target.id)
            if reason:
                line(reason)
            elif not match and (not target.remote_path or target.repository != REPOSITORY):
                line("此本地词库没有关联在线来源。")
            elif match:
                line("更新目标与线上内容不同。" if match["available"] else "更新目标与线上内容一致。")
            else:
                line("尚未取得此词库的在线信息。")
        if library:
            line(f"游戏使用   {library.name}    ·    更新目标可独立选择")
        for item in libraries:
            msg = "可更新" if item["available"] else "内容一致"
            line(
                f"{item['locale'].upper()}   {item['name']}   ·   {item['id'][:8]}   ·   {item['commit'][:10]}   ·   {msg}",
                "good" if item["available"] else "",
            )
        locale = "jp" if self.locale_var.get().startswith("日服") else "en"
        if any(item["available"] and item["locale"] != locale for item in libraries):
            line("其他区服的词库可在切换区服后更新。")
        line(f"\n启动器    {LAUNCHER_VERSION}", "title")
        if software:
            line(
                f"发布版本   {software['version']}   ·   {'可更新' if app_update else '无需更新'}",
                "good" if app_update else "",
            )
            if software.get("notes"):
                line(software["notes"][:3000])
        else:
            line("暂无发布版本信息")
        for error in errors:
            line(error, "danger")
        details.configure(state="disabled")

    def _quick_update(self):
        update = self._current_update(self._selected_library())
        if update and update["available"]:
            self._download_words(self._selected_library())
        else:
            self._check_online(force=True)

    def _download_words(self, library=None):
        library = library or self._target_library()
        update = self._current_update(library)
        if not update or not update["available"] or self.checking_updates:
            return
        config = self._form_config()

        def worker():
            client = GitHub(config, cancelled=lambda: self.cancel_requested, log=self._queue_log)
            update_library(library, update, client)
            self.events.put(("libraries_changed", library.id))
            self._queue_log("词库已更新。旧版保存在 runtime/.backups 目录中。", "good")

        def done(_):
            active = self._selected_library()
            if active and active.id == library.id:
                self._words_ready()
            else:
                self._notice(f"已更新「{library.name}」，游戏使用的词库未切换。", "good")

        self._start_task("在线词库更新", worker, done)

    def _download_software(self):
        release = self.online_result.get("software")
        if not release or not release["available"] or self.checking_updates:
            return
        config = self._form_config()

        def worker():
            return prepare_software_update(
                self.project, release, GitHub(config, cancelled=lambda: self.cancel_requested, log=self._queue_log)
            )

        self._confirm(
            f"更新到 {release['version']}",
            "校验通过后会关闭并重启启动器，更新软件和官方词库，保留自建词库。",
            "下载并重启",
            lambda: self._start_task("下载并校验软件", worker, self._software_ready),
        )

    def _software_ready(self, candidate):
        try:
            plan = schedule_software_install(self.project, candidate)
        except RuntimeError as error:
            self._append_log(str(error), "good")
            self._notice(str(error))
        except Exception as error:
            self._error(f"软件更新未安装。{error}")
        else:
            self._append_log(f"即将更新软件与官方词库。回滚及日志保存在 {plan.parent}", "good")
            self.after_idle(self.destroy)
