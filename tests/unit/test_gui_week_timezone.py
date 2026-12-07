"""F05 in the window: "Weeks in:", the time zone the 561 analysis counts the weeks in.

Beside "Transport type:", a menu offers UTC (the default, the time the
tachograph records) and the European IANA zones; any other IANA name can be
typed. The choice runs the analysis of the CLI again (``analyse_result(...,
week_timezone=...)``) on a worker thread and is kept for the next session. A
name the analysis refuses changes nothing and says so beside the menu; a saved
name this computer does not know falls back to UTC, visibly. The explanation of
a result that depends on the weeks says which zone counted them.

Texts agreed with DDD Normativa (``regola-fuso-settimane-F05.md`` §4.1, §4.2).
Synthetic data only.
"""
import os
import threading
from datetime import date

import pytest

pytest.importorskip("tkinter")

from app import gui_regulation as reg  # noqa: E402
from app import i18n  # noqa: E402
from app.i18n import _  # noqa: E402
from core.analysis import regulation_561 as r561  # noqa: E402
from tests.unit.test_gui_regulation_561 import (  # noqa: E402
    _card,
    _open_daily,
    _panel_text,
    _select,
    _wait,
    explorer,  # noqa: F401  (the fixture)
)
from tests.unit.test_regulation_561 import make_days  # noqa: E402

pytestmark = pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")

#: Twelve days of 9 h of driving in a row: more than 56 h in a fixed week, a
#: weekly-driving infringement whose week depends on the zone.
LONG_WEEKS = make_days([("WORK", 60), ("REST", 600)]
                       + [("DRIVE", 270), ("REST", 45), ("DRIVE", 270), ("REST", 600)] * 12
                       + [("WORK", 60)], pad="WORK", start=date(2025, 5, 5))

TIP_IT = ("La settimana va dal lunedì alle 00:00 alla domenica alle 24:00 nel fuso scelto. "
          "Il tachigrafo registra in UTC e il Regolamento non indica un fuso: un risultato "
          "vicino all'inizio o alla fine di una settimana può cambiare.")


def _ready(app, zone):
    state = app._regulation
    menu = app.__dict__.get("_week_menu")
    return (state["zone"] == zone and None in state["reports"] and menu is not None
            and "disabled" not in menu.state())


def _choose(app, text, key="<Return>"):
    menu = app._week_menu
    menu.set(text)
    menu.focus_force()
    menu.event_generate(key) if key else app._choose_week_zone(text)


def _weekly_row(app):
    report = app._regulation["reports"][None]
    weekly = [f for f in report["findings"] if f["rule"] == r561.RULE_WEEKLY_DRIVING]
    assert weekly, "the sample must give a weekly-driving result"
    return "/".join(reversed(reg.last_day(weekly[0]).split("-")))


# ── the texts ─────────────────────────────────────────────────────────────

def test_the_texts_are_the_agreed_ones():
    assert reg.zone_label() == "Weeks in:"
    assert reg.zone_names()[0] == "UTC (tachograph time)"
    assert reg.zone_tip() == ("The week runs from Monday 00:00 to Sunday 24:00 in this time "
                              "zone. The tachograph records UTC and the Regulation does not "
                              "name a time zone: a result near the start or end of a week "
                              "can differ.")
    weekly = [{"rule": r561.RULE_WEEKLY_DRIVING}]
    assert reg.zone_line(weekly, "UTC") == "Weeks counted in UTC."
    assert reg.zone_line(weekly, "Europe/Rome") == (
        "Weeks counted in Europe/Rome. The dates of weekly results are those of that "
        "week; other dates and times are in UTC.")
    assert reg.zone_line([{"rule": r561.RULE_DAILY_REST}], "UTC") is None
    i18n.install("it")
    try:
        assert reg.zone_label() == "Settimane in:"
        assert reg.zone_names()[0] == "UTC (ora del tachigrafo)"
        assert reg.zone_tip() == TIP_IT
        assert reg.zone_line(weekly, "Europe/Rome") == (
            "Settimane contate in Europe/Rome. Le date dei risultati settimanali sono "
            "quelle di tale settimana; le altre date e gli orari sono in UTC.")
    finally:
        i18n.install("en")


