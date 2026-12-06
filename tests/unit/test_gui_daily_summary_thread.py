"""E03: the Daily Activities totals are computed off the window's thread.

Before, ``_show_daily_summary`` walked every day of the file on the window's
thread, and ``_set_regulation`` ran the Reg. 561/2006 analysis there too
whenever the load thread had not: a long card or vehicle-unit file froze the
window (no repaint, no click) until both were done. Now:

* the figures come from :func:`app.gui_daily_summary.build`, a pure function
  that is run on a worker thread, and so is the 561 analysis when it is
  missing — never on the window's thread;
* the pane says "Loading…" meanwhile; the slot toggle and the transport menu
  keep the dashboard on screen and are disabled until the result is drawn;
* a result computed once is drawn at once the next time;
* a result that comes back after the user moved on is not drawn.

Synthetic data only.
"""
import os
import threading
import time
from copy import deepcopy
from types import SimpleNamespace

import pytest

pytest.importorskip("tkinter")

from app import gui_daily_summary  # noqa: E402
from app import gui_regulation as reg  # noqa: E402
from app.i18n import _  # noqa: E402
from tests.unit.dashboard_days import CARD_DATA, CLEAN_DAY, FLAGGED_DAY  # noqa: E402
from tests.unit import regulation_561_samples as samples  # noqa: E402
from tests.unit.gui_wait import wait_for_daily_summary  # noqa: E402
from tests.unit.test_gui_regulation_561 import (  # noqa: E402
    _card,
    _node_by_title,
    _open_daily,
    _open_file,
)
from tests.unit.test_empty_state import close, new_explorer  # noqa: E402

pytestmark = pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")

VU_DAY = {"date": "01/05/2025", "changes": [
    {"activity": "DRIVE", "time": "08:00", "slot": "First"},
    {"activity": "REST", "time": "12:00", "slot": "First"},
    {"activity": "WORK", "time": "09:00", "slot": "Second"},
    {"activity": "REST", "time": "10:00", "slot": "Second"}]}


@pytest.fixture
def explorer(monkeypatch):
    app = new_explorer(monkeypatch)
    app.geometry("1200x800")
    app.update()
    try:
        yield app
    finally:
        close(app)


class _Gate:
    """Hold ``gui_daily_summary.build`` on its thread until :meth:`open`."""

    def __init__(self, monkeypatch):
        self.event = threading.Event()
        self.threads = []
        real = gui_daily_summary.build

        def held(*args, **kwargs):
            self.threads.append(threading.current_thread())
            assert self.event.wait(10), "the test never opened the gate"
            return real(*args, **kwargs)
        monkeypatch.setattr(gui_daily_summary, "build", held)

    def open(self):
        self.event.set()


