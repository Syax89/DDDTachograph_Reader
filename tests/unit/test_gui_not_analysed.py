"""The window says which stretches the 561 analysis left out (audit 2026-12-07, P-11).

A run of more than ``LONG_GAP_DAYS`` days with no record is not judged
(``report["not_analysed"]``, Normativa's #119). The Daily Activities table has
no row for those days, so the window says it above the table, one line per
stretch, with its dates and its reason, in the chosen language; the CLI's
English explanation is never shown as such. Synthetic data only.
"""
import os
import re
from datetime import timedelta

import pytest

pytest.importorskip("tkinter")

from app import gui_regulation as reg  # noqa: E402
from app import i18n  # noqa: E402
from core.analysis import regulation_561 as r561  # noqa: E402
from tests.unit.test_gui_regulation_561 import _card, _open_daily, explorer  # noqa: E402,F401
from tests.unit.test_regulation_561 import MONDAY, make_days  # noqa: E402

#: Five days of 11 h of driving, twice, about three years apart.
WEEK = [("DRIVE", 270), ("REST", 45), ("DRIVE", 270), ("REST", 45), ("DRIVE", 120), ("REST", 690)] * 5
GAP_DAYS = make_days(WEEK) + make_days(WEEK, start=MONDAY + timedelta(days=5 + 3 * 365))
NO_GAP_DAYS = make_days(WEEK) + make_days(WEEK, start=MONDAY + timedelta(days=5 + 10))

LINE_EN = ("Not analysed (UTC): 03/02/2024 → 07/12/2026. This stretch is part of a gap of "
           f"more than {r561.LONG_GAP_DAYS} days with no record, so nothing in it is judged; "
           "reduced daily rests (art. 8(4)) are counted afresh after it. A wrong date in the "
           "file can leave such a gap too.")
LINE_IT = ("Non analizzato (UTC): 03/02/2024 → 07/12/2026. Questo tratto fa parte di un vuoto "
           f"di oltre {r561.LONG_GAP_DAYS} giorni senza registrazioni, quindi al suo interno non "
           "viene valutato nulla; i riposi giornalieri ridotti (art. 8, par. 4) si contano da "
           "capo dopo di esso. Anche una data errata nel file può lasciare un vuoto simile.")


def _report(days):
    return r561.analyse_days(days)


def test_a_long_gap_gives_one_line_with_its_dates_and_reason():
    report = _report(GAP_DAYS)
    (gap,) = report["not_analysed"]
    assert (gap["start"], gap["end"]) == ("2024-02-03T00:00Z", "2026-12-08T00:00Z")
    assert reg.not_analysed(report) == [LINE_EN]
    i18n.install("it")
    try:
        assert reg.not_analysed(report) == [LINE_IT]
    finally:
        i18n.install("en")


def test_the_number_of_days_is_the_core_s_long_gap_limit(monkeypatch):
    """The line says LONG_GAP_DAYS, read from the core, not a number written in the text."""
    report = _report(GAP_DAYS)
    assert f"more than {r561.LONG_GAP_DAYS} days" in reg.not_analysed(report)[0]
    assert r561.LONG_GAP_DAYS == 56
    monkeypatch.setattr(r561, "LONG_GAP_DAYS", 70)
    (line,) = reg.not_analysed(report)
    assert "more than 70 days" in line and "56" not in line


def test_no_gap_no_line_and_an_unknown_reason_gets_the_plain_sentence():
    assert reg.not_analysed(_report(NO_GAP_DAYS)) == []
    assert reg.not_analysed({"status": "not_applicable"}) == []
    assert reg.not_analysed(None) == []
    report = {"status": "analysed", "not_analysed": [
        {"start": "2024-02-03T00:00Z", "end": "2024-05-01T00:00Z", "reason": "other",
         "explanation": "English text that must not reach the window"}]}
    assert reg.not_analysed(report) == [
        "Not analysed (UTC): 03/02/2024 → 30/04/2024. This stretch is left out of the analysis."]


def test_every_catalog_translates_the_lines():
    report = _report(GAP_DAYS)
    other = {"status": "analysed", "not_analysed": [
        {"start": "2024-02-03T00:00Z", "end": "2024-05-01T00:00Z", "reason": "other"}]}
    english = reg.not_analysed(report) + reg.not_analysed(other)
    try:
        for code in i18n.LANGUAGES:
            if code == i18n.DEFAULT_LANGUAGE:
                continue
            i18n.install(code)
            shown = reg.not_analysed(report) + reg.not_analysed(other)
            for line, base in zip(shown, english, strict=True):
                assert line != base, code
                assert "03/02/2024" in line, code
            assert "07/12/2026" in shown[0] and "30/04/2024" in shown[1], code
            assert re.search(r"8", shown[0]), code      # the article is cited
            assert str(r561.LONG_GAP_DAYS) in shown[0], code
    finally:
        i18n.install("en")


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_the_window_shows_the_line_above_the_table(explorer):  # noqa: F811
    _open_daily(explorer, _card(GAP_DAYS))
    explorer.update()
    label = explorer.__dict__.get("_not_analysed_label")
    assert label is not None and label.winfo_ismapped()
    assert label.cget("text") == LINE_EN
    assert label.master is explorer._transport_frame.master


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_a_card_without_a_long_gap_has_no_line(explorer):  # noqa: F811
    _open_daily(explorer, _card(NO_GAP_DAYS))
    explorer.update()
    assert explorer.__dict__.get("_not_analysed_label") is None
