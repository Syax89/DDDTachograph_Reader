"""Clearing the history of recent files (F03).

The paths of the recent files often name a driver, a card or a plate, so the
start page has a "Clear recent files" link under the list:

* it forgets every stored path, the hidden ones too (a drive not mounted);
* it keeps the other settings (language, translate file contents);
* it hides the list at once, asks nothing, and gives the keyboard focus to the
  open button;
* it is a keyboard link: Tab reaches it, Enter, keypad Enter and Space press it;
* a settings file that cannot be written keeps the history and says so.

``tests/unit/conftest.py`` pins the settings file to a per-test temporary path.
Synthetic paths only.
"""
import json
import os

import pytest

import app.i18n as i18n

pytest.importorskip("tkinter")

import app.gui as gui  # noqa: E402
from app.gui_keys import ACTIVATE_KEYS  # noqa: E402
from tests.unit.test_empty_state import (  # noqa: E402
    CATALOG_DIR, LONG_STRING_LANGUAGES, MINIMUM_SIZE, close, new_explorer)
from tests.unit.test_gui_keyboard import _focus, _tab_chain  # noqa: E402


def _settings():
    with open(i18n.settings_path(), encoding="utf-8") as handle:
        return json.load(handle)


# ── the settings file ──────────────────────────────────────────────────────

def test_clearing_forgets_every_path_and_keeps_the_other_settings():
    assert i18n.save_language("it")
    assert i18n.save_translate_data(True)
    for name in ("a.ddd", "b.ddd", "c.ddd"):
        assert i18n.add_recent_file(f"/synthetic/{name}")

    assert i18n.clear_recent_files() is True

    assert i18n.saved_recent_files() == []
    assert i18n.RECENT_FILES_KEY not in _settings()
    assert i18n.saved_language() == "it"
    assert i18n.saved_translate_data() is True


def test_clearing_without_a_history_writes_nothing():
    assert i18n.clear_recent_files() is True
    assert not os.path.exists(i18n.settings_path())


def test_a_failed_write_keeps_the_history(monkeypatch):
    assert i18n.add_recent_file("/synthetic/kept.ddd")

    def boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    assert i18n.clear_recent_files() is False
    assert i18n.saved_recent_files() == [os.path.abspath("/synthetic/kept.ddd")]


# ── the start page ─────────────────────────────────────────────────────────

@pytest.fixture
def explorer(monkeypatch):
    app = new_explorer(monkeypatch)
    gui.messagebox.calls.clear()      # the recorder's list is shared by its class
    try:
        yield app
    finally:
        close(app)


def _remember(tmp_path, *names):
    paths = []
    for name in names:
        path = tmp_path / name
        path.write_bytes(b"\x00")
        assert i18n.add_recent_file(str(path))
        paths.append(path)
    return paths


def _show(app):
    app._refresh_recent_files()
    app.update()


def test_the_link_sits_under_the_list_and_clears_it(explorer, tmp_path):
    _remember(tmp_path, "first.ddd", "second.ddd")
    assert i18n.add_recent_file(str(tmp_path / "on-a-drive-not-mounted.ddd"))
    _show(explorer)
    link = explorer.recent_clear
    assert link.winfo_manager() and link.master is explorer.recent_section
    assert link.cget("text") == i18n._("Clear recent files")
    assert link.winfo_y() > explorer.recent_list.winfo_y()

    link.event_generate("<Button-1>")
    explorer.update()

    assert i18n.saved_recent_files() == [], "the hidden path must go too"
    assert not explorer.recent_section.winfo_manager()
    assert explorer.recent_list.winfo_children() == []
    assert gui.messagebox.calls == [], "nothing is asked"


def test_the_link_is_a_keyboard_control(explorer, tmp_path):
    for sequence in ACTIVATE_KEYS:
        _remember(tmp_path, "card.ddd")
        _show(explorer)
        link = explorer.recent_clear
        assert str(link) in _tab_chain(explorer.btn_open_empty)
        _focus(explorer, link)
        link.event_generate(sequence)
        explorer.update()
        assert i18n.saved_recent_files() == [], sequence
        assert not explorer.recent_section.winfo_manager(), sequence
        # The link is hidden with the list: the focus goes to the open button.
        assert explorer.focus_get() is explorer.btn_open_empty, sequence


def test_a_settings_file_that_cannot_be_written_keeps_the_list(explorer, tmp_path,
                                                               monkeypatch):
    kept = _remember(tmp_path, "kept.ddd")[0]
    _show(explorer)

    def boom(*_args, **_kwargs):
        raise OSError("read-only")

    monkeypatch.setattr(os, "replace", boom)
    explorer.recent_clear.event_generate("<Button-1>")
    explorer.update()

    assert i18n.saved_recent_files() == [str(kept)]
    assert explorer.recent_section.winfo_manager()
    assert len(explorer.recent_list.winfo_children()) == 1
    assert [name for name, _args in gui.messagebox.calls] == ["showwarning"]
    assert gui.messagebox.calls[0][1][1] == i18n._(
        "The list of recent files could not be cleared: the settings file "
        "cannot be written.")


@pytest.mark.parametrize("code", LONG_STRING_LANGUAGES)
def test_the_translated_link_fits_the_minimum_window(monkeypatch, tmp_path, code):
    if not (CATALOG_DIR / code / "LC_MESSAGES" / "tacho.mo").exists():
        pytest.skip(f"catalog {code!r} is not built in this checkout")
    assert i18n.save_language(code)
    _remember(tmp_path, "card.ddd")
    app = new_explorer(monkeypatch)
    try:
        app.geometry(MINIMUM_SIZE)
        app.update()
        link = app.recent_clear
        assert link.cget("text") == i18n._("Clear recent files") != "Clear recent files"
        assert link.winfo_reqwidth() <= app.empty_state.master.winfo_width()
    finally:
        close(app)