def test_every_catalog_translates_the_menu():
    texts = (reg.zone_label, lambda: reg.zone_names()[0], reg.zone_tip,
             lambda: reg.zone_error("X", "UTC"), lambda: reg.saved_zone_error("X"),
             lambda: reg.zone_line([{"rule": r561.RULE_WEEKLY_DRIVING}], "UTC"))
    english = [text() for text in texts]
    try:
        for code in i18n.LANGUAGES:
            if code == i18n.DEFAULT_LANGUAGE:
                continue
            i18n.install(code)
            shown = [text() for text in texts]
            assert all(a != b for a, b in zip(shown, english, strict=True)), code
            assert "X" in shown[3] and "UTC" in shown[3] and "X" in shown[4], code
    finally:
        i18n.install("en")


def test_the_zones_are_the_analysis_s():
    names = reg.zone_names()
    assert "Europe/Rome" in names and "Europe/Lisbon" in names
    assert reg.checked_zone(names[0]) == reg.checked_zone("UTC") == "UTC"
    assert reg.checked_zone(" Europe/Rome ") == "Europe/Rome"
    for wrong in ("Europe/Atlantis", "UTC+2", "", "Rome"):
        with pytest.raises(ValueError):
            reg.checked_zone(wrong)


# ── the menu ──────────────────────────────────────────────────────────────

def test_the_menu_sits_beside_the_transport_type_on_utc(explorer):  # noqa: F811
    _open_daily(explorer, _card(LONG_WEEKS))
    menu, transport = explorer._week_menu, explorer._transport_menu
    assert menu.master is transport.master
    assert menu.get() == "UTC (tachograph time)"
    assert explorer._regulation["reports"][None]["week_timezone"] == "UTC"


def test_choosing_a_zone_analyses_again_off_the_window_thread(explorer, monkeypatch):  # noqa: F811
    _open_daily(explorer, _card(LONG_WEEKS))
    threads, real = [], reg.analyse

    def spy(parsed, transport=None, zone=reg.UTC):
        threads.append((threading.current_thread(), zone))
        return real(parsed, transport, zone)
    monkeypatch.setattr(reg, "analyse", spy)
    _choose(explorer, "Europe/Rome", key="<<ComboboxSelected>>")
    assert "disabled" in explorer._week_menu.state()          # busy, the window is not
    _wait(explorer, lambda: _ready(explorer, "Europe/Rome"))
    assert threads and all(t is not threading.main_thread() and z == "Europe/Rome"
                           for t, z in threads)
    report = explorer._regulation["reports"][None]
    assert report["week_timezone"] == "Europe/Rome"
    data = explorer._dashboard_data
    assert report == r561.analyse_result(data, week_timezone="Europe/Rome")   # = the CLI's
    assert explorer._week_menu.get() == "Europe/Rome"
    assert i18n.saved_week_timezone() == "Europe/Rome"
    # Back to UTC and to Rome again: the reports computed before are reused.
    threads.clear()
    _choose(explorer, reg.zone_names()[0], key="<<ComboboxSelected>>")
    _wait(explorer, lambda: _ready(explorer, "UTC"))
    assert explorer._regulation["reports"][None]["week_timezone"] == "UTC"
    _choose(explorer, "Europe/Rome", key="<<ComboboxSelected>>")
    _wait(explorer, lambda: _ready(explorer, "Europe/Rome"))
    assert threads == []


def test_the_explanation_says_which_zone_counted_the_weeks(explorer):  # noqa: F811
    _open_daily(explorer, _card(LONG_WEEKS))
    _select(explorer, _weekly_row(explorer))
    assert "Weeks counted in UTC." in _panel_text(explorer)
    _choose(explorer, "Europe/Rome")
    _wait(explorer, lambda: _ready(explorer, "Europe/Rome"))
    _select(explorer, _weekly_row(explorer))
    assert "Weeks counted in Europe/Rome." in _panel_text(explorer)


