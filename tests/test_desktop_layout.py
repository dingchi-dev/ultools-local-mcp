"""Exercise native layouts with an invisible Tk window and a disposable policy."""

from __future__ import annotations

import tkinter as tk
from unittest.mock import patch

import pytest

from ultools import desktop, runtime
from ultools.desktop_model import Draft


@pytest.fixture(scope="module")
def tk_root():
    # Tk owns one Tcl interpreter for the life of this process's UI.
    root = tk.Tk()
    try:
        root.withdraw()
        root.overrideredirect(True)
        root.attributes("-alpha", 0.0)
        yield root
    finally:
        root.destroy()


@pytest.fixture
def app(tmp_path, monkeypatch, tk_root):
    monkeypatch.setenv("ULTOOLS_CONFIG", str(tmp_path / "test.yaml"))
    monkeypatch.setattr(runtime, "log_dir", lambda: tmp_path)
    runtime.save_config({"version": 1, "allowlist": []})
    window = desktop.Workbench(tk_root)
    tk_root.geometry("914x606+23000+23000")
    tk_root.deiconify()
    tk_root.update_idletasks()
    return window


def _controls(widget):
    for child in widget.winfo_children():
        if isinstance(child, (tk.Button, tk.Label)):
            yield child
        yield from _controls(child)


def test_minimum_size(app, tmp_path):
    """Five pages in Chinese and English under three different editing states."""
    for english in (False, True):
        app.en = english
        for state in ("empty", "full", "dirty"):
            cfg = {"version": 1, "allowlist": []}
            if state != "empty":
                cfg.update(allowlist=[str(tmp_path)], denylist=[str(tmp_path / "private")])
            app.draft = Draft(cfg)
            if state == "dirty":
                app.draft.toggle("ult_fs_write_text_new")
            for page in range(len(desktop.PAGES)):
                app.navigate(page)
                app.root.update_idletasks()
                assert (app.save_btn["state"] == "normal") == (state == "dirty")
                for widget in _controls(app.root):
                    context = (english, state, page, widget["text"])
                    assert widget.winfo_width() + 1 >= widget.winfo_reqwidth(), context
                    assert widget.winfo_height() + 1 >= widget.winfo_reqheight(), context


def test_save_reload_and_switch_language(app, tmp_path):
    app.navigate(1)
    with patch.object(desktop.filedialog, "askdirectory", return_value=str(tmp_path)):
        app.add("allowlist")
    app.navigate(2)
    app.toggle("ult_fs_write_text_new")
    app.language()
    assert app.en and app.draft.dirty and runtime.read_config()["allowlist"] == []
    app.save()
    app.reload()
    assert app.draft.folders("allowlist") == [str(tmp_path)]
    assert not app.draft.enabled("ult_fs_write_text_new")
    assert not app.draft.dirty
    for key in ("JSON", "Codex", "VS Code"):
        app.select_format(key)
        assert app.connection == key


def test_display_invalid_policy_without_overwriting(app):
    runtime.config_path().write_text("allowlist: [", encoding="utf8")
    app.reload()
    assert app.load_error
    app.save()
    assert runtime.config_path().read_text(encoding="utf8") == "allowlist: ["


def test_connection_result_survives_tab_change(app, monkeypatch):
    async def probe(_params):
        return desktop.Probe("2.0.0", "3.12", 12, True, False, ())

    monkeypatch.setattr(desktop, "probe_server", probe)
    app.check()
    app.navigate(3)

    def ready():
        if app.running:
            app.root.after(20, ready)
        else:
            app.root.quit()

    app.root.after(20, ready)
    deadline = app.root.after(5000, app.root.quit)
    app.root.mainloop()
    app.root.after_cancel(deadline)
    assert app.success and app.success.tools == 12
    assert app.page == 3
    app.navigate(0)
    assert any("连接成功" in btn["text"] for btn in _controls(app.root))
