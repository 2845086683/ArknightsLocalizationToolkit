"""Exercise the real Tk library selector and persisted secondary settings."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools.build_launcher import isolated_environment


@pytest.mark.parametrize("recover", [True, False])
def test_interrupted_word_download_restarts_once_from_zero_or_keeps_old_files(tmp_path, recover):
    import hashlib
    import io
    import json
    from arklocalizer.launcher_backend import LauncherConfig
    from arklocalizer.libraries import MANIFEST, TRANSLATIONS, import_library, verify
    from arklocalizer.updates import GitHub, update_library

    path = TRANSLATIONS + "zh/Text/words.txt"
    old, new = b"previous", b"replacement"

    def manifest(content):
        entry = dict(path=path, bytes=len(content), sha256=hashlib.sha256(content).hexdigest())
        return dict(source_locale="en", files=[entry])

    source = tmp_path / "source"
    (source / path).parent.mkdir(parents=True)
    (source / path).write_bytes(old)
    (source / MANIFEST).write_text(json.dumps(manifest(old)), encoding="utf8")
    lib = import_library(tmp_path, source, official=True)
    commit = "a" * 40
    update = dict(id=lib.id, locale="en", commit=commit, remote_path=lib.remote_path, manifest=manifest(new))
    client = GitHub(LauncherConfig(update_proxy_mode="direct"))
    requests = []

    class Stalled(io.BytesIO):
        def read(self, size):
            if self.tell():
                raise TimeoutError("interrupted")
            return super().read(3)

    def request(url):
        requests.append(url)
        if len(requests) == 2 and recover:
            return io.BytesIO(new)
        return Stalled(new)

    client._open = request
    if recover:
        update_library(lib, update, client)
        backup = next((lib.path.parent / ".backups").iterdir())
        assert (backup / path).read_bytes() == old
    else:
        with pytest.raises(RuntimeError, match="中断"):
            update_library(lib, update, client)
        assert not list(lib.path.parent.glob(".update-*"))
    assert len(requests) == 2 and requests[1].endswith("?ref=" + commit)
    assert (lib.path / path).read_bytes() == (new if recover else old)
    verify(lib.path)


def test_manifest_read_timeout_and_cancellation():
    import io
    from arklocalizer.launcher_backend import LauncherConfig
    from arklocalizer.updates import GitHub

    class Stalled(io.BytesIO):
        def read(self, size):
            raise TimeoutError("interrupted")

    client = GitHub(LauncherConfig(update_proxy_mode="direct"))
    responses = [Stalled(), io.BytesIO(b'{"ok":true}')]
    client.open = lambda url: responses.pop(0)
    assert client.json("https://api.github.com/test") == {"ok": True}
    responses.extend([Stalled(), io.BytesIO(b"{}")])
    client.cancelled = lambda: len(responses) < 2
    with pytest.raises(RuntimeError, match="取消"):
        client.json("https://api.github.com/test")
    assert len(responses) == 1


@pytest.mark.skipif(os.name != "nt", reason="Windows Tk launcher")
def test_launch_only_offers_in_place_repair_before_starting(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from arklocalizer import launcher
    from arklocalizer.libraries import MANIFEST
    config = launcher.LauncherConfig(game_executable="Arknights.exe")
    app = Mock(project=tmp_path)
    app._start_task.side_effect = lambda title, job, callback: callback(job())
    app._save_from_form.return_value = config
    app._selected_library.return_value = None
    (tmp_path / MANIFEST).write_text('{"source_locale":"en","files":[]}')
    monkeypatch.setattr(launcher, "runtime_for", lambda *args: tmp_path)
    monkeypatch.setattr(launcher, "scan_configured_client", lambda config: dict(
        running_processes=[], runtime=dict(state="needs_repair", startup_issue="be.697")))
    monkeypatch.setattr(launcher, "launch_game", lambda *args: pytest.fail("unrepaired client started"))
    launcher.LauncherApp._preflight(app, "launch")
    app._install.assert_not_called()
    title, detail, label, accept = app._confirm.call_args.args
    assert "修复" in title and "697" in detail and label == "修复并启动"
    accept()
    app._install.assert_called_once_with(config, tmp_path)


def test_one_remote_check_for_stable_and_preview(tmp_path):
    import json
    import uuid
    from arklocalizer.launcher_backend import LauncherConfig
    from arklocalizer.libraries import MANIFEST, METADATA, REPOSITORY, TRANSLATIONS, official_relative
    from arklocalizer.updates import check_updates

    from arklocalizer.interop import PROFILE
    from arklocalizer.libraries import PACK_FILES, PAGE_PATH, v3_marker
    paths = [TRANSLATIONS + "zh/Text/" + name for name in PACK_FILES] + [PAGE_PATH]
    feed = dict(source_locale="en", interop_profile=PROFILE, wordlibrary=v3_marker(),
                page_catalog=dict(gameplay={"count": 1}, events={"count": 1}, id_scopes=1),
                files=[dict(path=p, bytes=3, sha256="1" * 64) for p in paths])
    keys = {}
    for name in ("stable", "preview"):
        root = tmp_path / "runtime" / name
        root.mkdir(parents=True)
        keys[name] = str(uuid.uuid4())
        meta = dict(
            id=keys[name], name=name, locale="en", repository=REPOSITORY, remote_path=official_relative("en")
        )
        (root / METADATA).write_text(json.dumps(meta), encoding="utf8")
        manifest = dict(feed, wordlibrary=dict(schema=3, version="preview")) if name == "preview" else feed
        (root / MANIFEST).write_text(json.dumps(manifest), encoding="utf8")

    class Client:
        reads = 0

        def json(self, url, **kwargs):
            if url.endswith("/commits/main"):
                return {"sha": "b" * 40}
            if url.endswith(MANIFEST):
                self.reads += 1
                return feed
            return {"default_branch": "main"}

    client = Client()
    for iteration in (1, 2):
        result = check_updates(tmp_path, LauncherConfig(check_software_updates=False), client=client)
        assert not result["errors"] and client.reads == iteration
        assert [item["id"] for item in result["libraries"]] == [keys["stable"]]
        assert keys["preview"] in result["skipped"]


@pytest.mark.skipif(os.name != "nt", reason="Windows Tk launcher")
def test_real_library_selector_region_settings_and_update_events(tmp_path):
    script = r"""
