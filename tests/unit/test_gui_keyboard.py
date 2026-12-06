"""P-3b: the window works from the keyboard.

* Shortcuts: Ctrl+O opens the file picker, Ctrl+E opens the Export menu (only
  while Export is enabled), Ctrl+F focuses the filter; Cmd on macOS too, and
  both letter cases.
* The controls that were mouse-only are reachable with Tab and act on Enter,
  keypad Enter and Space: the recent-file rows of the start page, the "?" of
  the activity chart, the Slot toggle of a vehicle unit's dashboard and the
  Slot button of the day-detail window. Each shows where the focus is.

Every test drives the real window (skipped without a display).
"""
import os
import time
from pathlib import Path

import pytest

pytest.importorskip("tkinter")

import app.gui as gui  # noqa: E402
import app.gui_explorer_shell as shell  # noqa: E402
import app.theme as theme  # noqa: E402
from app.engine import TachoParser  # noqa: E402
from app.gui_keys import ACTIVATE_KEYS, FOCUS_RING, shortcut_sequences  # noqa: E402
from tests.unit.test_gui_summary_default import close, new_explorer  # noqa: E402
from tests.unit.test_theme_contrast import contrast_ratio  # noqa: E402
from tests.unit.gui_wait import wait_for_daily_summary  # noqa: E402

MOCK_DIR = Path(__file__).resolve().parents[2] / "tests" / "mock_data"

#: The real class: a test may replace ``gui.DayDetailWindow`` with a recorder,
#: and the fixture's teardown runs before that replacement is undone.
DAY_DETAIL = gui.DayDetailWindow


@pytest.fixture
def explorer(monkeypatch):
    if not os.environ.get("DISPLAY"):
        pytest.skip("needs a display")
    app = new_explorer(monkeypatch)
    try:
        yield app
    finally:
        for window in list(DAY_DETAIL._open_windows.values()):
            try:
                window.destroy()
            except gui.tk.TclError:
                pass
        DAY_DETAIL._open_windows.clear()
        close(app)


def _focus(app, widget):
    """Give *widget* the keyboard focus (Xvfb has no window manager to do it)."""
    app.focus_force()
    widget.focus_set()
    app.update()


def _tab_chain(widget, limit=300):
    """Window names reachable from *widget* with Tab, as Tk computes them."""
    chain, current = [], str(widget)
    for _ in range(limit):
        current = str(widget.tk.call("tk_focusNext", current))
        if not current or current == str(widget) or current in chain:
            break
        chain.append(current)
    return chain


