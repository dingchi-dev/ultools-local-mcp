"""Render the actual offscreen Tk widget tree with example data.

Run from the repo on Windows with Pillow and FFmpeg installed. No screen capture
and no access to an existing policy, audit directory or client configuration.
"""
from __future__ import annotations

from functools import lru_cache
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk
from tkinter.font import Font
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont

from ultools import desktop as ui, runtime


@lru_cache
def font(size: int, bold: bool = False, code: bool = False):
    folder = Path(os.environ["WINDIR"]) / "Fonts"
    family = "consola.ttf" if code else ("msyhbd.ttc" if bold else "msyh.ttc")
    return ImageFont.truetype(str(folder / family), size)


def frame(root: tk.Tk, target: Path):
    """Reconstruct the Tk display list. Native PrintWindow omits ttk children."""
    root.update_idletasks()
    root.update()
    image = Image.new("RGB", (root.winfo_width(), root.winfo_height()), ui.BG)
    draw = ImageDraw.Draw(image)

    def paint(widget):
        x = widget.winfo_rootx() - root.winfo_rootx()
        y = widget.winfo_rooty() - root.winfo_rooty()
        w, h = widget.winfo_width(), widget.winfo_height()
        area = (x, y, x + w - 1, y + h - 1)

        def fill(color):
            draw.rectangle(area, fill=color)

        if isinstance(widget, tk.Frame):
            fill(widget["bg"])
        elif isinstance(widget, tk.Canvas):
            for item in widget.find_all():
                a, b, c, d = widget.coords(item)
                draw.line((x + a, y + b, x + c, y + d), fill=widget.itemcget(item, "fill"), width=6)
        elif isinstance(widget, (tk.Button, tk.Label, tk.Entry)):
            is_entry = isinstance(widget, tk.Entry)
            fill(widget["readonlybackground"] if is_entry else widget["bg"])
            text = widget.get() if is_entry else widget["text"]
            style = Font(root=root, font=widget["font"])
            code = style.cget("family") == ui.MONO and text.isascii()
            face = font(abs(style.cget("size")), style.cget("weight") == "bold", code)
            ink = widget["disabledforeground"] if widget["state"] == "disabled" else widget["fg"]
            align = "w" if is_entry else widget["anchor"]
            start = x + (int(str(widget["padx"])) if not is_entry else 0)
            if align == "center":
                start = x + (w - draw.textlength(text, font=face)) / 2
            draw.text((start, y + h // 2), text, fill=ink, font=face, anchor="lm")
        elif isinstance(widget, tk.Listbox):
            fill(widget["bg"])
            for idx, line in enumerate(widget.get(0, "end")):
                draw.text((x + 5, y + 4 + idx * 24), line, font=font(14), fill=widget["fg"])
        elif isinstance(widget, tk.Text):
            fill(widget["bg"])
            for idx, line in enumerate(widget.get("1.0", "end-1c").splitlines()):
                draw.text((x, y + idx * 22), line, font=font(14, code=True), fill=widget["fg"])
        elif isinstance(widget, ttk.Treeview):
            fill(ui.PAPER)
            draw.rectangle((x, y, x + w, y + 29), fill="#e5edef")
            for column in widget["columns"]:
                cx = widget.bbox(widget.get_children()[0], column)[0]
                title = widget.heading(column)["text"]
                draw.text((x + cx + 5, y + 5), title, font=font(12, True), fill=ui.DIM)
            for item in widget.get_children():
                bounds = widget.bbox(item)
                if not bounds or bounds[1] + bounds[3] > h:
                    continue
                _, row_y, _, row_h = bounds
                tag = widget.item(item, "tags")[0]
                color = {"failed": "#fff2ed", "stripe": "#f5f8fa", "plain": ui.PAPER}[tag]
                draw.rectangle((x, y + row_y, x + w, y + row_y + row_h - 1), fill=color)
                for column, text in zip(widget["columns"], widget.item(item, "values")):
                    cx = widget.bbox(item, column)[0]
                    draw.text((x + cx + 5, y + row_y + 5), str(text), font=font(13),
                              fill=ui.RED if tag == "failed" else ui.INK)
        elif isinstance(widget, ttk.Scrollbar):
            fill("#e6edef")
        else:
            raise TypeError(type(widget).__name__)
        for child in widget.winfo_children():
            if child.winfo_ismapped():
                paint(child)

    for child in root.winfo_children():
        paint(child)
    image.save(target)


def demo(folder: Path):
    cfg = folder / "policy.local.yaml"
    demo_folder = r"D:\Demo\Workshop"
    info = {"command": r"D:\Demo\ULTools\.venv\Scripts\python.exe",
            "args": ["-m", "ultools.mcp_server"],
            "env": {"PYTHONUTF8": "1", "ULTOOLS_CONFIG": r"D:\Demo\ULTools\config\policy.local.yaml"}}
    history = [
        ("ult_fs_list", True, 4), ("ult_fs_read_text", False, 1), ("ult_fs_search", True, 12),
        ("ult_office_excel_read", True, 38), ("ult_fs_tree", True, 15), ("ult_health", True, 9),
    ]
    entries = [
        json.dumps({"ts": f"2026-01-10T10:2{i}:00", "tool": name, "ok": ok,
                    "client": "mcp-stdio", "duration_ms": ms, "error_code": "" if ok else "E_PATH_DENIED"})
        for i, (name, ok, ms) in enumerate(history)
    ]
    with (patch.object(runtime, "config_path", return_value=cfg),
          patch.object(runtime, "log_dir", return_value=folder),
          patch.object(runtime, "client_config", return_value=info)):
        runtime.save_config({"version": 1, "allowlist": [], "denylist": [], "disabled_tools": []})
        root = tk.Tk()
        root.withdraw()
        try:
            app = ui.Workbench(root)
            root.geometry("1080x680+23000+23000")
            root.deiconify()
            index = 0

            def snap():
                nonlocal index
                app.status.set("演示环境    /    示例数据    ·    Demo workspace with sample data")
                frame(root, folder / f"{index:02d}.bmp")
                index += 1

            snap()
            app.navigate(1)
            with patch.object(ui.filedialog, "askdirectory", return_value=demo_folder):
                app.add("allowlist")
            with patch.object(ui.filedialog, "askdirectory", return_value=demo_folder + r"\Private"):
                app.add("denylist")
            snap()
            app.navigate(2)
            app.toggle("ult_fs_write_text_new")
            snap()
            app.save()
            app.navigate(4)
            app.select_format("Codex")
            snap()
            (folder / "audit-2026-01-10.jsonl").write_text("\n".join(entries), encoding="utf8")
            app.navigate(3)
            snap()
            app.navigate(0)
            snap()
            app.language()
            snap()
        finally:
            root.destroy()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="ultools-desktop-") as directory:
        location = Path(directory)
        demo(location)
        out = Path(__file__).resolve().with_name("demo.gif")
        subprocess.run([
            "ffmpeg", "-v", "error", "-y", "-framerate", "1/3", "-i", str(location / "%02d.bmp"),
            "-filter_complex", "split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=none",
            "-loop", "0", str(out),
        ], check=True)