import json, sys, time, threading
import arklocalizer.launcher as launcher
import arklocalizer.launcher_updates_ui as updates
from pathlib import Path
from arklocalizer.launcher import LauncherApp
from arklocalizer.launcher_backend import load_config
from arklocalizer.libraries import MANIFEST, identify
project = Path(sys.argv[1])
items = {}
for locale in ('en', 'jp'):
    path = project / 'runtime' / locale
    path.mkdir(parents=True)
    (path / MANIFEST).write_text(json.dumps({'source_locale':locale, 'files':[]}), encoding='utf8')
    items[locale] = identify(path)
app = LauncherApp(startup_check=True)
try:
    errors=[]
    app.report_callback_exception=lambda *info: errors.append(info)
    app.project = project
    app.attributes('-alpha', 0)
    app.deiconify()
    app._refresh_libraries()
    assert app._selected_library().id == items['en'].id
    app._library_changed()
    app.locale_var.set('日服 / JP')
    app._region_changed()
    assert app._selected_library().id == items['jp'].id
    app.nav["network"].invoke()
    app.check_words_var.set(False)
    app.check_app_var.set(True)
    app.source_var.set('GitHub 镜像')
    app.mirror_var.set('https://gh-proxy.com')
    app.proxy_mode_var.set('不使用代理')
    app._save_update_settings()
    saved = load_config()
    assert saved.selected_libraries == {k:v.id for k,v in items.items()}
    assert saved.update_source == 'mirror' and not saved.check_library_updates and saved.check_software_updates
    assert saved.mirror_url == 'https://gh-proxy.com/'
    assert saved.update_proxy_mode == 'direct'
    app._handle_online_event('online_checked', {'libraries':[], 'software':None, 'errors':['network interrupted']})
    assert not app.checking_updates and '检查未完成' in app.online_status.get()
    assert 'network interrupted' in app.update_details.get('1.0', 'end')
    app.proxy_mode_var.set("仅使用填写的代理")
    app.proxy_var.set("bad value")
    app._save_update_settings()
    assert "未保存" in app.notice_var.get()
    app._switch_region("en")
    assert load_config().update_proxy_mode=="direct"
    assert app.proxy_var.get()=="bad value"
    app.proxy_mode_var.set("不使用代理")
    app.proxy_var.set("")
    app._switch_region("jp")
    app.update()
    app._poll_events()
    def finish():
        limit=time.time()+5
        while app.busy or app.checking_updates:
            assert time.time()<limit, (errors, app.notice_var.get())
            app.update()
            time.sleep(.01)
        app.update()
        assert not errors,errors

    def entry(lib):
        return dict(id=lib.id,name=lib.name,locale=lib.locale,available=True,commit="b"*40)
    extra = project/"runtime"/"jp-extra"
    extra.mkdir()
    (extra / MANIFEST).write_text(json.dumps({'source_locale':'jp','files':[]}), encoding='utf8')
    other=identify(extra)
    app._refresh_libraries()
    app._handle_online_event("online_checked",dict(libraries=[entry(other)],software=None,errors=[]))
    assert "另有 1 个词库可更新" in app.home_update.get() and app.quick_update["text"]=="检查更新"
    app._show("updates")
    app.target_combo.current(1)
    app.target_combo.event_generate("<<ComboboxSelected>>")
    app.update()
    assert app._target_library()==other and app._selected_library()==items["jp"]
    downloaded=[]
    updates.update_library=lambda library,data,client: downloaded.append(library.id)
    app.words_button.invoke()
    finish()
    assert downloaded==[other.id] and app._selected_library()==items["jp"]
    assert app.words_button["state"]=="disabled"
    result=dict(libraries=[entry(items["jp"]),entry(other)],software=dict(version="3.0",available=True),errors=[])
    updates.check_updates=lambda project,config,force,client: result if force else None
    app._show("home")
    app.quick_update.invoke()
    finish()
    assert app.quick_update["text"]=="更新词库" and "当前词库可更新" in app.home_update.get()
    assert app.update_dot.winfo_ismapped()
    app.quick_update.invoke()
    finish()
    assert downloaded==[other.id,items["jp"].id]
    assert not app._current_update(items["jp"])["available"]
    assert "待应用" in app.status_var.get() and "另有 1 个词库可更新" in app.home_update.get()
    app._show("library")
    app.library_tree.selection_set(other.id)
    app.update()
    assert app._selected_library()==other and load_config().selected_libraries["jp"]==other.id
    app._show("updates")
    app.software_button.invoke()
    app.update()
    assert app.prompt.winfo_ismapped() and app.confirm_action
    app.nav["home"].invoke()
    assert not app.confirm_action and app.install_button["state"]=="normal"
    app._show("maintenance")
    app._check_environment()
    assert app.confirm_action
    app._dismiss()
    scan=dict(runtime=dict(state="installed",verified=2,modified=0,missing=0),running_processes=[])
    launcher.scan_configured_client=lambda config: scan
    launcher.runtime_for=lambda *a: other.path
    app._uninstall()
    finish()
    assert app.confirm_action and app.confirm_action[-1]=="danger"
    app._dismiss()
    scan["runtime"]["state"]="foreign"
    app._install_and_launch()
    finish()
    assert app.confirm_action[-1]=="danger"
    app._accept()
    assert app.confirm_action[2]=="安装并启动"
    app._dismiss()
    scan["running_processes"]=[{"pid":1}]
    app._launch_only()
    finish()
    assert "已在运行" in app.notice_var.get() and not app.confirm_action
    event=threading.Event()
    app._start_task("test",lambda:event.wait(3))
    app.update()
    assert app.cancel_button.winfo_ismapped() and app.game_entry["state"]=="disabled"
    app._on_close()
    assert app.confirm_action
    app._dismiss()
    event.set()
    finish()
    assert not app.cancel_button.winfo_ismapped()
    for dpi in [96,120,144,168,192,240]:
        app._dpi=lambda:dpi
        app._rescale()
        app.geometry(f"{app.px(862)}x{app.px(568)}")
        app.update()
        assert app.scale==dpi/96
        assert app._selected_library()==other and app._target_library()==other
        for page in app.pages:
            app.nav[page].invoke()
            app.update()
            assert app.active_page==page and app.pages[page].winfo_ismapped()
            assert not any(w.winfo_class()=="Toplevel" for w in app.winfo_children())
            for button,_ in app._lockable:
                if button.winfo_class()=="Button" and button.winfo_ismapped():
                    assert button.winfo_height()>=button.winfo_reqheight()-1,(dpi,page,button["text"])
            if page=="home":
                assert app.banner.winfo_height()>=app.px(88)
                assert app.launch_button.winfo_ismapped() and app.quick_update.winfo_ismapped()
            elif page=="updates":
                assert app.update_details.winfo_height()>=app.px(100)
            elif page=="network":
                assert app.proxy_entry.winfo_ismapped() and app.proxy_entry["state"]=="disabled"
        app._show("home")
        app._check_environment()
        app.update()
        assert app.banner.bbox(app.detail_item)[3] <= app.banner.winfo_height()
        app._dismiss()
    assert not errors,errors
    assert app.proxy_mode_var.get()=="不使用代理"
finally:
    app.destroy()
"""
    env = isolated_environment(Path(sys.prefix))
    env["ARKLOCALIZER_CONFIG"] = str(tmp_path / "config.json")
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf8",
        timeout=45,
    )
    assert result.returncode == 0, result.stderr
