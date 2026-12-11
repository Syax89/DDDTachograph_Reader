"""The status bar, its integrity link and the results' note never leave the window.

The Reg. 561/2006 panel (P-5) grows with its text, up to
``PANEL_MAX_LINES``; on a short window it keeps ``PANEL_COMPACT_LINES`` and
scrolls, so the table keeps rows to show. A tall panel must shrink the table, never push the status
bar — and its link to the integrity warnings — or the note under the results
(P5-11 and its link, P-2b) out of the window. Checked at the window's minimum size and at 860 px of height,
with the panel at its tallest. Synthetic data only.
"""
import time
from pathlib import Path

import pytest

pytest.importorskip("tkinter")

import tkinter as tk

import app.engine as engine
import app.gui as gui
import app.gui_regulation as reg
import app.gui_explorer_regulation as regulation_view
from tests.unit import regulation_561_samples as samples
from tests.unit.test_regulation_561 import make_days
from tests.unit.test_regulation_561_split import CASE_C
from tests.unit.gui_wait import wait_for_daily_summary  # noqa: E402

MOCK = Path(__file__).resolve().parents[1] / "mock_data" / "mock_g1_card.ddd"


@pytest.fixture(scope="module")
def explorer():
    if not MOCK.is_file():
        pytest.skip("mock_g1_card.ddd is not generated")

    class Quiet:
        def __getattr__(self, _name):
            return lambda *a, **k: None
    saved = gui.messagebox
    gui.messagebox = Quiet()
    try:
        app = gui.TachoExplorer()
    except tk.TclError:
        gui.messagebox = saved
        pytest.skip("no display available")
    try:
        yield app
    finally:
        gui.messagebox = saved
        try:
            for after_id in app.tk.call("after", "info"):
                app.tk.call("after", "cancel", after_id)
            app.destroy()
        except tk.TclError:
            pass


def _daily_node(app):
    stack = list(app.tree.get_children(""))
    while stack:
        iid = stack.pop(0)
        payload = app._payloads.get(iid)
        if payload and payload[0] == "__daily_summary__":
            return iid
        stack[0:0] = app.tree.get_children(iid)
    raise AssertionError("no Daily Activities node")


def _tallest_panel(app):
    """Open a card with 561 results and fill the panel past its last line."""
    data = samples.card(engine.TachoParser(str(MOCK)).parse(), make_days(CASE_C, pad="WORK"))
    app._parse_done(data, "/tmp/esempio_carta.ddd")
    app.update()
    app.tree.selection_set(_daily_node(app))     # its <<TreeviewSelect>> draws the view
    app.update()
    wait_for_daily_summary(app)
    assert app.__dict__.get("_regulation_rows"), "the Daily Activities view is not drawn"
    found = [result for row in app._regulation_rows.values() for result in row]
    assert found, "the sample has no 561 results"
    app._show_regulation_panel(found * 3)
    # The panel measures its text when it is laid out (its <Configure>).
    text = app._regulation_text
    end = time.monotonic() + 10
    while int(text.cget("height")) != regulation_view.PANEL_MAX_LINES:
        assert time.monotonic() < end, "the panel did not grow to its tallest"
        app.update()
        time.sleep(0.02)


def _assert_on_screen(app, widget, what):
    app.update()
    assert widget.winfo_ismapped(), f"{what} is not mapped"
    assert widget.winfo_height() >= widget.winfo_reqheight(), f"{what} is cut"
    assert widget.winfo_width() >= widget.winfo_reqwidth(), f"{what} is cut"
    top = widget.winfo_rooty() - app.winfo_rooty()
    assert 0 <= top and top + widget.winfo_height() <= app.winfo_height(), \
        f"{what} is outside the window"


@pytest.mark.parametrize("size", ["minimum", "860"])
def test_a_tall_561_panel_leaves_the_status_bar_and_the_note_on_screen(explorer, size, monkeypatch):
    # The note of the card-out periods has its own row (tests/unit/test_gui_card_gaps.py checks
    # that it fits); here the table's room is measured without it.
    monkeypatch.setattr(reg, "card_gap_note", lambda report: None)
    app = explorer
    width, height = app.minsize()
    if size == "860":
        width, height = max(width, 1360), 860
    # The panel measures its text once laid out: fill it in a roomy window,
    # then shrink the window with the panel asking for all its lines.
    app.geometry("1360x860")
    app.update()
    _tallest_panel(app)
    text = app._regulation_text
    app.geometry(f"{width}x{height}")
    app.update()

    expected = (regulation_view.PANEL_COMPACT_LINES if size == "minimum"
                else regulation_view.PANEL_MAX_LINES)
    assert int(text.cget("height")) == expected
    assert app.winfo_height() == height
    tv = app.table.tv
    shown = [iid for iid in tv.get_children("")
             if (box := tv.bbox(iid)) and box[1] + box[3] <= tv.winfo_height()]
    assert len(shown) >= 3, f"the table shows {len(shown)} whole rows"

    assert app.integrity_banner.cget("text"), "the sample shows no integrity warning"
    _assert_on_screen(app, app.status.master, "the status bar")
    _assert_on_screen(app, app.integrity_banner, "the integrity warnings link")
    _assert_on_screen(app, app._judgment_note, "the note under the results (P-2b)")
    _assert_on_screen(app, app._judgment_note.link, "the note's link")
