"""Single-window launcher views. Layout measurements are logical pixels at 96 dpi."""

from __future__ import annotations

import ctypes
import os
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import ttk

from . import LAUNCHER_VERSION
from .launcher_updates_ui import PROXY_MODES

COLORS = {
    "bg": "#F2F4F6",
    "panel": "#FFFFFF",
    "line": "#DCE1E6",
    "text": "#19212C",
    "muted": "#596878",
    "accent": "#FFCA36",
    "good": "#167454",
    "danger": "#BB3630",
    "side": "#171D26",
    "log": "#1D2530",
}
PAGES = {
    "home": "游戏启动",
    "library": "词库管理",
    "updates": "更新中心",
    "maintenance": "维护工具",
    "log": "执行记录",
    "network": "更新设置",
}


def enable_dpi():
    if os.name == "nt":
        user = ctypes.windll.user32
        try:
            user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            user.SetProcessDPIAware()


class LauncherView:
    def _dpi(self):
        if os.name == "nt":
            try:
                return ctypes.windll.user32.GetDpiForWindow(self.winfo_id()) or 96
            except AttributeError:
                pass
        return round(self.winfo_fpixels("1i"))

    def px(self, value):
        return round(value * self.scale)

    def _font(self, size=14, bold=False, family="Microsoft YaHei UI"):
        return (family, -self.px(size), "bold" if bold else "normal")

    def _window(self):
        self.scale = self._dpi() / 96
        self.title("明日方舟离线汉化启动器")
        self.configure(bg=COLORS["bg"])
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Escape>", lambda e: self._dismiss())
        for i, page in enumerate(PAGES, 1):
            self.bind(f"<Control-Key-{i}>", lambda e, key=page: self._show(key))
        self.active_page = "home"
        self.confirm_action = None
        self.check_words_var = tk.BooleanVar(value=self.config_data.check_library_updates)
        self.check_app_var = tk.BooleanVar(value=self.config_data.check_software_updates)
        self.source_var = tk.StringVar(
            value="GitHub 镜像" if self.config_data.update_source == "mirror" else "GitHub 直连"
        )
        self.mirror_var = tk.StringVar(value=self.config_data.mirror_url)
        self.proxy_mode_var = tk.StringVar(value=PROXY_MODES[self.config_data.update_proxy_mode])
        self.notice_var = tk.StringVar(value="就绪")
        self.home_update = tk.StringVar()
        self.library_name = tk.StringVar()
        self.update_target = tk.StringVar()
        self.game_var.trace_add("write", self._game_edited)
        self.source_var.trace_add("write", self._network_state)
        self.proxy_mode_var.trace_add("write", self._network_state)
        self._build_interface()
        self.status_var.trace_add(
            "write", lambda *_: self.banner.itemconfigure(self.status_item, text=self.status_var.get())
        )
        self.detail_var.trace_add(
            "write", lambda *_: self.banner.itemconfigure(self.detail_item, text=self.detail_var.get())
        )
        w = min(self.px(1040), self.winfo_screenwidth() - self.px(32))
        h = min(self.px(696), self.winfo_screenheight() - self.px(80))
        self.geometry(f"{w}x{h}")
        self._dpi_timer = None
        self.bind("<Configure>", self._check_dpi, add=True)

    def _check_dpi(self, event):
        if event.widget is not self or self._dpi() / 96 == self.scale:
            return
        if self._dpi_timer:
            self.after_cancel(self._dpi_timer)
        self._dpi_timer = self.after(140, self._rescale)

    def _rescale(self):
        self._dpi_timer = None
        scale = self._dpi() / 96
        if scale == self.scale:
            return
        # Keep the model, unsaved entries, task queue and inline action while
        # reconstructing the native widgets on the new monitor.
        ratio = scale / self.scale
        width, height = round(self.winfo_width() * ratio), round(self.winfo_height() * ratio)
        log = self.log_text.dump("1.0", "end-1c", text=True, tag=True)
        current, confirm = self.active_page, self.confirm_action
        notice, color = self.notice_var.get(), self.notice_label["fg"]
        status = self.banner.itemcget(self.status_item, "fill")
        self.scale = scale
        for child in self.winfo_children():
            child.destroy()
        self.confirm_action = None
        self._build_interface()
        self.banner.itemconfigure(self.status_item, fill=status)
        self._show(current)
        target = self.update_target.get()
        self._refresh_libraries()
        if target in [item.label for item in self.libraries]:
            self.update_target.set(target)
        self._refresh_update_details()
        self.log_text.configure(state="normal")
        tags = set()
        for kind, value, _ in log:
            if kind == "tagon":
                tags.add(value)
            elif kind == "tagoff":
                tags.discard(value)
            elif kind == "text":
                self.log_text.insert("end", value, tuple(tags))
        self.log_text.configure(state="disabled")
        self.log_text.see("end")
        if self.busy:
            self._task_state(True)
        if confirm:
            self._confirm(*confirm)
        else:
            self._notice(notice, color)
        if self.state() == "normal":
            self.geometry(f"{width}x{height}")

    def _styles(self):
        p = self.px
        self.tk.call("tk", "scaling", 96 * self.scale / 72)
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(
            "Ark.TCombobox",
            fieldbackground="white",
            background="white",
            bordercolor="#C9D1DA",
            lightcolor="white",
            darkcolor="white",
            arrowcolor=COLORS["muted"],
            arrowsize=p(15),
            padding=p(7),
        )
        style.map(
            "Ark.TCombobox",
            fieldbackground=[("disabled", "#EFF2F4"), ("readonly", "white")],
            foreground=[("disabled", "#74818F"), ("readonly", COLORS["text"])],
            bordercolor=[("focus", "#A07A11")],
            selectbackground=[("readonly", "white")],
            selectforeground=[("readonly", COLORS["text"])],
        )
        self.option_add("*TCombobox*Listbox.font", self._font())
        self.option_add("*TCombobox*Listbox.selectBackground", "#26313D")
        self.option_add("*TCombobox*Listbox.selectForeground", "white")
        style.configure(
            "Ark.TCheckbutton",
            background="white",
            foreground=COLORS["text"],
            font=self._font(),
            indicatorcolor="white",
            indicatorsize=p(15),
            indicatormargin=(0, 0, p(6), 0),
        )
        style.map("Ark.TCheckbutton", indicatorcolor=[("selected", COLORS["accent"])])
        style.configure(
            "Ark.Horizontal.TProgressbar",
            troughcolor=COLORS["line"],
            background="#F2B81D",
            borderwidth=0,
            thickness=p(3),
            lightcolor="#F2B81D",
            darkcolor="#F2B81D",
        )
        style.configure(
            "Ark.Vertical.TScrollbar",
            background="#BBC5CF",
            troughcolor="#EBEFF2",
            arrowcolor="#536171",
            arrowsize=p(13),
            borderwidth=0,
            gripcount=0,
        )
        style.configure(
            "Ark.Treeview",
            rowheight=p(46),
            font=self._font(),
            background="white",
            fieldbackground="white",
            foreground=COLORS["text"],
            borderwidth=0,
        )
        style.configure(
            "Ark.Treeview.Heading",
            font=self._font(13, True),
            background="#F0F3F6",
            foreground=COLORS["muted"],
            relief="flat",
            padding=p(7),
        )
        style.map("Ark.Treeview", foreground=[("selected", COLORS["text"])], background=[("selected", "#FFF2C8")])

    def _art(self):
        size = min((100, 125, 150, 175, 200, 250), key=lambda x: abs(x - self.scale * 100))
        sheet = tk.PhotoImage(file=str(Path(__file__).with_name(f"launcher_{size}.png")))

        def cut(x, y, w, h):
            tile = tk.PhotoImage(width=w, height=h)
            self.tk.call(tile, "copy", sheet, "-from", x, y, x + w, y + h)
            return tile

        top = round(232 * size / 100)
        box = round(22 * size / 100)
        side = round(48 * size / 100)
        self.city = cut(0, 0, sheet.width(), top)
        self.mark = cut(16 * box, top, side, side)
        self.iconphoto(True, self.mark)
        self.icons = {(i, j): cut(i * box, top + j * box, box, box) for i in range(14) for j in range(4)}

    def _label(self, parent, text="", size=14, bold=False, color="text", var=None, **kwargs):
        return tk.Label(
            parent,
            text=text,
            textvariable=var,
            font=self._font(size, bold),
            anchor="w",
            bg=parent["bg"],
            fg=COLORS.get(color, color),
            bd=0,
            padx=0,
            pady=0,
            **kwargs,
        )

    def _button(self, parent, text, command, kind="secondary", icon=None, *, lock=True, size=14):
        colors = {
            "primary": (COLORS["accent"], COLORS["text"], "#FFD861"),
            "secondary": ("#E8EDF2", "#293645", "#DCE4EC"),
            "dark": ("#25313E", "#FFFFFF", "#374759"),
            "danger": ("#FCEBEA", COLORS["danger"], "#F9D9D7"),
            "link": (parent["bg"], "#3B5368", "#E3EAF0"),
        }
        bg, fg, hover = colors[kind]
        button = tk.Button(
            parent,
            text=text,
            command=command,
            relief="flat",
            bd=0,
            cursor="hand2",
            font=self._font(size, kind in ("primary", "dark")),
            bg=bg,
            fg=fg,
            activebackground=hover,
            activeforeground=fg,
            disabledforeground="#8B98A7",
            highlightthickness=0,
            padx=self.px(13),
            pady=self.px(7),
            image=self.icons[icon, 3 if kind == "primary" else 2] if icon is not None else "",
            compound="left",
            takefocus=True,
        )

        def paint(_=None):
            if button is getattr(self, "accept_button", None) or button["state"] == "disabled":
                return
            focus = str(button) == str(self.tk.call("focus"))
            inside = str(button) == str(self.tk.call("winfo", "containing", *button.winfo_pointerxy()))
            button.configure(bg=hover if focus or (inside and button["state"] != "disabled") else bg)

        for e in ("<Enter>", "<Leave>", "<FocusIn>", "<FocusOut>"):
            button.bind(e, paint)
        button.bind("<Return>", lambda e: button.invoke())
        if lock:
            self._lockable.append((button, "normal"))
        return button

    def _panel(self, parent, pad=20):
        return tk.Frame(
            parent,
            bg="white",
            padx=self.px(pad),
            pady=self.px(pad),
            highlightthickness=1,
            highlightbackground=COLORS["line"],
        )

    def _entry(self, parent, var):
        entry = tk.Entry(
            parent,
            textvariable=var,
            font=self._font(14),
            bg="white",
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            disabledbackground="#F0F3F6",
            relief="flat",
            highlightthickness=1,
            highlightcolor="#AA7A09",
            highlightbackground="#C9D1DA",
            selectbackground="#344353",
            selectforeground="white",
            bd=self.px(7),
            width=10,
        )
        self._lockable.append((entry, "normal"))
        return entry

    def _combo(self, parent, var, values=()):
        combo = ttk.Combobox(
            parent,
            textvariable=var,
            values=values,
            state="readonly",
            style="Ark.TCombobox",
            font=self._font(14),
            width=8,
        )
        self._lockable.append((combo, "readonly"))
        return combo

    def _check(self, parent, text, var):
        check = ttk.Checkbutton(parent, text=text, variable=var, style="Ark.TCheckbutton")
        self._lockable.append((check, "normal"))
        return check

    def _build_interface(self):
        self._styles()
        self._art()
        p = self.px
        self.minsize(p(862), p(568))
        self._lockable = []
        self.nav = {}
        self.pages = {}
        side = tk.Frame(self, bg=COLORS["side"], width=p(198))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        logo = tk.Frame(side, bg=side["bg"])
        logo.pack(fill="x", padx=p(19), pady=(p(29), p(41)))
        self._label(logo, image=self.mark).pack(side="left", padx=(0, p(10)))
        self._label(logo, "方舟汉化", 20, True, "white").pack(anchor="w")
        tk.Label(
            logo,
            text="ARK LOCALIZER",
            font=self._font(12, True, "Bahnschrift"),
            fg="#929FAD",
            bg=side["bg"],
            padx=1,
            pady=0,
        ).pack(anchor="w")
        for i, (name, title) in enumerate(PAGES.items()):
            if name == "network":
                tk.Frame(side, bg="#333A45", height=1).pack(fill="x", padx=p(22), pady=p(16))
            btn = tk.Button(
                side,
                text="    " + title,
                image=self.icons[i, 0],
                compound="left",
                anchor="w",
                font=self._font(15),
                padx=p(22),
                relief="flat",
                bd=0,
                highlightthickness=0,
                cursor="hand2",
                command=lambda k=name: self._show(k),
                activebackground="#38404C",
                activeforeground="white",
            )
            btn.pack(fill="x", padx=p(12), pady=p(3), ipady=p(10))
            btn.bind("<Enter>", lambda e, k=name: self._nav_style(k, True))
            btn.bind("<Leave>", lambda e, k=name: self._nav_style(k))
            btn.bind("<FocusIn>", lambda e, k=name: self._nav_style(k, True))
            btn.bind("<FocusOut>", lambda e, k=name: self._nav_style(k))
            btn.bind("<Return>", lambda e, k=name: self._show(k))
            self.nav[name] = btn
        self.marker = tk.Frame(side, bg=COLORS["accent"])
        self.update_dot = tk.Label(side, text="●", font=self._font(11), fg=COLORS["accent"], bd=0, pady=0)
        self._label(side, f"启动器  {LAUNCHER_VERSION}", 12, False, "#9AABBC").pack(
            side="bottom", anchor="w", padx=p(26), pady=(p(5), p(22))
        )
        self._label(side, "bilibili  /  繁花掠影", 13, False, "#CFD7E1").pack(
            side="bottom", anchor="w", padx=p(26)
        )
        main = tk.Frame(self, bg=COLORS["bg"])
        main.pack(fill="both", expand=True)
        self._footer(main)
        container = tk.Frame(main, bg=main["bg"])
        container.pack(fill="both", expand=True)
        area = tk.Frame(container, bg=main["bg"], padx=p(32), pady=p(22))
        container.bind(
            "<Configure>",
            lambda e: area.place(relx=0.5, y=0, anchor="n", width=min(e.width, p(1150)), height=e.height),
        )
        head = tk.Frame(area, bg=area["bg"], height=p(44))
        head.pack(fill="x", pady=(0, p(16)))
        head.pack_propagate(False)
        self.section_title = self._label(head, size=24, bold=True)
        self.section_title.pack(side="left")
        self.region = tk.Frame(head, bg="#E0E5EB", padx=p(3), pady=p(3))
        self.region.pack(side="right")
        self.regions = {}
        for loc, label in (("en", "美服  EN"), ("jp", "日服  JP")):
            b = self._button(self.region, label, lambda key=loc: self._switch_region(key), size=13)
            b.configure(pady=p(4), padx=p(16))
            b.unbind("<Enter>")
            b.unbind("<Leave>")
            b.unbind("<FocusIn>")
            b.unbind("<FocusOut>")
            b.pack(side="left")
            self.regions[loc] = b
        for name in PAGES:
            self.pages[name] = tk.Frame(area, bg=area["bg"])
            getattr(self, "_build_" + name)(self.pages[name])
        self._show(self.active_page)
        self._network_state()
        self._refresh_update_details()

    def _nav_style(self, name, over=False):
        selected = name == self.active_page
        b = self.nav[name]
        i = list(PAGES).index(name)
        b.configure(
            bg="#303742" if selected else "#252D38" if over else COLORS["side"],
            fg=COLORS["accent"] if selected else "white" if over else "#C2CBD6",
            image=self.icons[i, int(selected)],
            font=self._font(15, selected),
        )
        if name == "updates":
            self.update_dot.configure(bg=b["bg"])

    def _show(self, name):
        if self.confirm_action:
            self._dismiss()
        self.pages[self.active_page].pack_forget()
        self.active_page = name
        self.section_title.configure(text=PAGES[name])
        self.pages[name].pack(fill="both", expand=True)
        for key in self.nav:
            self._nav_style(key)
        self.marker.place(in_=self.nav[name], x=0, y=0, width=self.px(3), relheight=1)
        self._paint_region()
        if name in ("home", "library", "updates", "maintenance"):
            self.region.pack(side="right")
        else:
            self.region.pack_forget()
        if name == "log":
            self.log_text.see("end")

    def _paint_region(self):
        current = "jp" if self.locale_var.get().startswith("日服") else "en"
        for key, btn in self.regions.items():
            on = key == current
            btn.configure(
                bg="white" if on else self.region["bg"],
                fg=COLORS["text"] if on else COLORS["muted"],
                font=self._font(13, on),
                activebackground="white",
            )

    def _switch_region(self, loc):
        if self.busy or self.confirm_action:
            return
        label = "日服 / JP" if loc == "jp" else "美服 / EN"
        if self.locale_var.get() != label:
            self.locale_var.set(label)
            self._region_changed()

    def _build_home(self, page):
        p = self.px
        # Keep the illustration at native resolution, with the form and
        # primary actions adjacent even when the window is maximized.
        host = page
        page = tk.Frame(host, bg=host["bg"])

        def layout(e):
            height = min(
                e.height, self.city.height() + form.winfo_reqheight() + actions.winfo_reqheight() + p(18) * 2
            )
            page.place(x=0, y=0, width=e.width, height=height)

        host.bind("<Configure>", layout)
        actions = tk.Frame(page, bg=page["bg"])
        actions.pack(side="bottom", fill="x", pady=(p(18), 0))
        self.scan_button = self._button(actions, "  扫描客户端", self._scan_client, "link", 7)
        self.scan_button.pack(side="left")
        self.launch_button = self._button(actions, "  仅启动游戏", self._launch_only, "primary", 8, size=16)
        self.launch_button.configure(padx=p(34), pady=p(12))
        self.launch_button.pack(side="right")
        self.install_button = self._button(actions, "安装 / 修复并启动", self._install_and_launch, "dark", size=15)
        self.install_button.configure(padx=p(22), pady=p(12))
        self.install_button.pack(side="right", padx=(0, p(12)))
        form = self._panel(page, 20)
        form.pack(side="bottom", fill="x", pady=(p(18), 0))
        form.columnconfigure(1, weight=1)
        for row, text in enumerate(["游戏程序", "当前词库"]):
            self._label(form, text, 14, True).grid(
                row=row, column=0, pady=(0, p(12) if row == 0 else 0), padx=(0, p(18)), sticky="w"
            )
        self.game_entry = self._entry(form, self.game_var)
        self.game_entry.bind("<Return>", lambda e: self._scan_client())
        self.game_entry.grid(row=0, column=1, sticky="ew", pady=(0, p(12)))
        self._button(form, "浏览文件", self._browse_game).grid(
            row=0, column=2, padx=(p(12), 0), pady=(0, p(12)), sticky="nsew"
        )
        self.library_combo = self._combo(form, self.library_var)
        self.library_combo.grid(row=1, column=1, sticky="ew")
        self.library_combo.bind("<<ComboboxSelected>>", self._library_changed)
        self._button(form, "管理词库", lambda: self._show("library"), lock=False).grid(
            row=1, column=2, padx=(p(12), 0), sticky="nsew"
        )
        tk.Frame(form, height=1, bg=COLORS["line"]).grid(
            row=2, column=0, columnspan=3, sticky="ew", pady=(p(17), p(10))
        )
        strip = tk.Frame(form, bg="white")
        strip.grid(row=3, column=0, columnspan=3, sticky="ew")
        self._label(strip, image=self.icons[2, 2]).pack(side="left", padx=(0, p(8)))
        self.quick_update = self._button(strip, "检查更新", self._quick_update, "link", size=13)
        self.quick_update.configure(pady=p(5))
        self.quick_update.pack(side="right")
        self._button(strip, "更新中心", lambda: self._show("updates"), "link", lock=False, size=13).pack(
            side="right", padx=p(5)
        )
        self.update_caption = self._label(strip, var=self.home_update, size=14, color="muted", justify="left")
        self.update_caption.bind(
            "<Configure>", lambda e: self.update_caption.configure(wraplength=max(1, e.width))
        )
        self.update_caption.pack(side="left", fill="x", expand=True)
        banner = self.banner = tk.Canvas(
            page, bg="#1D252F", highlightthickness=0, height=self.city.height(), width=1
        )
        banner.pack(fill="both", expand=True)
        art = banner.create_image(0, 0, image=self.city, anchor="e")
        tag = banner.create_text(
            p(32),
            0,
            text="A R K N I G H T S    /    P C",
            fill="#FFCF54",
            anchor="w",
            font=self._font(12, True, "Bahnschrift"),
        )
        title = banner.create_text(p(30), 0, text="明日方舟", anchor="w", fill="white", font=self._font(36, True))
        self.status_item = banner.create_text(
            0, 0, anchor="w", fill=COLORS["accent"], text=self.status_var.get(), font=self._font(15, True)
        )
        self.detail_item = banner.create_text(
            0, 0, anchor="w", fill="#D9E1E9", text=self.detail_var.get(), font=self._font(14)
        )

        def position(e):
            cy = e.height // 2
            banner.coords(art, max(e.width, p(758)), cy)
            compact = e.height < p(126)
            small = e.height < p(162)
            banner.itemconfigure(tag, state="hidden" if small else "normal")
            banner.itemconfigure(
                title, state="hidden" if compact else "normal", font=self._font(30 if small else 36, True)
            )
            banner.coords(tag, p(32), cy - p(60))
            banner.coords(title, p(30), cy - p(28 if small else 20))
            banner.coords(self.status_item, p(32), cy + p(-12 if compact else 9 if small else 27))
            banner.coords(self.detail_item, p(32), cy + p(13 if compact else 33 if small else 54))

        banner.bind("<Configure>", position)

    def _build_library(self, page):
        p = self.px
        top = tk.Frame(page, bg=page["bg"])
        top.pack(fill="x", pady=(0, p(14)))
        self._button(top, "导入词库", self._import_library, "primary").pack(side="right")
        self._button(top, "打开目录", self._open_outputs, "link", lock=False).pack(side="right", padx=p(6))
        self._button(top, "刷新列表", self._refresh_libraries, "link").pack(side="right")
        self._label(top, "点击一行即可切换当前词库", color="muted").pack(side="left")
        panel = self._panel(page, 16)
        panel.pack(fill="both", expand=True)
        detail = tk.Frame(panel, bg="white")
        detail.pack(side="bottom", fill="x", pady=(p(18), 0))
        self._button(detail, "更新中心", lambda: self._show("updates"), lock=False).pack(side="right")
        self._label(detail, var=self.library_name, size=15, bold=True).pack(fill="x")
        self._label(detail, var=self.library_detail, color="muted", size=13).pack(fill="x", pady=(p(5), 0))
        tree = self.library_tree = ttk.Treeview(
            panel,
            columns=("name", "source", "version"),
            show="headings",
            selectmode="browse",
            style="Ark.Treeview",
        )
        for key, title, w in [("name", "词库名称", 225), ("source", "更新来源", 112), ("version", "词库 ID", 115)]:
            tree.heading(key, text=title, anchor="w")
            tree.column(key, width=p(w), stretch=key == "name", minwidth=p(65), anchor="w")
        self._scrollbar(panel, tree)
        tree.pack(fill="both", expand=True)
        tree.bind("<<TreeviewSelect>>", self._tree_changed)

    def _scrollbar(self, parent, widget):
        bar = ttk.Scrollbar(parent, orient="vertical", command=widget.yview, style="Ark.Vertical.TScrollbar")
        bar.pack(side="right", fill="y")
        widget.configure(yscrollcommand=bar.set)

    def _build_updates(self, page):
        p = self.px
        panel = self._panel(page)
        panel.pack(fill="both", expand=True)
        top = tk.Frame(panel, bg="white")
        top.pack(fill="x")
        self.check_button = self._button(top, "检查更新", lambda: self._check_online(force=True), "primary")
        self.check_button.pack(side="right")
        self._button(top, "更新设置", lambda: self._show("network"), "link", lock=False).pack(
            side="right", padx=p(8)
        )
        self._label(top, var=self.online_status, size=15, bold=True, wraplength=p(330), justify="left").pack(
            side="left", expand=True, fill="x"
        )
        tk.Frame(panel, bg=COLORS["line"], height=1).pack(fill="x", pady=p(15))
        choice = tk.Frame(panel, bg="white")
        choice.pack(fill="x", pady=(0, p(14)))
        self._label(choice, "更新目标", bold=True).pack(side="left", padx=(0, p(14)))
        self.target_combo = self._combo(choice, self.update_target)
        self.target_combo.pack(side="left", fill="x", expand=True)
        self.target_combo.bind("<<ComboboxSelected>>", lambda e: self._refresh_update_details())
        bottom = tk.Frame(panel, bg="white")
        bottom.pack(side="bottom", fill="x", pady=(p(16), 0))
        self.words_button = self._button(bottom, "更新此词库", self._download_words, "primary")
        self.words_button.pack(side="left")
        self.software_button = self._button(bottom, "更新软件并重启", self._download_software)
        self.software_button.pack(side="left", padx=p(10))
        self._button(
            bottom,
            "发布页面",
            lambda: webbrowser.open("https://github.com/2845086683/ArknightsLocalizationToolkit/releases"),
            "link",
            lock=False,
        ).pack(side="right")
        self.update_details = tk.Text(
            panel,
            height=3,
            width=8,
            wrap="char",
            bg="white",
            fg=COLORS["muted"],
            relief="flat",
            bd=0,
            font=self._font(14),
            spacing3=p(5),
            highlightthickness=0,
            selectbackground="#3A485A",
        )
        self.update_details.tag_configure("title", font=self._font(16, True), foreground=COLORS["text"])
        self.update_details.tag_configure("good", foreground=COLORS["good"])
        self.update_details.tag_configure("danger", foreground=COLORS["danger"])
        self._scrollbar(panel, self.update_details)
        self.update_details.pack(fill="both", expand=True)

    def _build_maintenance(self, page):
        p = self.px
        panel = self._panel(page)
        panel.pack(fill="both", expand=True)
        self._label(panel, var=self.game_var, color="muted", size=13).pack(fill="x")
        for title, description, button, cmd in [
            ("构建环境", "准备 Python 环境、运行组件和公开游戏数据。", "初始化环境", self._check_environment),
            ("本地重建", "使用游戏数据生成新词库，保留原有版本。", "重建词库", self._rebuild),
            ("卸载汉化", "还原原版文件或清理旧版卸载残留。", "卸载汉化", self._uninstall),
        ]:
            tk.Frame(panel, height=1, bg=COLORS["line"]).pack(fill="x", pady=p(17))
            row = tk.Frame(panel, bg="white")
            row.pack(fill="x")
            self._button(row, button, cmd, "danger" if button == "卸载汉化" else "secondary").pack(side="right")
            self._label(row, title, 16, True).pack(anchor="w")
            self._label(row, description, 13, color="muted").pack(anchor="w", pady=(p(5), 0))
            if button == "重建词库":
                self._check(panel, "重建前更新数据仓库", self.update_var).pack(anchor="w", pady=(p(12), 0))

    def _build_network(self, page):
        p = self.px
        actions = tk.Frame(page, bg=page["bg"])
        actions.pack(fill="x", side="bottom", pady=(p(14), 0))
        self.save_and_check = self._button(
            actions, "保存并检查", lambda: self._save_update_settings(check=True), "primary"
        )
        self.save_and_check.pack(side="right")
        self._button(actions, "保存设置", self._save_update_settings).pack(side="right", padx=p(12))
        self._button(actions, "返回更新中心", lambda: self._show("updates"), "link", lock=False).pack(side="left")
        panel = self._panel(page)
        panel.pack(fill="both", expand=True)
        self._label(panel, "启动时自动检查", 16, True).pack(anchor="w")
        opts = tk.Frame(panel, bg="white")
        opts.pack(fill="x", pady=(p(10), p(16)))
        self._check(opts, "词库更新", self.check_words_var).pack(side="left", padx=(0, p(32)))
        self._check(opts, "软件更新", self.check_app_var).pack(side="left")
        tk.Frame(panel, bg=COLORS["line"], height=1).pack(fill="x")
        form = tk.Frame(panel, bg="white")
        form.pack(fill="x", pady=p(6))
        form.columnconfigure(1, weight=1)
        self.mirror_entry = self._entry(form, self.mirror_var)
        self.proxy_entry = self._entry(form, self.proxy_var)
        for i, (title, widget) in enumerate(
            [
                ("更新来源", self._combo(form, self.source_var, ("GitHub 直连", "GitHub 镜像"))),
                ("镜像前缀", self.mirror_entry),
                ("代理模式", self._combo(form, self.proxy_mode_var, list(PROXY_MODES.values()))),
                ("代理地址", self.proxy_entry),
            ]
        ):
            self._label(form, title, bold=True).grid(row=i, column=0, sticky="w", padx=(0, p(28)), pady=(p(10), 0))
            widget.grid(row=i, column=1, sticky="ew", pady=(p(10), 0))
        self._label(panel, "支持 HTTP / HTTPS 代理。自动模式下留空使用系统代理。", 13, color="muted").pack(
            anchor="w", pady=(p(4), 0)
        )

    def _network_state(self, *_):
        if self.busy or self.confirm_action:
            return
        self.mirror_entry.configure(state="normal" if self.source_var.get() == "GitHub 镜像" else "disabled")
        self.proxy_entry.configure(
            state="disabled" if self.proxy_mode_var.get() == PROXY_MODES["direct"] else "normal"
        )

    def _build_log(self, page):
        p = self.px

        def copy():
            self.clipboard_clear()
            self.clipboard_append(self.log_text.get("1.0", "end-1c"))
            self._notice("已复制本次执行记录", "good")

        row = tk.Frame(page, bg=page["bg"])
        row.pack(fill="x", pady=(0, p(12)))
        self._label(row, "本次启动以来的任务与更新记录", color="muted").pack(side="left")
        self._button(row, "复制记录", copy, lock=False).pack(side="right")
        self.log_text = tk.Text(
            page,
            bg=COLORS["log"],
            fg="#DAE3ED",
            relief="flat",
            bd=0,
            wrap="char",
            font=self._font(14),
            padx=p(16),
            pady=p(14),
            spacing3=p(4),
            height=3,
            width=10,
            state="disabled",
            highlightthickness=0,
        )
        for tag, color in (("accent", "#FFD366"), ("good", "#7DE7B6"), ("danger", "#FF9791")):
            self.log_text.tag_configure(tag, foreground=color)
        self._scrollbar(page, self.log_text)
        self.log_text.pack(fill="both", expand=True)

    def _footer(self, main):
        p = self.px
        frame = tk.Frame(main, bg="white")
        frame.pack(side="bottom", fill="x")
        track = tk.Frame(frame, height=p(3), bg=COLORS["line"])
        track.pack(fill="x")
        self.progress = ttk.Progressbar(track, mode="indeterminate", style="Ark.Horizontal.TProgressbar")
        self.footer_row = tk.Frame(frame, bg="white", padx=p(26), pady=p(8))
        self.footer_row.pack(fill="x")
        self._button(self.footer_row, "查看记录", lambda: self._show("log"), "link", lock=False, size=13).pack(
            side="right"
        )
        self.cancel_button = self._button(
            self.footer_row, "取消任务", self._cancel_task, "danger", lock=False, size=13
        )
        self.notice_label = self._label(self.footer_row, var=self.notice_var, size=14, color="muted", width=1)
        self.notice_label.pack(side="left", fill="x", expand=True, padx=p(6))
        self.prompt = tk.Frame(frame, bg="#FFF6DB", padx=p(24), pady=p(12))
        self.accept_button = self._button(self.prompt, "确认", self._accept, "dark", lock=False)
        self.accept_button.pack(side="right")
        self.dismiss_button = self._button(self.prompt, "取消", self._dismiss, "link", lock=False)
        self.dismiss_button.pack(side="right", padx=p(12))
        self.prompt_title = self._label(self.prompt, bold=True)
        self.prompt_title.pack(anchor="w")
        self.prompt_message = self._label(self.prompt, size=14, justify="left", wraplength=p(393))
        self.prompt_message.pack(anchor="w", pady=(p(4), 0))

    def _notice(self, text, color="muted"):
        self.notice_label.configure(fg=COLORS.get(color, color))
        self.notice_var.set(" ".join(text.splitlines()))

    def _error(self, text):
        self._notice(text, "danger")
        self._append_log(text, "danger")

    def _lock_controls(self):
        locked = self.busy or bool(self.confirm_action)
        for widget, state in self._lockable:
            widget.configure(state="disabled" if locked else state)
        self.library_tree.configure(selectmode="none" if locked else "browse")
        self._network_state()
        self._update_buttons()

    def _task_state(self, active):
        if active:
            self.progress.place(x=0, y=0, relwidth=1, relheight=1)
            self.progress.start(15)
            self.cancel_button.configure(state="normal")
            self.cancel_button.pack(side="right", before=self.notice_label)
        else:
            self.progress.stop()
            self.progress.place_forget()
            self.cancel_button.pack_forget()
        self._lock_controls()

    def _confirm(self, title, details, label, callback, kind="primary"):
        self.confirm_action = (title, details, label, callback, kind)
        self.prompt_title.configure(text=title, fg=COLORS["danger" if kind == "danger" else "text"])
        self.prompt_message.configure(text=details)
        self.accept_button.configure(
            text=label,
            bg=COLORS["danger" if kind == "danger" else "text"],
            activebackground="#A42D28" if kind == "danger" else "#394A5D",
        )
        self.footer_row.pack_forget()
        self.prompt.pack(fill="x")
        self._lock_controls()
        self.dismiss_button.focus_set()

    def _dismiss(self):
        if not self.confirm_action:
            return
        self.confirm_action = None
        self.prompt.pack_forget()
        self.footer_row.pack(fill="x")
        self._lock_controls()

    def _accept(self):
        if self.confirm_action:
            callback = self.confirm_action[3]
            self._dismiss()
            callback()

    def _game_edited(self, *_):
        self.status_var.set("等待扫描" if self.game_var.get().strip() else "等待配置")
        self.detail_var.set("扫描客户端以检查汉化状态" if self.game_var.get().strip() else "请选择 Arknights.exe")
        self.banner.itemconfigure(self.status_item, fill=COLORS["accent"])