def test_the_weekly_results_are_dated_with_the_week_of_the_zone(explorer):  # noqa: F811
    """F05 §7: the heading gives the week of Rome; the row stays the UTC one."""
    _open_daily(explorer, _card(LONG_WEEKS))
    utc_row = _weekly_row(explorer)
    _select(explorer, utc_row)
    assert "(Europe/Rome)" not in _panel_text(explorer)
    _choose(explorer, "Europe/Rome")
    _wait(explorer, lambda: _ready(explorer, "Europe/Rome"))
    report = explorer._regulation["reports"][None]
    weekly = [f for f in report["findings"] if f["rule"] in reg.WHOLE_WEEK_RULES]
    others = [f for f in report["findings"] if f["rule"] not in reg.WHOLE_WEEK_RULES]
    assert weekly and all("local_start" in f for f in weekly)
    row = _weekly_row(explorer)
    assert row == utc_row                     # placed by its UTC end, as before
    _select(explorer, row)
    text = _panel_text(explorer)
    first = next(f for f in weekly if f["rule"] == r561.RULE_WEEKLY_DRIVING)
    assert reg.panel_title(first, "Europe/Rome") in text
    assert reg.period_text(first, "Europe/Rome").endswith("(Europe/Rome)")
    assert reg.zone_line([first], "Europe/Rome") in text
    for finding in others:
        assert "(Europe/Rome)" not in reg.panel_title(finding, "Europe/Rome")


def test_a_name_that_is_no_zone_changes_nothing_and_says_why(explorer, monkeypatch):  # noqa: F811
    _open_daily(explorer, _card(LONG_WEEKS))
    calls, real = [], reg.analyse
    monkeypatch.setattr(reg, "analyse", lambda *a, **k: calls.append(a))
    _choose(explorer, "Europe/Atlantis")
    explorer.update()
    error = explorer._zone_error_label
    assert error.winfo_ismapped()
    assert error.cget("text") == reg.zone_error("Europe/Atlantis", "UTC")
    assert explorer._week_menu.get() == "UTC (tachograph time)"
    assert explorer._regulation["zone"] == "UTC" and calls == []
    assert i18n.saved_week_timezone() == "UTC"
    # A good name afterwards clears the message. (Not monkeypatch.undo(): it
    # would also undo the conftest's own settings file and write the user's.)
    monkeypatch.setattr(reg, "analyse", real)
    _choose(explorer, "Europe/Berlin")
    _wait(explorer, lambda: _ready(explorer, "Europe/Berlin"))
    assert not explorer._zone_error_label.cget("text")


def test_a_typed_name_left_without_enter_is_not_a_choice(explorer):  # noqa: F811
    _open_daily(explorer, _card(LONG_WEEKS))
    menu = explorer._week_menu
    menu.focus_force()
    explorer.update()
    menu.set("Europe/Ro")
    explorer._transport_menu.focus_force()
    explorer.update()
    assert menu.get() == "UTC (tachograph time)"
    assert explorer._regulation["zone"] == "UTC"


def test_a_saved_zone_is_used_and_an_unknown_one_is_not(explorer):  # noqa: F811
    assert i18n.save_week_timezone("Europe/Athens")
    explorer.__dict__.pop("_week_timezone", None)
    _open_daily(explorer, _card(LONG_WEEKS))
    assert explorer._regulation["reports"][None]["week_timezone"] == "Europe/Athens"
    assert explorer._week_menu.get() == "Europe/Athens"

    assert i18n.save_week_timezone("Mars/Olympus")
    explorer.__dict__.pop("_week_timezone", None)
    _open_daily(explorer, _card(LONG_WEEKS), "/tmp/altra_carta.ddd")
    assert explorer._regulation["zone"] == "UTC"
    assert explorer._week_menu.get() == "UTC (tachograph time)"
    error = explorer._zone_error_label
    assert error.winfo_ismapped() and "Mars/Olympus" in error.cget("text")
    assert error.cget("text") == _(
        "The time zone saved last time, “{name}”, is not known on this computer: "
        "the weeks are counted in UTC.").format(name="Mars/Olympus")
