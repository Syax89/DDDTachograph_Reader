"""The Regulation (EC) No 561/2006 results in the window (P-5).

The Daily Activities dashboard of a driver card shows the results of
``core.analysis.regulation_561.analyse_result`` — the analysis of
``cli --rules`` and of the exports — never a check of its own:

* a "Reg. 561/2006" column, the row tints, the two KPI cards and the
  explanation panel, whose last line is the note: the P5-11 sentence and the
  link P2-3 (P-2b; the note itself is in ``test_gui_analysis_note.py``);
* a result over a week or two weeks sits on the last day of its period, with
  the period in the panel's title (P5-13);
* the transport type menu starts on "Not specified" and analyses again on a
  worker thread;
* a vehicle-unit file gets the P5-15 sentence and no column;
* the analysis runs on the load thread; the older per-day check
  (``evaluate_driving_rules``) is gone;
* ``app.gui.SHOW_DRIVING_INFRACTIONS`` (shipped on) is the one switch;
* the integrity warnings are not driving-time results: they stay either way.

The parity of every result with ``cli --json --rules`` is in
``test_gui_regulation_561_parity.py``. Synthetic data only
(``regulation_561_samples.py`` on the generated mock cards).
"""
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("tkinter")

import tkinter as tk

import app.gui as gui
import app.gui_regulation as reg
import app.icons as icons
from app.gui import TachoExplorer
from app.gui_explorer_regulation import PANEL_MAX_LINES
from app.i18n import _
from app.theme import DANGER, DANGER_BAND, TEXT_SECONDARY, WARNING, WARNING_BAND
from tests.unit import regulation_561_samples as samples
from tests.unit.test_regulation_561 import make_days
from tests.unit.test_regulation_561_reasons import SCENARIOS
from tests.unit.gui_wait import wait_for_daily_summary  # noqa: E402

MOCK_DIR = Path(__file__).resolve().parents[1] / "mock_data"

#: A card payload for the integrity tests below.
CARD_DATA = {
    "metadata": {"is_vu": False, "generation": "G2 (Smart)"},
    "vehicle": {"plate": "AB123CD", "registration_nation": "I", "vin": "WVWZZZ1J"},
    "events": [{"begin": "2025-05-01T09:30:00", "description": "Overspeed"}],
}
DAY = {
    "date": "01/05/2025",
    "changes": [
        {"activity": "DRIVE", "time": "00:00", "slot": "First"},
        {"activity": "REST", "time": "10:15", "slot": "First"},
    ],
}

_parsed: dict = {}


def _mock(name):
    path = MOCK_DIR / name
    if not path.is_file():
        pytest.skip(f"{name} is not generated")
    if name not in _parsed:
        from app.engine import TachoParser
        _parsed[name] = TachoParser(str(path)).parse()
    return _parsed[name]


def _card(days, conditions=()):
    """A generated G1 mock card (one Daily Activities table) with *days*."""
    return samples.card(_mock("mock_g1_card.ddd"), days, conditions)


@pytest.fixture
def explorer(monkeypatch):
    """A real TachoExplorer window (skipped when there is no display).

    ``messagebox`` is stubbed: a real dialog would block a headless run (and the
    integrity warnings under test do raise one), the same pattern
    ``test_gui_summary_default.py`` uses.
    """
    monkeypatch.setattr(gui, "messagebox", _Dialogs())
    try:
        app = TachoExplorer()
    except tk.TclError:
        pytest.skip("no display available")
    try:
        yield app
    finally:
        try:
            for after_id in app.tk.call("after", "info"):
                app.tk.call("after", "cancel", after_id)
        except tk.TclError:
            pass
        try:
            app.destroy()
        except tk.TclError:
            pass


class _Dialogs:
    """Message boxes would block a headless run: record them instead."""

    calls: list = []

    def __getattr__(self, name):
        return lambda *args, **kwargs: _Dialogs.calls.append((name, args))


# ── widget readers: the assertions look at the real widgets ───────────────

def _rows(app):
    """``[(date, values, tags)]`` of every row currently on screen."""
    out = []
    for iid in app.table.tv.get_children(""):
        values = list(app.table.tv.item(iid, "values"))
        out.append((values[0] if values else "", values,
                    app.table.tv.item(iid, "tags")))
    return out


def _row(app, date):
    """``(iid, values, tags)`` of the displayed row whose Date cell is *date*."""
    for iid in app.table.tv.get_children(""):
        values = list(app.table.tv.item(iid, "values"))
        if values and values[0] == date:
            return iid, values, app.table.tv.item(iid, "tags")
    raise AssertionError(f"no displayed row for {date!r}")


