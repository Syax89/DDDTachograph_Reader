"""P-2b: the note under every computed judgment, and no notice anywhere else.

The legal-notice bar is gone. Where a screen shows a judgment the program
computed and that can read as a legal one, a small note sits under it: P5-11
and the link P2-3 to what is not assessed. It is:

* shown by one rule, :func:`app.gui_notice.note_shown` (DDD Normativa,
  ``testi-avviso-legale.md`` §2): the Reg. 561/2006 results of a driver card
  (infringements, "To be checked" and nothing found alike), the Detailed Speed
  dashboard and a day's speed chart (a fixed threshold), and a summary that
  shows the calibration status (computed against today);
* one per screen, fixed at the bottom of the view, not closable;
* on screen, uncut and without scrolling at 860 px and at the minimum size;
* 9 pt (follows the system's scale), above 4.5:1, its link a keyboard control.

Vehicle units' Daily Activities, the overview, the integrity nodes, the other
views and the switched-off analysis show no note. Synthetic data only.
"""
import copy
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("tkinter")

import app.gui as gui  # noqa: E402
import app.gui_explorer_regulation as regulation_mixin  # noqa: E402
import app.gui_regulation as reg  # noqa: E402
from app import gui_notice  # noqa: E402
from app.gui_base import HelpWindow  # noqa: E402
from app.gui_notice import (  # noqa: E402
    ACTIVATE_KEYS,
    DAILY_ACTIVITIES,
    DETAILED_SPEED,
    FOCUS_RING,
    SPEED_DAY,
    SUMMARY,
    LegalNoticeWindow,
    NotAssessedWindow,
    note_shown,
)
from app.i18n import _  # noqa: E402
from app.theme import ACCENT, FONT_SMALL, SURFACE, TEXT_SECONDARY  # noqa: E402
from tests.unit import regulation_561_samples as samples  # noqa: E402
from tests.unit.test_gui_regulation_561 import (  # noqa: E402
    _card,
    _Dialogs,
    _mock,
    _node_by_title,
    _open_daily,
    _open_file,
)
from tests.unit.test_regulation_561 import make_days  # noqa: E402
from tests.unit.test_theme_contrast import contrast_ratio  # noqa: E402
from tests.unit.gui_wait import wait_for_daily_summary  # noqa: E402