def _pump(app, seconds=0.2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.update()
        time.sleep(0.01)


def _cell_texts(app):
    tv = app.table.tv
    return [tuple(str(v) for v in tv.item(iid, "values")) for iid in tv.get_children("")]


def test_the_window_answers_while_the_totals_are_computed(explorer, monkeypatch):
    gate = _Gate(monkeypatch)
    started = time.monotonic()
    explorer._show_daily_summary([FLAGGED_DAY, CLEAN_DAY], CARD_DATA)
    assert time.monotonic() - started < 1.0, "the call waited for the totals"
    _pump(explorer)
    # The pane says so, and the window keeps running its event loop.
    assert _cell_texts(explorer) == [(_("Loading…"),)]
    ticks = []
    explorer.after(10, lambda: ticks.append(1))
    _pump(explorer)
    assert ticks, "the event loop did not run while the totals were computed"
    assert gate.threads and threading.main_thread() not in gate.threads
    gate.open()
    wait_for_daily_summary(explorer)
    rows = _cell_texts(explorer)
    assert any(row[0] == "01/05/2025" for row in rows)
    assert explorer._dashboard_data is CARD_DATA


def test_the_561_analysis_never_runs_on_the_window_thread(explorer, monkeypatch):
    calls = []
    real = reg.analyse

    def analyse(*args, **kwargs):
        calls.append(threading.current_thread())
        return real(*args, **kwargs)
    monkeypatch.setattr(reg, "analyse", analyse)
    data = deepcopy(CARD_DATA)
    # A result loaded without the load thread (no pending analysis).
    explorer._set_regulation(data)
    assert calls == [], "the analysis ran on the window's thread"
    explorer._show_daily_summary([FLAGGED_DAY, CLEAN_DAY], data)
    wait_for_daily_summary(explorer)
    assert calls and threading.main_thread() not in calls
    assert None in explorer._regulation["reports"]
    # Another transport type: analysed on a worker thread too.
    explorer._choose_transport("passenger")
    wait_for_daily_summary(explorer)
    assert len(calls) == 2 and threading.main_thread() not in calls
    assert "passenger" in explorer._regulation["reports"]


def test_a_result_computed_once_is_drawn_at_once(explorer, monkeypatch):
    days = [FLAGGED_DAY, CLEAN_DAY]            # the tree node's own list
    explorer._show_daily_summary(days, CARD_DATA)
    wait_for_daily_summary(explorer)
    first = _cell_texts(explorer)
    gate = _Gate(monkeypatch)                  # would hold a new computation
    explorer._show_table("Other", ["Info"], [["x"]])
    explorer._show_daily_summary(days, CARD_DATA)
    assert explorer.__dict__.get("_daily_request") is None
    assert gate.threads == []
    assert _cell_texts(explorer) == first


def test_a_late_result_is_not_drawn_over_the_next_view(explorer, monkeypatch):
    gate = _Gate(monkeypatch)
    explorer._show_daily_summary([FLAGGED_DAY, CLEAN_DAY], CARD_DATA)
    _pump(explorer)
    explorer._show_table("Other view", ["Info"], [["still here"]])
    gate.open()
    _pump(explorer, 0.5)
    assert _cell_texts(explorer) == [("still here",)]
    assert explorer.__dict__.get("_dashboard_data") is None


def test_the_slot_toggle_keeps_the_dashboard_and_waits(explorer, monkeypatch):
    explorer._vu_slot_filter = "Slot 1"
    data = {"metadata": {"is_vu": True}}
    explorer._show_daily_summary([VU_DAY], data)
    wait_for_daily_summary(explorer)
    toggle = explorer._slot_toggle_button
    before = _cell_texts(explorer)
    gate = _Gate(monkeypatch)
    explorer.focus_force()
    toggle.focus_set()
    explorer.update()
    toggle.invoke()
    _pump(explorer)
    # Still the dashboard, the toggle disabled, the header says it is loading.
    assert explorer._dashboard_data is data
    assert _cell_texts(explorer) == before
    assert str(toggle.cget("state")) == "disabled"
    assert explorer.table.count_lbl.cget("text") == _("Loading…")
    gate.open()
    wait_for_daily_summary(explorer)
    assert str(toggle.cget("state")) == "normal"
    assert explorer._vu_slot_filter == "Slot 2"
    assert _cell_texts(explorer) != before
    assert explorer.focus_get() is toggle


def test_the_transport_menu_is_disabled_until_the_redraw(explorer, monkeypatch):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    menu = explorer._transport_menu
    explorer.focus_force()
    menu.focus_set()
    explorer.update()
    gate = _Gate(monkeypatch)
    explorer._choose_transport("passenger")
    _pump(explorer)
    assert "disabled" in menu.state()
    gate.open()
    wait_for_daily_summary(explorer)
    menu = explorer._transport_menu
    assert "disabled" not in menu.state()
    assert explorer.focus_get() is menu


def test_the_figures_are_the_ones_drawn_before():
    """The pure function gives the rows the dashboard drew on its own thread."""
    summary = gui_daily_summary.build([FLAGGED_DAY, CLEAN_DAY], CARD_DATA,
                                      show_infractions=False)
    assert summary.columns[0] == _("Date")
    day_rows = [row for row in summary.table_rows if row and row[0][:2].isdigit()]
    assert [row[0] for row in day_rows] == ["02/05/2025", "01/05/2025"]
    assert day_rows[1][4] == "10h 15m"                   # Drive, 01/05
    assert gui_daily_summary.build([], CARD_DATA) is None
    assert gui_daily_summary.build([None], CARD_DATA) is None


def test_selecting_daily_activities_in_the_tree_shows_loading(explorer, monkeypatch):
    _open_file(explorer, _card(samples.FLEET_WEEK), "/tmp/esempio_carta.ddd")
    gate = _Gate(monkeypatch)
    explorer.tree.selection_set(_node_by_title(explorer, _("Daily Activities")))
    explorer._on_tree_select(SimpleNamespace())
    _pump(explorer)
    assert _cell_texts(explorer) == [(_("Loading\u2026"),)]
    gate.open()
    wait_for_daily_summary(explorer)
    assert reg.column_title() in explorer.table._cols
    assert explorer._transport_menu is not None