def _drive_cell(app, date):
    return _row(app, date)[1][list(app.table._cols).index(_("Drive"))]


def _kpi_captions(app):
    """The captions of the KPI cards actually packed into the dashboard."""
    captions = []
    for card in app._kpi_frame.winfo_children():
        if not isinstance(card, tk.Frame):
            continue
        labels = [w for w in card.winfo_children() if isinstance(w, tk.Label)]
        if len(labels) >= 2:
            captions.append(labels[0].cget("text"))
    return captions


def _kpi_value(app, caption):
    """The value label of the KPI card with *caption*, or ``None``."""
    for card in app._kpi_frame.winfo_children():
        if not isinstance(card, tk.Frame):
            continue
        labels = [w for w in card.winfo_children() if isinstance(w, tk.Label)]
        if len(labels) >= 2 and labels[0].cget("text") == caption:
            return labels[1]
    return None


def _hover(app, iid, column):
    """Hover one cell of a displayed row; return the tooltip text shown."""
    column_index = list(app.table._cols).index(column) + 1
    box = app.table.tv.bbox(iid, column=f"#{column_index}")
    assert box, f"row {iid!r} must be laid out to be hovered"
    x, y, width, height = box
    app._on_dashboard_motion(SimpleNamespace(x=x + width // 2, y=y + height // 2))
    label = app._tooltip_lbl
    return label.cget("text") if label.winfo_manager() else ""


def _widget_image(widget):
    """The image name a widget carries (``""`` when it has none)."""
    value = widget.cget("image")
    if isinstance(value, (tuple, list)):
        return str(value[0]) if value else ""
    return str(value)


def _node_by_title(app, title):
    """The iid of the first tree node whose text is *title*, at any depth.

    Sections are top-level, but the per-generation views (``Daily Activities``
    among them) hang under their generation node, so the search walks the tree.
    """
    def walk(parent=""):
        for iid in app.tree.get_children(parent):
            if app.tree.item(iid, "text") == title:
                return iid
            found = walk(iid)
            if found:
                return found
        return None

    found = walk()
    if found:
        return found
    titles = [app.tree.item(iid, "text") for iid in app.tree.get_children("")]
    raise AssertionError(f"no node {title!r} in the tree (top level: {titles})")


def _tree_image(app, title):
    """The image name a top-level node carries (``""`` when it has none)."""
    value = app.tree.item(_node_by_title(app, title), "image")
    if isinstance(value, (tuple, list)):
        return str(value[0]) if value else ""
    return str(value)


def _open_file(app, data, path="/tmp/fixture.ddd"):
    """Drive the real render path (``_parse_done``) and settle the loop."""
    app._parse_done(data, path)
    app.update()
    return app


def _summary_rows(app):
    tv = app.table.tv
    return [list(tv.item(iid, "values")) for iid in tv.get_children("")]


def _open_daily(app, data, path="/tmp/esempio_carta.ddd"):
    """Open *data* through the real render path and click Daily Activities."""
    _open_file(app, data, path)
    app.tree.selection_set(_node_by_title(app, _("Daily Activities")))
    app._on_tree_select(SimpleNamespace())
    app.update()
    wait_for_daily_summary(app)
    return app


def _column(app):
    return list(app.table._cols).index(reg.column_title())


def _panel_text(app):
    return app._regulation_text.get("1.0", "end-1c")


def _note(app):
    """The note under the results (P5-11 and the link), if it is on screen."""
    note = app.__dict__.get("_judgment_note")
    if note is None or not note.winfo_exists() or not note.winfo_ismapped():
        return None
    return note


def _panel_ends_with_the_note(app):
    """The panel explains the row; the fixed note (P-2b) sits right under it."""
    note = _note(app)
    if note is None or note.master is not app.table:
        return False
    app.update_idletasks()
    panel = app._regulation_frame
    return (note.text.cget("text") == reg.notice()
            and note.winfo_y() >= panel.winfo_y() + panel.winfo_height()
            and reg.notice() not in _panel_text(app))


def _select(app, date):
    iid = _row(app, date)[0]
    app.table.tv.selection_set(iid)
    app.update()
    return iid


def _wait(app, condition, timeout=10.0):
    import time
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        app.update()
        time.sleep(0.02)


# ── the switch and the analysis behind it ────────────────────────────────

def test_the_results_are_shipped_on():
    assert gui.SHOW_DRIVING_INFRACTIONS is True


OLD_CHECK = ("evaluate_driving_rules", "_driving_rule_explanation", "DrivingRuleReport",
             "DrivingRuleBreach", "DAILY_DRIVE_LIMIT_MIN", "CONTINUOUS_DRIVE_LIMIT_MIN",
             "QUALIFYING_BREAK_MIN")
OLD_MSGIDS = ("Daily driving {driven} \u2014 limit {limit}",
              "Continuous driving {driven} without a {pause} min break \u2014 limit {limit}")


def test_the_old_per_day_check_is_gone():
    """P-5 replaced it: one 561 analysis (core.analysis.regulation_561), no second."""
    import app.gui_base as gui_base
    import app.gui_data as gui_data
    import core.utils.activity_stats as stats
    for module in (stats, gui, gui_base, gui_data):
        left = [name for name in OLD_CHECK if hasattr(module, name)]
        assert not left, f"{module.__name__}: {left}"
    for po in sorted(Path(gui.__file__).parents[1].glob("locale/*/LC_MESSAGES/tacho.po")):
        text = po.read_text(encoding="utf-8")
        for msgid in OLD_MSGIDS:
            assert f'msgid "{msgid}"' not in text, f"{po.parent.parent.name}: {msgid!r}"


def test_the_window_uses_the_shared_analysis(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    assert reg.column_title() in explorer.table._cols


def test_the_load_thread_runs_the_analysis(explorer, monkeypatch):
    """``_parse_worker`` analyses; ``_parse_done`` takes that report as it is."""
    data = _card(samples.FLEET_WEEK)

    class Parser:
        def __init__(self, _path):
            pass

        def parse(self):
            return data
    monkeypatch.setattr(gui, "TachoParser", Parser)
    threads = []
    real = reg.analyse

    def spy(parsed, transport=None, zone=reg.UTC):
        threads.append(threading.current_thread())
        return real(parsed, transport, zone)
    monkeypatch.setattr(reg, "analyse", spy)
    worker = threading.Thread(target=explorer._parse_worker, args=("/tmp/x.ddd",))
    worker.start()
    worker.join(30)
    assert threads == [worker]
    path, parsed, error = explorer._parse_queue.get_nowait()
    assert parsed is data and error is None
    _open_daily(explorer, data, path)
    assert threads == [worker], "the window analysed the file a second time"
    assert explorer._regulation["reports"][None]["summary"]["infringements"] == 1


# ── column, tints, cards, month total ────────────────────────────────────

def test_the_column_states_each_days_results(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    col = _column(explorer)
    _iid, values, tags = _row(explorer, "09/05/2025")
    assert values[col] == _("Infringement · {rule}").format(rule=_("daily driving"))
    assert "flagged" in tags
    _iid, values, tags = _row(explorer, "08/05/2025")
    assert values[col] == _("{text} (+{n})").format(
        text=_("To be checked · {rule}").format(rule=_("daily driving")), n=2)  # + the card-out gap
    assert "tocheck" in tags
    _iid, values, tags = _row(explorer, "06/05/2025")
    assert values[col] == "—"
    assert "flagged" not in tags and "tocheck" not in tags
    tv = explorer.table.tv
    assert dict(tv.tag_configure("flagged"))["background"] == DANGER_BAND
    assert dict(tv.tag_configure("tocheck"))["background"] == WARNING_BAND


def test_the_month_total_counts_both_kinds(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    total = [values for _d, values, tags in _rows(explorer) if "total" in tags][0]
    assert total[_column(explorer)] == _("{a} · {b}").format(
        a=_("{n} infringement").format(n=1), b=_("{n} to be checked").format(n=3))


def test_count_text_joins_and_drops_zero_parts():
    infringement = {"status": reg.INFRINGEMENT}
    to_check = {"status": reg.TO_BE_CHECKED}
    assert reg.count_text([]) == "—"
    assert reg.count_text([to_check]) == "1 to be checked"
    assert reg.count_text([infringement] * 2) == "2 infringements"
    assert reg.count_text([infringement, to_check, to_check]) == \
        "1 infringement · 2 to be checked"


def test_the_two_cards_count_the_results(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    infringements, to_check = reg.card_titles()
    assert _kpi_value(explorer, infringements).cget("text") == "1"
    assert _kpi_value(explorer, infringements).cget("foreground") == DANGER
    assert _kpi_value(explorer, to_check).cget("text") == "3"
    assert _kpi_value(explorer, to_check).cget("foreground") == WARNING
    _open_daily(explorer, _card(samples.TO_CHECK_WEEK))
    assert _kpi_value(explorer, infringements).cget("text") == "0"
    assert _kpi_value(explorer, infringements).cget("foreground") == TEXT_SECONDARY
    assert _("Days over {hours} h").format(hours=9) not in _kpi_captions(explorer)


def test_a_file_without_results_still_has_the_column(explorer):
    """An analysed card with nothing found: "—" everywhere, no panel."""
    _open_daily(explorer, _card(make_days([("REST", 2 * 1440)])))
    assert all(values[_column(explorer)] in ("—", "") for _d, values, _t in _rows(explorer))
    assert explorer.__dict__.get("_regulation_text") is None
    assert _note(explorer) is not None and _note(explorer).master is explorer.table


# ── the panel ─────────────────────────────────────────────────────────────

def test_the_panel_explains_the_first_row_and_ends_with_the_notice(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    text = _panel_text(explorer)
    assert text.startswith(_("Infringement — {date} · {title} ({article})").format(
        date="09/05/2025", title=_("Daily driving time"), article=_("Art. 6(1)")))
    assert _("Recorded: {measured}. Limit: {limit}.").format(
        measured="10 h 25 min", limit="10 h") in text
    assert _panel_ends_with_the_note(explorer)


def test_selecting_a_row_explains_all_its_results_once(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    _select(explorer, "08/05/2025")
    text = _panel_text(explorer)
    heading = _("To be checked (indeterminate result) — {date} · {title} ({article})")
    assert heading.format(date="07/05/2025 → 08/05/2025", title=_("Daily rest within 24 hours"),
                          article=_("Art. 8(1)-(2)")) in text
    assert _("Daily driving time") in text
    assert text.count(heading.split(" — ")[0]) == 3       # the two results and the card-out gap
    assert _("Card out, no manual entry") in text
    assert "it is not read as rest or as a break" in text
    assert "2 h 10 min" in text                            # W1b, {duration}
    assert "the rest is sufficient" in text
    assert _panel_ends_with_the_note(explorer)
    # The panel grows to its text up to its limit; what is beyond is reached by scrolling.
    explorer.geometry("1360x900")
    explorer.update()
    assert int(explorer._regulation_text.cget("height")) == PANEL_MAX_LINES
    explorer._regulation_text.yview_moveto(1)
    assert explorer._regulation_text.yview()[1] == 1.0
    # A row without results leaves the panel as it was.
    _select(explorer, "06/05/2025")
    assert _panel_text(explorer) == text


def test_the_panel_follows_its_day_through_a_sort(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    explorer.table._sort_by(_("Drive"))
    explorer.update()
    _select(explorer, "09/05/2025")
    assert _panel_text(explorer).startswith(_("Infringement — {date} · {title} ({article})")
                                            .format(date="09/05/2025",
                                                    title=_("Daily driving time"),
                                                    article=_("Art. 6(1)")))
    assert "flagged" in _row(explorer, "09/05/2025")[2]
    assert "tocheck" in _row(explorer, "08/05/2025")[2]


def test_the_panel_is_keyboard_reachable_and_read_only(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    text = explorer._regulation_text
    assert str(text.cget("takefocus")) == "1"
    assert str(text.cget("state")) == "disabled"


def test_a_weekly_result_sits_on_the_last_day_of_its_period(explorer):
    data, _transport, _codes = SCENARIOS["two_reduced"]
    _open_daily(explorer, _card(data["activities"]))
    report = explorer._regulation["reports"][None]
    weekly = [f for f in report["findings"] if f["rule"] == "weekly_driving"][0]
    last = reg.last_day(weekly)
    date = "/".join(reversed(last.split("-")))
    _select(explorer, date)
    assert reg.panel_title(weekly) in _panel_text(explorer)
    start = "/".join(reversed(reg.first_day(weekly).split("-")))
    assert _("{start} → {end}").format(start=start, end=date) in reg.panel_title(weekly)


def test_a_result_on_a_missing_day_goes_to_the_row_before():
    finding = {"rule": "weekly_driving", "status": reg.INFRINGEMENT,
               "start": "2024-01-01T00:00Z", "end": "2024-01-08T00:00Z"}
    placed = reg.place([finding], {"2024-01-01", "2024-01-05", "2024-01-09"})
    assert placed == {"2024-01-05": [finding]}
    # Outside the table's days: another table's result (one per generation).
    assert reg.place([finding], {"2024-01-09", "2024-01-10"}) == {}


GEN1_DAYS = {"2024-01-08", "2024-01-09", "2024-01-10"}
GEN2_DAYS = {"2024-01-12", "2024-01-13"}


def test_a_missing_day_between_the_generations_keeps_its_result():
    """The day after the last Gen1 row and before the first Gen2 row is missing:
    the result goes on the last Gen1 row, and on that table only."""
    finding = {"rule": "daily_rest", "status": reg.INFRINGEMENT,
               "start": "2024-01-11T02:00Z", "end": "2024-01-11T20:00Z"}
    every = GEN1_DAYS | GEN2_DAYS
    assert reg.place([finding], GEN1_DAYS, every) == {"2024-01-10": [finding]}
    assert reg.place([finding], GEN2_DAYS, every) == {}


@pytest.mark.parametrize(("end", "table"), [
    ("2024-01-10T20:00Z", "gen1"), ("2024-01-12T20:00Z", "gen2"),
    ("2024-01-13T20:00Z", "gen2"), ("2024-01-14T20:00Z", None),
    ("2024-01-07T20:00Z", None),
])
def test_every_result_is_on_one_table_at_most(end, table):
    finding = {"rule": "daily_rest", "status": reg.TO_BE_CHECKED,
               "start": end[:11] + "02:00Z", "end": end}
    every = GEN1_DAYS | GEN2_DAYS
    found = {name: bool(reg.place([finding], days, every))
             for name, days in (("gen1", GEN1_DAYS), ("gen2", GEN2_DAYS))}
    assert found == {"gen1": table == "gen1", "gen2": table == "gen2"}


def test_the_file_days_cover_every_generations_table():
    data = {"activities": [{"date": "08/01/2024"}],
            "generations": {"Generation 1": {"DriverActivityData": [{"date": "10/01/2024"}]},
                            "Generation 2": {"Daily Activities": [{"date": "12/01/2024"}]},
                            "Security": None}}
    assert reg.file_days(data) == {"2024-01-08", "2024-01-10", "2024-01-12"}


def test_the_dashboard_places_against_the_whole_file(explorer, monkeypatch):
    calls = []
    real = reg.place

    def spy(findings, row_days, file_days=None):
        calls.append((set(row_days), set(file_days or ())))
        return real(findings, row_days, file_days)
    monkeypatch.setattr(reg, "place", spy)
    data = _card(samples.FLEET_WEEK)
    _open_daily(explorer, data)
    assert calls and calls[-1][1] == reg.file_days(data)
    assert calls[-1][0] <= calls[-1][1]


@pytest.mark.parametrize("article, heading", [
    ("Art. 8(5)", "Daily rest within 30 hours (two drivers)"),
    ("Art. 8(1)-(2)", None),
])
def test_a_two_driver_daily_rest_has_its_own_title(article, heading):
    finding = {"rule": reg.r561.RULE_DAILY_REST, "article": article,
               "start": "2024-01-01T06:00Z", "end": "2024-01-02T12:00Z"}
    title = reg.panel_title(finding)
    assert (_("Daily rest within 30 hours (two drivers)") in title) == bool(heading)
    assert (_("Art. 8(5)") in title) == bool(heading)


def test_the_last_day_of_a_period_ending_at_midnight_is_the_day_before():
    assert reg.last_day({"start": "2024-01-01T00:00Z", "end": "2024-01-08T00:00Z"}) \
        == "2024-01-07"
    assert reg.last_day({"start": "2024-01-01T06:00Z", "end": "2024-01-01T06:00Z"}) \
        == "2024-01-01"


@pytest.mark.parametrize("code", sorted(r for r in reg.r561.REASONS))
def test_every_cause_has_its_paragraph(code):
    finding = {"rule": "break_after_driving", "status": reg.TO_BE_CHECKED,
               "reasons": [code], "unrecorded_min": 130, "explanation": "x"}
    body = reg.panel_body(finding)
    assert len(body) == 1 and body[0] != "x"


def test_duration_format():
    assert reg.duration(130) == "2 h 10 min"
    assert reg.duration(600) == "10 h"
    assert reg.duration(45) == "45 min"


# ── the transport type menu ──────────────────────────────────────────────

def test_the_menu_starts_on_not_specified(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    menu = explorer._transport_menu
    assert menu.get() == _("Not specified")
    assert tuple(menu.cget("values")) == reg.transport_names()
    assert explorer._regulation_transport() is None


def test_choosing_a_transport_analyses_again_off_the_window_thread(explorer, monkeypatch):
    data, _transport, _codes = SCENARIOS["twelve_days"]
    _open_daily(explorer, _card(data["activities"]))
    before = [(f["rule"], f["status"]) for f in explorer._regulation["reports"][None]["findings"]]
    threads = []
    real = reg.analyse

    def spy(parsed, transport=None, zone=reg.UTC):
        threads.append(threading.current_thread())
        return real(parsed, transport, zone)
    monkeypatch.setattr(reg, "analyse", spy)
    menu = explorer._transport_menu
    menu.current(1)
    menu.event_generate("<<ComboboxSelected>>")
    assert "disabled" in menu.state()                 # busy, the window is not
    _wait(explorer, lambda: r561_ready(explorer, "goods"))
    assert threads and all(t is not threading.main_thread() for t in threads)
    after = [(f["rule"], f["status"]) for f in explorer._regulation["reports"]["goods"]["findings"]]
    assert before != after
    assert explorer._transport_menu.get() == _("Goods")
    col = _column(explorer)
    shown = [values[col] for _d, values, _t in _rows(explorer)]
    assert any(cell.startswith(_("Infringement · {rule}").format(rule=_("weekly rest")))
               for cell in shown)
    # Back to "Not specified": the first report again, no new analysis.
    threads.clear()
    explorer._transport_menu.current(0)
    explorer._transport_menu.event_generate("<<ComboboxSelected>>")
    explorer.update()
    assert threads == [] and explorer._transport_menu.get() == _("Not specified")


def r561_ready(app, transport):
    state = app._regulation
    return (transport in state["reports"] and app.__dict__.get("_transport_menu") is not None
            and "disabled" not in app._transport_menu.state())


def test_a_new_file_starts_on_not_specified_again(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    explorer._choose_transport("passenger")
    _wait(explorer, lambda: r561_ready(explorer, "passenger"))
    _open_daily(explorer, _card(samples.TO_CHECK_WEEK))
    assert explorer._transport_menu.get() == _("Not specified")


def test_the_menu_tooltip_shows_on_keyboard_focus(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    explorer._transport_menu.focus_force()
    explorer._transport_menu.event_generate("<FocusIn>")
    explorer.update()
    assert explorer._transport_tip.winfo_manager() == "place"
    assert explorer._transport_tip.cget("text") == reg.transport_tip()


# ── vehicle units, other views, the switch off ───────────────────────────

def test_a_vehicle_unit_says_it_is_not_analysed(explorer):
    data = samples.vehicle_unit(_mock("mock_g2_vu.ddd"), samples.FLEET_WEEK)
    _open_daily(explorer, data, "/tmp/esempio_veicolo.ddd")
    # Opened without the load thread: the window does not analyse a vehicle
    # unit at all (E03); the load thread's report says the same.
    report = explorer._regulation["reports"].get(None)
    assert report is None or reg.is_vehicle_unit(report)
    assert reg.column_title() not in explorer.table._cols
    assert explorer.table.note_lbl.cget("text") == reg.vehicle_unit_note()
    assert explorer.table.note_lbl.winfo_manager()
    captions = _kpi_captions(explorer)
    assert not set(reg.card_titles()) & set(captions)
    assert explorer.__dict__.get("_transport_menu") is None
    assert _note(explorer) is None


def test_another_view_drops_the_results_and_the_note(explorer):
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    assert _note(explorer) is not None
    explorer.tree.selection_set(_node_by_title(explorer, _("Summary")))
    explorer._on_tree_select(SimpleNamespace())
    explorer.update()
    assert _note(explorer) is None
    assert explorer.__dict__.get("_regulation_text") is None
    assert explorer.__dict__.get("_transport_menu") is None


def test_the_switch_off_hides_every_result(explorer, monkeypatch):
    monkeypatch.setattr(gui, "SHOW_DRIVING_INFRACTIONS", False)
    _open_daily(explorer, _card(samples.FLEET_WEEK))
    assert reg.column_title() not in explorer.table._cols
    assert all("flagged" not in tags and "tocheck" not in tags
               for _d, _v, tags in _rows(explorer))
    assert not set(reg.card_titles()) & set(_kpi_captions(explorer))
    assert explorer.__dict__.get("_regulation_text") is None
    assert _note(explorer) is None


# ── the integrity warnings are not driving-time results: they stay ───────

def test_the_integrity_banner_and_badge_keep_their_triangle(explorer):
    """A damaged file still wears its ``status-warning`` triangle, switch off."""
    data = dict(CARD_DATA, activities=[DAY])
    data["metadata"] = dict(data["metadata"],
                            integrity_check="Card data signature mismatch")
    explorer._check_integrity(data, "/tmp/flagged.ddd")
    explorer.update()
    assert explorer.integrity_banner.cget("text")
    assert _widget_image(explorer.integrity_banner) == str(
        icons.icon("status-warning", 16, master=explorer.integrity_banner))

    _open_file(explorer, data, "/tmp/flagged.ddd")
    # The badge wears the mark of its verdict: signatures that could not all
    # be checked are the question mark (P-1), never no mark at all.
    assert explorer.lbl_status.cget("text") == _("Not all signatures checked")
    assert _widget_image(explorer.lbl_status) == str(
        icons.icon("status-unknown", 16, master=explorer)), \
        "the status badge lost its warning mark"


def test_the_decoder_failures_and_corrupt_file_sections_keep_their_triangle(
        explorer):
    """``Decoder Failures`` and ``CORRUPTED / PARTIAL FILE`` stay warnings."""
    data = dict(CARD_DATA, activities=[DAY])
    data["metadata"] = dict(data["metadata"], is_vu=True)   # the corrupt page
    data["metadata"]["decoder_failures"] = [
        {"tag": "0x0504", "reason": "truncated"}]
    data["metadata"]["trep_report"] = {
        "is_partial": True, "mandatory_ok": 3, "mandatory_total": 5,
        "completeness_pct": 60.0, "present": [], "mandatory_missing": [],
        "decoded_suspect": [],
    }
    expected = str(icons.icon("status-warning", 16, master=explorer.tree))

    _open_file(explorer, data, "/tmp/partial.ddd")

    assert _tree_image(explorer, _("Decoder Failures")) == expected
    assert _tree_image(explorer, _("CORRUPTED / PARTIAL FILE")) == expected


def test_the_calibration_due_wording_stays(explorer):
    """An expiring calibration is a file fact, not a driving-time infraction."""
    from datetime import datetime, timedelta, timezone

    soon = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    data = dict(CARD_DATA, activities=[DAY],
                calibrations=[{"next_calibration_date": soon,
                               "tyre_size": "315/70 R22.5",
                               "authorised_speed_kmh": 90}])
    data["metadata"] = dict(data["metadata"], is_vu=True)
    _open_file(explorer, data, "/tmp/vu.ddd")

    explorer.tree.selection_set(_node_by_title(explorer, _("Vehicle")))
    explorer._on_tree_select(SimpleNamespace())
    explorer.update()
    values = [row[1] for row in _summary_rows(explorer)]
    assert any(_("  Due in {days} days").format(days=30) in str(value)
               or "Due in" in str(value) for value in values), \
        "the calibration expiry note disappeared with the infractions"


# ── causes the window has no paragraph for (W10 and later codes) ─────────

#: W10 (code ``unrecorded_split``) as agreed, in English and in Italian.
W10_EN = ("2 h 10 min without records (card not inserted, or days missing). Read as one long "
          "rest, or as no rest, they do not meet the rule; read as two weekly rests with a "
          "short activity between them, they can. The card data cannot decide this: check "
          "with other evidence (for example a manual entry or the driver's statement).")
W10_IT = ("Ci sono 2 h 10 min senza registrazioni (carta non inserita o giorni mancanti). Lette "
          "come un unico lungo riposo, o come nessun riposo, non rispettano la regola; lette "
          "come due riposi settimanali separati da una breve attività, possono rispettarla. I "
          "dati della carta non permettono di deciderlo: serve un controllo con altre prove "
          "(per esempio un inserimento manuale o la dichiarazione del conducente).")


def _to_check(*reasons):
    return {"rule": "weekly_rests_two_weeks", "status": reg.TO_BE_CHECKED,
            "reasons": list(reasons), "unrecorded_min": 130,
            "explanation": "Core explanation. " + reg.r561.FINDING_NOTICE}


@pytest.fixture
def italian():
    import app.i18n as i18n
    assert i18n.install("it") == "it"
    try:
        yield
    finally:
        i18n.install(i18n.DEFAULT_LANGUAGE)


def test_w10_alone_has_its_own_paragraph():
    assert reg.panel_body(_to_check("unrecorded_split")) == [W10_EN]


def test_w10_with_a_derogation_keeps_both(italian):
    body = reg.panel_body(_to_check("unrecorded_split", "twelve_days"))
    assert body[0] == W10_IT
    assert len(body) == 2 and body[1].startswith("In un singolo servizio occasionale")


def test_w10_is_translated_in_every_catalog():
    """The paragraph is not the English one in any of the 33 languages."""
    import app.i18n as i18n
    try:
        for code in i18n.LANGUAGES:
            if code == i18n.DEFAULT_LANGUAGE:
                continue
            assert i18n.install(code) == code
            text = reg.panel_body(_to_check("unrecorded_split"))[0]
            assert text != W10_EN and "2" in text, code
    finally:
        i18n.install(i18n.DEFAULT_LANGUAGE)


#: W11 (code ``unrecorded_split_daily``, art. 8(4)) as agreed with DDD Normativa.
W11_EN = ("2 h 10 min without records (card not inserted, or days missing). Read as rest, or "
          "as no rest, they give more than three reduced daily rests between two weekly "
          "rests; read with a short activity inside them, the daily rests fall differently "
          "and they do not. The card data cannot decide this: check with other evidence (for "
          "example a manual entry or the driver's statement).")
W11_IT = ("Ci sono 2 h 10 min senza registrazioni (carta non inserita o giorni mancanti). Lette "
          "come riposo, o come nessun riposo, danno più di tre riposi giornalieri ridotti fra "
          "due riposi settimanali; lette con una breve attività al loro interno, i riposi "
          "giornalieri cadono in modo diverso e non ne danno più di tre. I dati della carta non "
          "permettono di deciderlo: serve un controllo con altre prove (per esempio un "
          "inserimento manuale o la dichiarazione del conducente).")


def _reduced_to_check(*reasons):
    return dict(_to_check(*reasons), rule="reduced_daily_rest_count")


def test_w11_has_its_own_paragraph():
    """Not the analysis's English text for the code: the window's own paragraph."""
    body = reg.panel_body(_reduced_to_check("unrecorded_split_daily"))
    assert body == [W11_EN]
    assert body[0] != reg.r561.REASONS["unrecorded_split_daily"]


def test_w11_in_italian(italian):
    assert reg.panel_body(_reduced_to_check("unrecorded_split_daily")) == [W11_IT]


def test_w11_is_translated_in_every_catalog():
    import app.i18n as i18n
    try:
        for code in i18n.LANGUAGES:
            if code == i18n.DEFAULT_LANGUAGE:
                continue
            assert i18n.install(code) == code
            text = reg.panel_body(_reduced_to_check("unrecorded_split_daily"))[0]
            assert text != W11_EN and "2" in text, code
    finally:
        i18n.install(i18n.DEFAULT_LANGUAGE)


def test_the_window_explains_a_split_daily_rest_result(explorer):
    data, _transport, _codes = SCENARIOS["unrecorded_split_daily"]
    _open_daily(explorer, _card(data["activities"], data.get("specific_conditions") or []))
    report = explorer._regulation["reports"][None]
    split = [f for f in report["findings"] if "unrecorded_split_daily" in f["reasons"]]
    assert split, "the sample must give a W11 result"
    date = "/".join(reversed(reg.last_day(split[0]).split("-")))
    _select(explorer, date)
    text = _panel_text(explorer)
    assert "they give more than three reduced daily rests" in text
    # The time without records between the two weekly rests (#102), never "0 min".
    assert split[0]["unrecorded_min"] > 0
    assert f"{reg.duration(split[0]['unrecorded_min'])} without records" in text
    assert "0 min without records" not in text
    assert _panel_ends_with_the_note(explorer)


def test_an_unknown_code_never_hides_a_known_cause():
    """A code with no paragraph: the core's explanation, with the known cause kept."""
    body = reg.panel_body(_to_check("a_future_code", "twelve_days"))
    assert body[0] == "Core explanation."
    assert body[1].startswith("In a single occasional passenger service the weekly rest")
    # Two unknown codes: the core's explanation once.
    assert reg.panel_body(_to_check("x", "y")) == ["Core explanation."]


def test_a_core_cause_without_a_window_text_shows_the_core_text(monkeypatch):
    """A code the core names but the window does not: the core's text for it."""
    monkeypatch.setitem(reg.r561.REASONS, "new_core_code", "Core text of the new cause.")
    body = reg.panel_body(_to_check("crew", "new_core_code"))
    assert body[0].startswith("The card does not show whether there was a second driver")
    assert body[1] == "Core text of the new cause."


def test_the_window_explains_a_split_rest_result(explorer):
    data, _transport, _codes = SCENARIOS["unrecorded_split"]
    _open_daily(explorer, _card(data["activities"], data.get("specific_conditions") or []))
    report = explorer._regulation["reports"][None]
    split = [f for f in report["findings"] if "unrecorded_split" in f["reasons"]]
    assert split, "the sample must give a W10 result"
    date = "/".join(reversed(reg.last_day(split[0]).split("-")))
    _select(explorer, date)
    text = _panel_text(explorer)
    assert "Read as one long rest, or as no rest" in text
    assert _panel_ends_with_the_note(explorer)