DAY = "2025-05-01"
#: Ten synthetic minutes, a stretch of them above 90 km/h.
SPEED = [(6 * 3600 + i, 70 + (i // 60) * 5) for i in range(600)]


@pytest.fixture
def explorer(monkeypatch):
    """A real TachoExplorer window, as in ``test_gui_regulation_561.py``."""
    monkeypatch.setattr(gui, "messagebox", _Dialogs())
    try:
        app = gui.TachoExplorer()
    except gui.tk.TclError:
        pytest.skip("no display available")
    try:
        yield app
    finally:
        try:
            for after_id in app.tk.call("after", "info"):
                app.tk.call("after", "cancel", after_id)
            app.destroy()
        except gui.tk.TclError:
            pass


@pytest.fixture(autouse=True)
def no_open_window():
    yield
    for cls in (NotAssessedWindow, LegalNoticeWindow, HelpWindow):
        window = cls._open_window
        if window is not None:
            try:
                window.destroy()
            except gui.tk.TclError:
                pass
        cls._open_window = None


def _note(app):
    note = app.__dict__.get("_judgment_note")
    if note is None or not note.winfo_exists() or not note.winfo_ismapped():
        return None
    return note


def _notes(app):
    """Every note widget alive in the window (one per screen, at most)."""
    found, stack = [], [app]
    while stack:
        widget = stack.pop()
        if isinstance(widget, gui_notice.AnalysisNote):
            found.append(widget)
        stack.extend(widget.winfo_children())
    return found


def _select(app, title):
    app.tree.selection_set(_node_by_title(app, title))
    app._on_tree_select(SimpleNamespace())
    app.update()
    wait_for_daily_summary(app)


def _assert_whole_on_screen(app, widget, what):
    app.update()
    assert widget.winfo_ismapped(), f"{what} is not mapped"
    assert widget.winfo_height() >= widget.winfo_reqheight(), f"{what} is cut"
    assert widget.winfo_width() >= widget.winfo_reqwidth(), f"{what} is cut"
    top = widget.winfo_rooty() - app.winfo_rooty()
    left = widget.winfo_rootx() - app.winfo_rootx()
    assert 0 <= top and top + widget.winfo_height() <= app.winfo_height(), what
    assert 0 <= left and left + widget.winfo_width() <= app.winfo_width(), what


def _tab_chain(widget, limit=400):
    chain, current = [], str(widget)
    for _i in range(limit):
        current = str(widget.tk.call("tk_focusNext", current))
        if not current or current == str(widget) or current in chain:
            break
        chain.append(current)
    return chain


def _vehicle_unit(next_calibration):
    """The generated G1 VU with one synthetic calibration record."""
    data = copy.deepcopy(_mock("mock_g1_vu.ddd"))
    data["sensor_info"] = {}
    data["calibrations"] = [{"next_calibration_date": next_calibration,
                             "authorised_speed_kmh": 90}]
    return data


# ── the rule, one function ────────────────────────────────────────────────

def test_the_rule_per_surface():
    analysed = reg.analyse(_card(samples.FLEET_WEEK))
    assert note_shown(DAILY_ACTIVITIES, report=analysed)
    assert not note_shown(DAILY_ACTIVITIES, report=None)
    assert not note_shown(DAILY_ACTIVITIES, report={"status": "not_applicable"})
    assert note_shown(DETAILED_SPEED)
    assert note_shown(SPEED_DAY)
    assert note_shown(SUMMARY, calibration=True)
    assert not note_shown(SUMMARY, calibration=False)
    assert not note_shown("integrity")
    assert not note_shown("anything else")


def test_one_function_decides(explorer, monkeypatch):
    """note_shown is the only switch: "only with infringements" is one line there."""
    def only_infringements(surface, report=None, **_kwargs):
        return reg.is_analysed(report) and reg.counts(report.get("findings") or [])[0] > 0
    monkeypatch.setattr(regulation_mixin, "note_shown", only_infringements)
    _open_daily(explorer, _card(samples.TO_CHECK_WEEK))
    assert reg.column_title() in explorer.table._cols
    assert _note(explorer) is None
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    assert _note(explorer) is not None


# ── Daily Activities: the 561 results ─────────────────────────────────────

def test_infringements_put_the_note_under_the_panel(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    note = _note(explorer)
    assert note is not None and note.master is explorer.table
    assert note.text.cget("text") == reg.notice()
    assert note.link.cget("text") == _("What is not assessed ›")
    # Fixed under the panel, not part of the selected row's explanation.
    panel = explorer._regulation_frame
    assert note.winfo_y() >= panel.winfo_y() + panel.winfo_height()
    assert reg.notice() not in explorer._regulation_text.get("1.0", "end")


def test_the_note_does_not_depend_on_the_selection(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    note = _note(explorer)
    tv = explorer.table.tv
    for iid in tv.get_children("")[:3]:
        tv.selection_set(iid)
        explorer.update()
        assert _note(explorer) is note


def test_results_to_be_checked_have_the_note_too(explorer):
    _open_daily(explorer, _card(samples.TO_CHECK_WEEK))
    assert _note(explorer) is not None


def test_nothing_found_still_has_the_note_under_the_table(explorer):
    """The column and the cards are results even when they say "—" and 0."""
    _open_daily(explorer, _card(make_days([("REST", 2 * 1440)])))
    assert explorer.__dict__.get("_regulation_text") is None
    note = _note(explorer)
    assert note is not None and note.master is explorer.table
    table = explorer.table.tv.master
    assert note.winfo_y() >= table.winfo_y() + table.winfo_height()


def test_a_vehicle_unit_has_no_note(explorer):
    data = samples.vehicle_unit(_mock("mock_g2_vu.ddd"), samples.FLEET_WEEK)
    _open_daily(explorer, data, "/tmp/esempio_veicolo.ddd")
    assert _note(explorer) is None
    assert explorer.table.note_lbl.cget("text") == reg.vehicle_unit_note()


def test_the_switched_off_analysis_has_no_note(explorer, monkeypatch):
    monkeypatch.setattr(gui, "SHOW_DRIVING_INFRACTIONS", False)
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    assert _note(explorer) is None


def test_other_views_have_no_note(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    for title in (_("Summary"), _("Driver / Cardholder"), _("File Info")):
        _select(explorer, title)
        assert _note(explorer) is None, title
        assert _notes(explorer) == [], title


def test_one_note_per_screen_when_drawn_again(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    _select(explorer, _("Daily Activities"))
    _select(explorer, _("Daily Activities"))
    assert len(_notes(explorer)) == 1


# ── Detailed Speed ────────────────────────────────────────────────────────

def test_the_speed_dashboard_has_the_note(explorer, monkeypatch):
    monkeypatch.setattr(gui, "detailed_speed_by_day", lambda data: {DAY: SPEED})
    explorer._show_speed_summary([], {})
    explorer.update()
    note = _note(explorer)
    assert note is not None and note.master is explorer.table
    assert len(_notes(explorer)) == 1


def test_the_speed_chart_has_the_note_and_the_next_view_drops_it(explorer):
    explorer._show_speed_chart(DAY, SPEED)
    explorer.update()
    note = _note(explorer)
    assert note is not None and note.master is explorer.speed_chart
    explorer._show_table("Synthetic", ["A"], [["1"]])
    explorer.update()
    assert _notes(explorer) == []


# ── Ctrl+C in Daily Activities (Normativa §4.3) ───────────────────────────

def _copy_rows(app, count):
    """Select the first *count* rows, press Ctrl+C; return (rows, clipboard)."""
    tv = app.table.tv
    chosen = tv.get_children()[:count]
    tv.selection_set(chosen)
    app.focus_force()
    tv.focus_set()
    app.update()
    tv.event_generate("<Control-c>")
    app.update()
    rows = ["\t".join(str(cell) for cell in tv.item(iid, "values")) for iid in chosen]
    return rows, app.clipboard_get()


@pytest.mark.parametrize("count", [1, 3])
def test_copied_561_rows_end_with_the_note(explorer, count):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    rows, copied = _copy_rows(explorer, count)
    # The rows are copied as they are; the note is one more line after them.
    assert copied == "\n".join(rows + ["Indicative only; not a legal determination."])


def test_the_copied_note_is_in_the_interface_language(explorer):
    from app import i18n
    try:
        i18n.install("it")
        _open_daily(explorer, _card(samples.FLEET_WEEK))
        assert reg.column_title() in explorer.table._cols
        rows, copied = _copy_rows(explorer, 2)
    finally:
        i18n.install("en")
    assert copied.split("\n") == rows + ["Risultato indicativo, non un accertamento legale."]


def test_rows_without_a_561_cell_are_copied_alone(explorer):
    data = samples.vehicle_unit(_mock("mock_g2_vu.ddd"), samples.FLEET_WEEK)
    _open_daily(explorer, data, "/tmp/esempio_veicolo.ddd")
    rows, copied = _copy_rows(explorer, 2)
    assert copied == "\n".join(rows)


# ── the calibration status ────────────────────────────────────────────────

@pytest.mark.parametrize(("next_date", "shown"), [
    ("2001-01-01T00:00:00+00:00", True),     # "EXPIRED (N days ago)"
    ("2999-01-01T00:00:00+00:00", False),    # far away: no status at all
])
def test_the_vehicle_summary_has_the_note_with_the_calibration_status(
        explorer, next_date, shown):
    _open_file(explorer, _vehicle_unit(next_date), "/tmp/esempio_veicolo.ddd")
    _select(explorer, _("Vehicle"))
    values = [str(v) for iid in explorer.table.tv.get_children("")
              for v in explorer.table.tv.item(iid, "values")]
    assert any("EXPIRED" in value for value in values) is shown
    assert (_note(explorer) is not None) is shown
    _select(explorer, _("Summary"))                       # the overview: none
    assert _note(explorer) is None


def test_due_soon_is_a_status_too(explorer):
    from datetime import datetime, timedelta, timezone
    soon = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    _open_file(explorer, _vehicle_unit(soon), "/tmp/esempio_veicolo.ddd")
    _select(explorer, _("Vehicle"))
    assert _note(explorer) is not None


# ── on screen, whole ──────────────────────────────────────────────────────

def _settle(app, height):
    end = time.monotonic() + 5
    while time.monotonic() < end:
        app.update()
        time.sleep(0.02)
        if app.winfo_height() == height:
            break


@pytest.mark.parametrize("view", ["FLEET_WEEK", "nothing found", "speed dashboard",
                                  "speed chart"])
@pytest.mark.parametrize("size", ["860", "minimum"])
def test_the_note_is_whole_on_screen_without_scrolling(explorer, monkeypatch, view, size):
    width, height = (1360, 860) if size == "860" else explorer.minsize()
    explorer.geometry(f"{width}x{height}")
    explorer.update()
    if view == "speed dashboard":
        monkeypatch.setattr(gui, "detailed_speed_by_day", lambda data: {DAY: SPEED})
        explorer._show_speed_summary([], {})
    elif view == "speed chart":
        explorer._show_speed_chart(DAY, SPEED)
    else:
        days = (samples.FLEET_WEEK if view == "FLEET_WEEK"
                else make_days([("REST", 2 * 1440)]))
        _open_daily(explorer, _card(days))
        if explorer.__dict__.get("_regulation_text") is not None:
            # The panel at its tallest: every result of the week in it.
            found = [r for row in explorer._regulation_rows.values() for r in row]
            explorer._show_regulation_panel(found * 3)
    _settle(explorer, height)
    note = _note(explorer)
    assert note is not None
    _assert_whole_on_screen(explorer, note, "the note")
    _assert_whole_on_screen(explorer, note.link, "its link")
    # Wrapped, not cut: the sentence fits the width it was given.
    assert note.text.winfo_reqwidth() <= note.text.winfo_width()


# ── readable, by keyboard too ─────────────────────────────────────────────

def test_type_and_contrast():
    assert FONT_SMALL[1] >= 9            # points (> 0): Tk scales them with the screen
    assert contrast_ratio(TEXT_SECONDARY, SURFACE) >= 4.5
    assert contrast_ratio(ACCENT, SURFACE) >= 4.5


def test_the_note_uses_that_type_and_those_colours(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    note = _note(explorer)
    assert explorer.tk.call("font", "actual", note.text.cget("font"), "-size") >= 9
    assert str(note.text.cget("foreground")) == TEXT_SECONDARY
    assert str(note.text.cget("background")) == SURFACE
    assert str(note.link.cget("foreground")) == ACCENT


@pytest.mark.parametrize("sequence", ACTIVATE_KEYS)
def test_the_link_is_a_keyboard_control(explorer, sequence):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    link = _note(explorer).link
    assert str(link) in _tab_chain(explorer)
    explorer.focus_force()
    link.focus_set()
    explorer.update()
    assert int(link.cget("highlightthickness")) == FOCUS_RING
    assert str(link.cget("highlightcolor")) == ACCENT
    link.event_generate(sequence)
    explorer.update()
    window = NotAssessedWindow._open_window
    assert window is not None and window.winfo_exists()


# ── Help › Legal notice ───────────────────────────────────────────────────

def _press(window, widget, sequence):
    """Give *widget* the keyboard focus and press *sequence* there."""
    window.focus_force()
    widget.focus_set()
    window.update()
    assert window.focus_get() is widget
    widget.event_generate(sequence)
    window.update()


@pytest.mark.parametrize("sequence", ACTIVATE_KEYS)
def test_the_legal_notice_button_answers_the_keyboard(explorer, sequence):
    """Enter, keypad Enter and Space press it, like a click (not .invoke())."""
    gui.show_help(explorer)
    explorer.update()
    help_window = HelpWindow._open_window
    _press(help_window, help_window.legal_notice_button, sequence)
    window = LegalNoticeWindow._open_window
    assert window is not None and window.winfo_exists()
    assert HelpWindow._open_window is None


@pytest.mark.parametrize("sequence", ACTIVATE_KEYS)
@pytest.mark.parametrize("show", ["not_assessed", "legal_notice"])
def test_the_notice_windows_close_from_the_keyboard(explorer, show, sequence):
    getattr(gui_notice, f"show_{show}")(explorer)
    explorer.update()
    cls = NotAssessedWindow if show == "not_assessed" else LegalNoticeWindow
    window = cls._open_window
    _press(window, window.close_button, sequence)
    assert cls._open_window is None
    assert not window.winfo_exists()


def test_help_has_legal_notice_first_and_it_opens_the_notice(explorer):
    gui.show_help(explorer)
    explorer.update()
    help_window = HelpWindow._open_window
    button = help_window.legal_notice_button
    assert button is not None and button.cget("text") == _("Legal notice")
    # At the top of the window, and the first control Tab reaches in it.
    body = button.master
    assert body.pack_slaves()[0] is button
    assert button.winfo_y() < help_window.about_label.winfo_y()
    chain = _tab_chain(help_window)
    assert chain and chain[0] == str(button)
    button.invoke()
    explorer.update()
    window = LegalNoticeWindow._open_window
    assert window is not None and window.winfo_exists()
    assert HelpWindow._open_window is None
    assert window.title() == _("Legal notice")
