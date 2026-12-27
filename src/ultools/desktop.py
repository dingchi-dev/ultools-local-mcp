"""ULTools desktop policy editor. Local Tk windows only, no web service."""

from __future__ import annotations

import asyncio
import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

from . import __version__, registry, runtime
from .desktop_model import ChangedOnDisk, Draft, Probe, probe_server, recent_activity, snippet

NAVY, ACTIVE, BG = "#112535", "#224154", "#eff3f5"
PAPER, INK, DIM = "#ffffff", "#152d3c", "#52697a"
TEAL, MINT, SUN, RED = "#007367", "#87ecd1", "#ffd281", "#a93c29"
FONT, MONO = "Microsoft YaHei UI", "Cascadia Mono"
PAGES = (
    ("工作台", "Overview"), ("文件夹", "Folders"), ("工具权限", "Tools"),
    ("操作记录", "Activity"), ("接入客户端", "Connect"),
)
TOOL_LABELS = {
    "ult_health": ("环境自检", "Health check"),
    "ult_fs_list": ("列出目录", "List directory"),
    "ult_fs_stat": ("查看属性", "File details"),
    "ult_fs_read_text": ("读取文本", "Read text"),
    "ult_fs_write_text_new": ("新建文本", "Create text"),
    "ult_office_excel_read": ("读取 Excel", "Read Excel"),
    "ult_office_word_read": ("读取 Word", "Read Word"),
    "ult_fs_search": ("查找文件", "Find files"),
    "ult_fs_read_chunk": ("分段读取", "Read chunk"),
    "ult_pdf_read": ("读取 PDF", "Read PDF"),
    "ult_office_pptx_read": ("读取 PPTX", "Read PPTX"),
    "ult_fs_tree": ("目录树", "Folder tree"),
}


def label(parent, text, fg=INK, size=14, *, bold=False, mono=False, **kw):
    return tk.Label(parent, text=text, bg=parent["bg"], fg=fg, anchor="w", padx=0, pady=0,
                    font=(MONO if mono else FONT, -size, "bold" if bold else "normal"), **kw)


def button(parent, text, command, *, bg="#e3ecef", fg=INK, **kw):
    return tk.Button(parent, text=text, bg=bg, fg=fg, command=command, padx=14, pady=6,
                     anchor="center", bd=0, relief="flat", cursor="hand2", font=(FONT, -13, "bold"),
                     disabledforeground="#94a4af", highlightthickness=0,
                     activebackground="#bae8dd", activeforeground=INK, **kw)