def _wait_for(app, predicate, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not predicate():
        app.update()
        time.sleep(0.01)
    assert predicate()


def _open_mock(app, name):
    path = MOCK_DIR / name
    if not path.is_file():
        pytest.skip(f"{name} is not generated (tests/integration/generate_mock_ddd.py)")
    app._parse_done(TachoParser(str(path)).parse(), str(path))
    # The render is scheduled, not immediate: wait until it has filled the
    # tree and finished, or a selection made now would be replaced by it.
    _wait_for(app, lambda: app.tree.get_children("") and not app._rendering)
    for _ in range(20):
        app.update()
    return path


def _nodes(tree, iid=""):
    for child in tree.get_children(iid):
        yield child
        yield from _nodes(tree, child)


def _select(app, predicate):
    """Select the first tree node for which *predicate(iid)* holds."""
    for iid in _nodes(app.tree):
        if predicate(iid):
            app.tree.see(iid)
            app.tree.selection_set(iid)
            app.tree.focus(iid)
            app.update()
            return iid
    pytest.skip("the mock has no such node")


def _is_day(app):
    return lambda iid: (app._payloads.get(iid) or [None])[0] == "__activity_chart__"


# ── shortcuts ─────────────────────────────────────────────────────────────

def test_the_shortcut_sequences_are_ctrl_everywhere_and_cmd_on_macos():
    assert shortcut_sequences("o", "linux") == ["<Control-o>", "<Control-O>"]
    assert shortcut_sequences("e", "win32") == ["<Control-e>", "<Control-E>"]
    assert shortcut_sequences("f", "darwin") == [
        "<Control-f>", "<Control-F>", "<Command-f>", "<Command-F>"]


@pytest.mark.parametrize("sequence", ["<Control-o>", "<Control-O>"])
def test_ctrl_o_opens_the_file_picker(explorer, monkeypatch, sequence):
    calls = []
    monkeypatch.setattr(gui.filedialog, "askopenfilename",
                        lambda **kwargs: calls.append(kwargs) or "")
    _focus(explorer, explorer.tree)
    explorer.tree.event_generate(sequence)
    explorer.update()
    assert len(calls) == 1


def test_ctrl_e_opens_the_export_menu_only_while_export_is_enabled(explorer, monkeypatch):
    posted = []
    monkeypatch.setattr(explorer.btn_export, "event_generate",
                        lambda sequence, **_kw: posted.append(sequence))
    _focus(explorer, explorer.tree)

    explorer.tree.event_generate("<Control-e>")        # no file: Export is disabled
    explorer.update()
    assert posted == []

    explorer.btn_export.config(state=gui.tk.NORMAL)
    explorer.tree.event_generate("<Control-e>")
    explorer.update()
    assert posted == ["<<Invoke>>"]
    assert explorer.focus_get() is explorer.btn_export
    # <<Invoke>> is what opens a ttk menubutton's menu, keyboard included.
    assert explorer.tk.call("bind", "TMenubutton", "<<Invoke>>")


@pytest.mark.parametrize("sequence", ["<Control-f>", "<Control-F>"])
def test_ctrl_f_focuses_the_filter(explorer, monkeypatch, sequence):
    """Ctrl+F as the user presses it (lowercase), and with Caps Lock on."""
    calls = []
    monkeypatch.setattr(explorer, "_focus_filter", lambda: calls.append("filter"))
    _focus(explorer, explorer.tree)
    explorer.tree.event_generate(sequence)
    explorer.update()
    assert calls == ["filter"]


@pytest.mark.parametrize("platform, modifier", [
    ("linux", "Control"), ("win32", "Control"), ("darwin", "Command"), ("darwin", "Control")])
def test_the_shortcuts_answer_the_lowercase_key_on_each_platform(monkeypatch, platform, modifier):
    """The keys a user presses: Ctrl+o/e/f, and Cmd+o/e/f on macOS.

    On X11 Tk reads "Command" as Mod1, so the macOS bindings are simulated by
    building the window with the macOS sequences.
    """
    if not os.environ.get("DISPLAY"):
        pytest.skip("needs a display")
    real = shortcut_sequences
    monkeypatch.setattr(shell, "shortcut_sequences", lambda key: real(key, platform))
    pressed = []
    for name in ("_shortcut_open", "_shortcut_export", "_shortcut_find"):
        monkeypatch.setattr(shell.ShellMixin, name,
                            lambda _self, _event=None, name=name: pressed.append(name) or "break")
    app = new_explorer(monkeypatch)
    try:
        _focus(app, app.tree)
        for key in "oef":
            app.tree.event_generate(f"<{modifier}-{key}>")
            app.update()
        assert pressed == ["_shortcut_open", "_shortcut_export", "_shortcut_find"]
    finally:
        close(app)


def _type_in_filter(app, text):
    """Show the table view and put *text* in its filter box, cursor at 0."""
    _open_mock(app, "mock_g2_card.ddd")
    entry = app.table.filter_entry
    for iid in _nodes(app.tree):
        if entry.winfo_ismapped():
            break
        app.tree.see(iid)
        app.tree.selection_set(iid)
        app.update()
    if not entry.winfo_ismapped():
        pytest.skip("no table view in the mock")
    app.table.filter_var.set(text)
    entry.icursor(0)
    _focus(app, entry)
    assert app.focus_get() is entry
    return entry


def test_ctrl_e_and_ctrl_f_stay_with_the_filter_box(explorer, monkeypatch):
    """In a text field, Ctrl+E and Ctrl+F are the field's (end of line, next
    character on Linux): they must not open the Export menu or refocus."""
    entry = _type_in_filter(explorer, "abc")
    posted, refocused = [], []
    monkeypatch.setattr(explorer.btn_export, "event_generate",
                        lambda sequence, **_kw: posted.append(sequence))
    monkeypatch.setattr(explorer, "_focus_filter", lambda: refocused.append(1))
    explorer.btn_export.config(state=gui.tk.NORMAL)

    entry.event_generate("<Control-e>")
    entry.event_generate("<Control-F>")
    explorer.update()

    assert posted == [] and refocused == []
    assert explorer.focus_get() is entry
    # The handlers return no "break": whatever the field binds to those keys
    # (end of line and next character with Tk's X11 bindings) still runs.
    event = type("Event", (), {"widget": entry})()
    assert explorer._shortcut_export(event) is None
    assert explorer._shortcut_find(event) is None


def test_ctrl_o_still_opens_a_file_from_the_filter_box(explorer, monkeypatch):
    entry = _type_in_filter(explorer, "abc")
    calls = []
    monkeypatch.setattr(gui.filedialog, "askopenfilename",
                        lambda **kwargs: calls.append(kwargs) or "")
    entry.event_generate("<Control-o>")
    explorer.update()
    assert len(calls) == 1


# ── recent files on the start page ────────────────────────────────────────

def test_a_recent_file_row_is_a_keyboard_button(explorer, monkeypatch, tmp_path):
    recent = tmp_path / "card.ddd"
    recent.write_bytes(b"synthetic")
    monkeypatch.setattr(shell, "saved_recent_files", lambda: [str(recent)])
    explorer._refresh_recent_files()
    explorer.update()
    row = explorer.recent_list.winfo_children()[0]
    name, directory = row.winfo_children()
    assert str(row) in _tab_chain(explorer), "Tab cannot reach the recent row"

    opened = []
    monkeypatch.setattr(explorer, "_start_parse", opened.append)
    _focus(explorer, explorer.tree)
    before = _geometry(row, name, directory)
    _focus(explorer, row)
    # The focused row shows the accent ring of the other keyboard buttons:
    # always drawn, in the page colour without focus, so nothing moves.
    assert int(row.cget("highlightthickness")) == FOCUS_RING
    assert str(row.cget("highlightcolor")) == theme.ACCENT
    assert str(row.cget("highlightbackground")) == theme.SURFACE
    assert contrast_ratio(theme.ACCENT, theme.SURFACE) >= 3      # WCAG 1.4.11
    assert _geometry(row, name, directory) == before
    # It is tinted too, and both texts stay readable on the tint.
    assert str(name.cget("background")) == theme.ACTIVE_BG
    assert contrast_ratio(theme.TEXT_SECONDARY, theme.ACTIVE_BG) >= 4.5
    assert str(directory.cget("foreground")) == theme.TEXT_SECONDARY
    for sequence in ACTIVATE_KEYS:
        row.event_generate(sequence)
        explorer.update()
    assert opened == [str(recent)] * len(ACTIVATE_KEYS)

    _focus(explorer, explorer.tree)
    assert str(name.cget("background")) == theme.SURFACE
    assert str(directory.cget("foreground")) == theme.SLATE
    assert _geometry(row, name, directory) == before


def _geometry(*widgets):
    return [(w.winfo_x(), w.winfo_y(), w.winfo_width(), w.winfo_height()) for w in widgets]


# ── the "?" of the activity chart ─────────────────────────────────────────

def test_the_chart_help_button_opens_the_day_detail_from_the_keyboard(explorer, monkeypatch):
    _open_mock(explorer, "mock_g2_card.ddd")
    _select(explorer, _is_day(explorer))
    chart = explorer.activity_chart
    _wait_for(explorer, lambda: chart.winfo_manager() and chart._open_detail)
    button = chart.detail_btn
    assert str(button) in _tab_chain(explorer), "Tab cannot reach the ?"
    assert int(button.cget("highlightthickness")) > 0
    assert str(button.cget("highlightcolor")) == theme.ACCENT

    opened = []
    monkeypatch.setattr(gui, "DayDetailWindow",
                        lambda *args, **kwargs: opened.append(args[1]))
    _focus(explorer, button)
    for sequence in ACTIVATE_KEYS:
        button.event_generate(sequence)
        explorer.update()
    assert len(opened) == len(ACTIVATE_KEYS) and opened[0] == chart._day


# ── Slot controls of a vehicle-unit file ─────────────────────────────────
# The generated VU mocks carry no activity, so these two build a vehicle-unit
# day from synthetic changes on both slots.

VU_DAY = {"date": "01/05/2025", "changes": [
    {"activity": "REST", "time": "00:00", "slot": "First"},
    {"activity": "DRIVE", "time": "08:00", "slot": "First"},
    {"activity": "REST", "time": "12:00", "slot": "First"},
    {"activity": "REST", "time": "00:00", "slot": "Second"},
    {"activity": "WORK", "time": "09:00", "slot": "Second"},
    {"activity": "REST", "time": "11:00", "slot": "Second"},
]}


def test_the_dashboard_slot_toggle_answers_enter(explorer):
    explorer._show_daily_summary([VU_DAY], {"metadata": {"is_vu": True}})
    wait_for_daily_summary(explorer)
    toggle = explorer._slot_toggle_button
    assert str(toggle) in _tab_chain(explorer), "Tab cannot reach the Slot toggle"
    assert str(toggle.cget("highlightcolor")) == theme.ACCENT
    before = explorer._vu_slot_filter if hasattr(explorer, "_vu_slot_filter") else "Slot 1"
    _focus(explorer, toggle)
    toggle.event_generate("<Return>")
    wait_for_daily_summary(explorer)
    assert explorer._vu_slot_filter != before
    # The toggle is rebuilt with the dashboard: the new one answers too.
    toggle = explorer._slot_toggle_button
    _focus(explorer, toggle)
    toggle.event_generate("<KP_Enter>")
    wait_for_daily_summary(explorer)
    assert explorer._vu_slot_filter == before


def test_the_day_detail_slot_button_answers_the_keyboard(explorer):
    window = gui.DayDetailWindow(explorer, VU_DAY["date"], VU_DAY["changes"], 0, 6, "",
                                 {}, [], [], [], {}, is_vu=True)
    window.update()
    button = window._slot_btn
    assert button is not None, "a VU day detail has a Slot button"
    assert str(button) in _tab_chain(window), "Tab cannot reach the Slot button"
    assert str(button.cget("highlightcolor")) == theme.ACCENT
    start = window._current_slot
    window.focus_force()
    button.focus_set()
    window.update()
    for expected, sequence in zip((3 - start, start, 3 - start), ACTIVATE_KEYS, strict=True):
        button.event_generate(sequence)
        window.update()
        assert window._current_slot == expected, sequence