class Workbench:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.en = False
        self.page = 0
        self.connection = "JSON"
        self.running = False
        self.success: Probe | None = None
        self.checked = ""
        self.hint = ""
        self.load_error = ""
        self.messages: queue.SimpleQueue[Probe | str] = queue.SimpleQueue()
        root.title(f"ULTools    ·    {__version__}")
        root.configure(bg=BG)
        root.geometry("1080x680")
        root.minsize(914, 606)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Control-s>", lambda _: self.save())
        root.bind("<F5>", lambda _: self.reload())
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Treeview", background=PAPER, fieldbackground=PAPER, foreground=INK,
                        rowheight=29, font=(FONT, -13), borderwidth=0)
        style.configure("Treeview.Heading", background="#e5edef", foreground=DIM,
                        font=(FONT, -12, "bold"), relief="flat", padding=(5, 6))
        style.map("Treeview", background=[("selected", TEAL)], foreground=[("selected", PAPER)])
        self.reload(first=True)

    def tr(self, zh: str, en: str) -> str:
        return en if self.en else zh

    def reload(self, first=False):
        if self.running:
            return
        if not first and self.draft.dirty and not messagebox.askyesno(
            "ULTools", self.tr("放弃未保存的修改并重新载入？", "Discard edits and reload?"),
            parent=self.root,
        ):
            return
        self.hint = self.load_error = ""
        self.success = None
        self.checked = ""
        try:
            self.draft = Draft(runtime.read_config())
        except (ValueError, OSError) as exc:
            self.load_error = str(exc)
            self.draft = Draft({})
        self.render()

    def close(self):
        if self.running:
            messagebox.showinfo("ULTools", self.tr("请稍候，正在关闭临时测试连接。",
                                                   "Please wait for the test connection to close."),
                                parent=self.root)
        elif not self.draft.dirty or messagebox.askyesno(
            "ULTools", self.tr("放弃未保存的修改并关闭？", "Discard unsaved changes and quit?"),
            parent=self.root,
        ):
            self.root.destroy()

    def save(self):
        if not self.draft.dirty or self.load_error or self.running:
            return
        try:
            self.draft.save()
        except ChangedOnDisk:
            messagebox.showwarning("ULTools", self.tr("策略已被外部更新，请重新载入后再编辑。",
                                                       "Policy changed on disk. Reload before editing."),
                                   parent=self.root)
            return
        except (ValueError, OSError) as exc:
            messagebox.showerror("ULTools", str(exc), parent=self.root)
            return
        self.hint = self.tr("已保存，请重启客户端里的 MCP 服务。", "Saved. Restart MCP in your client.")
        self.success = None
        self.checked = ""
        self.render()

    def navigate(self, page):
        self.page = page
        self.hint = ""
        self.render()

    def language(self):
        self.en = not self.en
        self.navigate(self.page)

    def render(self):
        for child in self.root.winfo_children():
            child.destroy()
        side = tk.Frame(self.root, bg=NAVY, width=188)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        brand = tk.Frame(side, bg=NAVY)
        brand.pack(fill="x", padx=20, pady=(29, 0))
        mark = tk.Canvas(brand, width=34, height=36, highlightthickness=0, bg=NAVY)
        mark.pack(side="left")
        for x, y, length, color in [(3, 6, 18, MINT), (13, 14, 15, MINT), (23, 5, 15, SUN)]:
            mark.create_line(x, y, x, y + length, width=6, fill=color, capstyle="round")
        label(brand, "ULTools", PAPER, 23, bold=True).pack(side="left", padx=6)
        label(side, "LOCAL   /   MCP", "#9eb8c4", 12, mono=True).pack(anchor="w", padx=23, pady=(8, 31))
        for i, title in enumerate(PAGES):
            active = i == self.page
            row = tk.Frame(side, bg=ACTIVE if active else NAVY)
            row.pack(fill="x", padx=12, pady=2)
            tk.Frame(row, bg=MINT if active else NAVY, width=3).pack(side="left", fill="y")
            nav = button(row, f"0{i + 1}     {self.tr(*title)}", lambda idx=i: self.navigate(idx),
                         bg=row["bg"], fg=MINT if active else "#ddedef")
            nav.configure(anchor="w", pady=12)
            nav.pack(fill="x")
        label(side, f"v{__version__}   /   stdio", "#a2c1d1", 12, mono=True).pack(
            side="bottom", anchor="w", padx=22, pady=(12, 20))
        button(side, self.tr("English", "简体中文"), self.language, bg=ACTIVE, fg=PAPER).pack(
            side="bottom", fill="x", padx=20)
        main = tk.Frame(self.root, bg=BG)
        main.pack(side="left", fill="both", expand=True)
        top = tk.Frame(main, bg=BG)
        top.pack(fill="x", padx=26, pady=(20, 15))
        label(top, self.tr(*PAGES[self.page]), size=24, bold=True).pack(side="left")
        dirty = self.draft.dirty
        self.save_btn = button(top, self.tr("保存策略", "Save policy"), self.save,
                               bg=TEAL if dirty else "#e0e7eb", fg=PAPER)
        self.save_btn.pack(side="right")
        if not dirty or self.running:
            self.save_btn.configure(state="disabled")
        button(top, self.tr("重新载入", "Reload"), self.reload, bg=PAPER,
               state="disabled" if self.running else "normal").pack(side="right", padx=10)
        label(top, self.tr("未保存", "Unsaved") if dirty else self.tr("本地策略", "Local policy"),
              RED if dirty else DIM, 13).pack(side="right", padx=6)
        try:
            path = str(runtime.config_path())
        except ValueError:
            path = "ULTOOLS_CONFIG"
        self.status = tk.StringVar(value=self.hint or path)
        footer = tk.Entry(main, textvariable=self.status, state="readonly", readonlybackground=BG,
                          relief="flat", fg=TEAL if self.hint else DIM, font=(FONT, -12))
        footer.pack(side="bottom", fill="x", padx=26, pady=(10, 14))
        self.body = tk.Frame(main, bg=BG)
        self.body.pack(fill="both", expand=True, padx=26)
        if self.load_error:
            box = tk.Frame(self.body, bg=PAPER, padx=25, pady=22)
            box.pack(fill="x")
            label(box, self.tr("无法读取策略", "Could not load policy"), RED, 19, bold=True).pack(anchor="w")
            label(box, self.load_error, DIM, wraplength=600, justify="left").pack(anchor="w", pady=15)
            label(box, self.tr("请修复底部路径中的文件，再重新载入。",
                               "Check the file below and reload."), DIM).pack(anchor="w")
            return
        (self.home, self.folders, self.permissions, self.activity, self.connect)[self.page]()

    def note(self, zh, en):
        label(self.body, self.tr(zh, en), DIM, 13).pack(anchor="w", pady=(0, 15))

    def home(self):
        tr = self.tr
        hero = tk.Frame(self.body, bg=ACTIVE, padx=22, pady=18)
        hero.pack(fill="x")
        button(hero, tr("测试连接", "Test connection"), self.check, bg=MINT, fg=NAVY,
               state="disabled" if self.running or self.draft.dirty else "normal").pack(side="right")
        if self.running:
            title, detail = tr("正在连接…", "Connecting…"), "initialize   /   tools/list   /   ult_health"
        elif self.success:
            p = self.success
            title = tr("连接成功", "Test passed") if p.configured and p.workspace_ready and not p.missing else tr(
                "连接成功，环境待检查", "Connected · Check setup")
            detail = f"{self.checked}    /    Python {p.python}    /    {p.tools} tools    /    v{p.version}"
            if p.missing:
                detail = tr("缺少依赖  ", "Missing  ") + ", ".join(p.missing)
            elif not p.configured:
                detail = tr("未加载策略，请核对文件路径。", "Policy not loaded. Check the file path.")
            elif not p.workspace_ready:
                detail = tr("首个工作目录未设置或不存在，请检查文件夹。", "First allowed folder missing. Check Folders.")
        elif self.checked:
            title = tr("连接未通过", "Test failed")
            detail = self.checked + tr("  ·  请检查安装环境和服务日志。", "  ·  Check the install and service logs.")
        else:
            title = tr("本地连接自检", "Local connection test")
            detail = tr("临时启动 MCP 并调用健康检查，结束后自动关闭。",
                        "Start a local MCP session, check its health, then close it.")
        if self.draft.dirty and not self.running:
            title = tr("有未保存的更改", "Changes pending")
            detail = tr("保存或重新载入后再测试。", "Save or reload before testing.")
        label(hero, title, PAPER, 21, bold=True).pack(anchor="w")
        label(hero, detail, "#c0d8e2", 13).pack(anchor="w", pady=(7, 0))
        counts = tk.Frame(self.body, bg=BG)
        counts.pack(fill="x", pady=14)
        total = len(registry.names())
        cards = [
            (tr("允许文件夹", "Allowed folders"), str(len(self.draft.folders("allowlist"))), TEAL, 1),
            (tr("拒绝文件夹", "Denied folders"), str(len(self.draft.folders("denylist"))), RED, 1),
            (tr("启用工具", "Enabled tools"), f"{sum(map(self.draft.enabled, registry.names()))} / {total}", INK, 2),
        ]
        for i, (text, number, color, target) in enumerate(cards):
            counts.columnconfigure(i, weight=1, uniform="stats")
            card = tk.Frame(counts, bg=PAPER, padx=16, pady=11)
            card.grid(row=0, column=i, sticky="nsew", padx=(0, 12 if i != 2 else 0))
            button(card, "→", lambda pg=target: self.navigate(pg), bg=PAPER, fg=TEAL).pack(side="right")
            label(card, text, DIM, 13).pack(anchor="w")
            label(card, number, color, 24, bold=True).pack(anchor="w", pady=(2, 0))
        if not self.draft.folders("allowlist"):
            intro = tk.Frame(self.body, bg="#fff3d8", padx=14, pady=6)
            intro.pack(fill="x", pady=(0, 12))
            label(intro, tr("尚未开放文件访问。请先添加一个专用文件夹。",
                            "Files are blocked. Add a dedicated folder to begin."), "#80531d", 13).pack(side="left")
            button(intro, tr("添加文件夹", "Add folder"), lambda: self.navigate(1),
                   bg="#fff3d8", fg="#80531d").pack(side="right")
        self.activity(compact=True)

    def check(self):
        if self.running or self.draft.dirty:
            return
        self.running = True
        self.render()
        params = runtime.client_config()

        def work():
            try:
                self.messages.put(asyncio.run(probe_server(params)))
            except Exception as exc:
                self.messages.put(type(exc).__name__)

        threading.Thread(target=work, daemon=True).start()
        self.root.after(100, self.poll)

    def poll(self):
        try:
            answer = self.messages.get_nowait()
        except queue.Empty:
            self.root.after(100, self.poll)
            return
        self.running = False
        self.success = answer if isinstance(answer, Probe) else None
        self.checked = datetime.now().strftime("%H:%M:%S") if self.success else str(answer)
        self.render()

    def folders(self):
        tr = self.tr
        self.note("拒绝规则优先。建议只开放专用文件夹，读取的内容可能会被客户端发送到云端。",
                  "Deny rules win. Allow a dedicated folder only. Clients may send file contents to the cloud.")
        # Each list has independent native selection and a horizontal scrollbar.
        for index, key in enumerate(("allowlist", "denylist")):
            panel = tk.Frame(self.body, bg=PAPER, padx=15, pady=12)
            panel.pack(fill="both", expand=True, pady=(0 if index == 0 else 12, 0))
            head = tk.Frame(panel, bg=PAPER)
            head.pack(fill="x", pady=(0, 8))
            color = RED if index else TEAL
            paths = self.draft.folders(key)
            name = tr("拒绝访问", "Deny access") if index else tr("允许访问", "Allow access")
            label(head, f"{name}    /    {len(paths)}", color, 16, bold=True).pack(side="left")
            box = tk.Listbox(panel, height=2, font=(FONT, -14), fg=INK, bd=0, bg="#f6f9fb",
                             selectforeground=PAPER, selectbackground=TEAL, exportselection=False,
                             highlightthickness=1, highlightbackground="#e5ebef", activestyle="none")
            button(head, tr("＋  添加", "+  Add"), lambda k=key: self.add(k),
                   bg=color, fg=PAPER).pack(side="right")
            button(head, tr("移出列表", "Remove"), lambda k=key, b=box: self.remove(k, b),
                   state="normal" if paths else "disabled").pack(side="right", padx=8)
            if not paths:
                label(panel, tr("此列表为空", "No folders yet"), DIM, 13).pack(anchor="w", pady=8)
                continue
            y = ttk.Scrollbar(panel, orient="vertical", command=box.yview)
            x = ttk.Scrollbar(panel, orient="horizontal", command=box.xview)
            box.configure(xscrollcommand=x.set, yscrollcommand=y.set)
            x.pack(side="bottom", fill="x")
            y.pack(side="right", fill="y")
            box.pack(side="left", fill="both", expand=True)
            box.insert("end", *paths)

    def add(self, key):
        path = filedialog.askdirectory(parent=self.root, mustexist=True,
                                       title=self.tr("选择本地文件夹", "Select a local folder"))
        if path:
            added = self.draft.add(key, path)
            self.hint = "" if added else self.tr("文件夹已在列表中。", "Folder already listed.")
            self.render()

    def remove(self, key, box):
        indices = box.curselection()
        if not indices:
            self.status.set(self.tr("请先选中要移出列表的文件夹。", "Select a folder first."))
            return
        self.draft.remove(key, indices[0])
        self.hint = ""
        self.render()

    def permissions(self):
        tr = self.tr
        self.note("点击开关修改权限。新建文本是唯一写入操作，不能覆盖已有文件。",
                  "Toggle tool access. Create text is the only write operation. It cannot overwrite files.")
        cards = tk.Frame(self.body, bg=BG)
        cards.pack(fill="both", expand=True)
        cards.columnconfigure((0, 1), weight=1, uniform="cards")
        for i, spec in enumerate(sorted(registry.all_specs(), key=lambda t: (t.group, t.name))):
            cards.rowconfigure(i // 2, weight=1, uniform="tools")
            card = tk.Frame(cards, bg=PAPER, padx=14, pady=7)
            card.grid(row=i // 2, column=i % 2, sticky="nsew",
                      padx=(0 if not i % 2 else 5, 0 if i % 2 else 5), pady=4)
            name = spec.name
            fixed = name == "ult_health"
            enabled = self.draft.enabled(name)
            if fixed:
                label(card, tr("常开", "Always"), DIM, 13, bold=True).pack(side="right", padx=9)
            else:
                switch = button(card, tr("开启", "On") if enabled else tr("关闭", "Off"),
                                lambda n=name: self.toggle(n), bg=TEAL if enabled else "#e5ebef",
                                fg=PAPER if enabled else DIM, width=4)
                switch.pack(side="right")
            info = tk.Frame(card, bg=PAPER)
            info.pack(side="left")
            label(info, tr(*TOOL_LABELS.get(name, (name, name))) + "    ·    " + spec.risk,
                  RED if spec.risk == "L1" else INK, 14, bold=True).pack(anchor="w")
            label(info, name, DIM, 12, mono=True).pack(anchor="w", pady=(2, 0))

    def toggle(self, name):
        self.draft.toggle(name)
        self.hint = ""
        self.render()

    def activity(self, compact=False):
        tr = self.tr
        panel = tk.Frame(self.body, bg=PAPER, padx=16, pady=11)
        panel.pack(fill="both", expand=True)
        top = tk.Frame(panel, bg=PAPER)
        top.pack(fill="x", pady=(0, 8))
        label(top, tr("最近调用", "Latest calls") if compact else tr("最近 100 条", "Last 100 calls"),
              INK, 16, bold=True).pack(side="left")
        if compact:
            button(top, tr("全部记录 →", "View activity →"), lambda: self.navigate(3),
                   bg=PAPER, fg=TEAL).pack(side="right")
        else:
            button(top, tr("刷新", "Refresh"), self.render).pack(side="right")
            label(top, tr("不显示文件内容和参数", "File bodies and arguments omitted"),
                  DIM, 12).pack(side="right", padx=14)
        try:
            rows = recent_activity(runtime.log_dir(), limit=5 if compact else 100)
        except OSError:
            label(panel, tr("无法读取日志目录。", "Could not read log directory."), RED).pack()
            return
        if not rows:
            label(panel, tr("暂无调用记录。测试连接后在这里查看结果。",
                            "No calls yet. Run a connection test to see its result here."), DIM, 14).pack(expand=True)
            return
        columns = ("time", "tool", "result", "client", "duration")
        tree = ttk.Treeview(panel, columns=columns, show="headings", height=1, selectmode="browse")
        titles = [tr("时间", "Time"), tr("工具", "Tool"), tr("结果", "Result"),
                  tr("来源", "Source"), tr("耗时", "Time taken")]
        for column, title, width in zip(columns, titles, (116, 174, 156, 78, 72)):
            tree.column(column, width=width, minwidth=48, anchor="w")
            tree.heading(column, text=title, anchor="w")
        tree.tag_configure("failed", foreground=RED, background="#fff2ed")
        tree.tag_configure("stripe", background="#f5f8fa")
        for i, row in enumerate(rows):
            result = tr("成功", "OK") if row.ok else row.code or tr("失败", "Failed")
            tag = ("stripe" if i % 2 else "plain") if row.ok else "failed"
            tree.insert("", "end", values=(row.ts, row.tool, result, row.client,
                                          f"{row.duration} ms"), tags=(tag,))
        if not compact:
            bar = ttk.Scrollbar(panel, orient="vertical", command=tree.yview)
            bar.pack(side="right", fill="y")
            tree.configure(yscrollcommand=bar.set)
            tree.bind("<<TreeviewSelect>>",
                      lambda _: self.status.set("     /     ".join(map(str, tree.item(tree.focus(), "values")))))
        tree.pack(fill="both", expand=True)

    def connect(self):
        tr = self.tr
        self.note("先保存策略，再将片段合并到客户端配置并重启服务。复制不会修改客户端文件。",
                  "Save first. Merge the snippet with your client settings and restart MCP. Copying changes no files.")
        top = tk.Frame(self.body, bg=BG)
        top.pack(fill="x", pady=(0, 10))
        for key in ("JSON", "Codex", "VS Code"):
            active = self.connection == key
            button(top, key + ("  ·  TOML" if key == "Codex" else ""),
                   lambda k=key: self.select_format(k), bg=ACTIVE if active else PAPER,
                   fg=PAPER if active else DIM).pack(side="left", padx=(0, 6))
        data = snippet(runtime.client_config(), self.connection)
        button(top, tr("复制配置", "Copy snippet"), lambda: self.copy(data), bg=TEAL, fg=PAPER,
               state="disabled" if self.draft.dirty else "normal").pack(side="right")
        target = {"JSON": "mcpServers", "Codex": "~/.codex/config.toml", "VS Code": ".vscode/mcp.json"}
        pane = tk.Frame(self.body, bg=NAVY, padx=18, pady=15)
        pane.pack(fill="both", expand=True)
        label(pane, target[self.connection], MINT, 14, bold=True, mono=True).pack(anchor="w", pady=(0, 9))
        code = tk.Text(pane, bg=NAVY, fg="#e4edf0", font=(MONO, -14), spacing3=4,
                       wrap="char", padx=0, pady=0, relief="flat", highlightthickness=0,
                       height=5, width=40, selectbackground=TEAL)
        bar = ttk.Scrollbar(pane, orient="vertical", command=code.yview)
        code.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        code.insert("end", data)
        code.configure(state="disabled")
        code.pack(fill="both", expand=True)

    def select_format(self, key):
        self.connection = key
        self.navigate(4)

    def copy(self, data):
        self.root.clipboard_clear()
        self.root.clipboard_append(data)
        self.status.set(self.tr("已复制配置，请勿公开含本机路径的片段。", "Copied. Keep machine paths private."))


def main() -> int:
    root = tk.Tk()
    Workbench(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
