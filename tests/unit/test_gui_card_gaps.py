"""The window gives the card-out periods (art. 34(3)) as one note, apart from the results.

``report["card_gaps"]`` is information: the window says it once, above the table, with the
list of the periods behind a button. It is in no count, no KPI card and no panel. Synthetic
data only.
"""
import os

import pytest

pytest.importorskip("tkinter")

from app import gui_regulation as reg  # noqa: E402
from app import i18n  # noqa: E402
from core.analysis import regulation_561 as r561  # noqa: E402
from tests.unit.test_gui_regulation_561 import _card, _kpi_value, _open_daily, explorer  # noqa: E402,F401
from tests.unit.test_regulation_561 import LEAD, make_days  # noqa: E402

BETWEEN = [("DRIVE", 120), ("REST", 30), ("DRIVE", 60)]
WITH_GAPS = make_days(LEAD + BETWEEN + [("UNKNOWN", 600)] + BETWEEN + [("UNKNOWN", 300), ("WORK", 60)])
WITHOUT = make_days(LEAD + BETWEEN + [("REST", 600), ("WORK", 60)])

NOTE_EN = "Card out, no manual entry (art. 34(3)): 2. Data of the card, not an infringement."
NOTE_IT = "Carta estratta senza inserimento manuale (art. 34, par. 3): 2. Dato della carta, non un'infrazione."
EXPLANATION_EN = ("Periods with the card out and no manual entry (art. 34(3) of Regulation (EU) No "
                  "165/2014): 2. Data of the card, not an infringement: they are not counted among the "
                  "results. The card does not show what the driver did; it is not read as rest or as a break.")
LINES_EN = ["01/01/2024 09:30 → 01/01/2024 19:30 (UTC): card out for 10 h, 10 h not covered by a manual entry.",
            "01/01/2024 23:00 → 02/01/2024 04:00 (UTC): card out for 5 h, 5 h not covered by a manual entry."]


def test_the_note_gives_the_number_and_says_it_is_no_result():
    report = r561.analyse_days(WITH_GAPS)
    assert report["card_gaps"]["count"] == 2
    assert reg.card_gap_note(report) == NOTE_EN
    assert reg.card_gap_lines(report) == LINES_EN
    assert reg.card_gap_explanation(report) == EXPLANATION_EN
    i18n.install("it")
    try:
        assert reg.card_gap_note(report) == NOTE_IT
        assert reg.card_gap_button(False) == "Mostra i periodi" and reg.card_gap_button(True) == "Nascondi i periodi"
    finally:
        i18n.install("en")


def test_no_period_no_note():
    report = r561.analyse_days(WITHOUT)
    assert report["card_gaps"]["count"] == 0
    assert reg.card_gap_note(report) is None and reg.card_gap_lines(report) == []
    assert reg.card_gap_note({"status": "not_applicable"}) is None
    assert reg.card_gap_note(None) is None and reg.card_gap_lines(None) == []
    assert reg.card_gap_explanation(report) is None
    assert reg.card_gap_lines({"status": "analysed", "card_gaps": {"items": [{"start": "x"}, "y"]}}) == []


def test_every_catalog_translates_the_note_the_lines_and_the_button():
    report = r561.analyse_days(WITH_GAPS)
    english = (reg.card_gap_note(report), reg.card_gap_explanation(report), reg.card_gap_lines(report)[0], reg.card_gap_button(False),
               reg.card_gap_button(True))
    try:
        for code in i18n.LANGUAGES:
            if code == i18n.DEFAULT_LANGUAGE:
                continue
            i18n.install(code)
            shown = (reg.card_gap_note(report), reg.card_gap_explanation(report), reg.card_gap_lines(report)[0], reg.card_gap_button(False),
                     reg.card_gap_button(True))
            for text, base in zip(shown, english, strict=True):
                assert text != base, code
            assert "01/01/2024 09:30" in shown[2] and "2" in shown[0] and "2" in shown[1], code
    finally:
        i18n.install("en")


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_the_window_shows_the_note_and_the_list_only_on_request(explorer):  # noqa: F811
    _open_daily(explorer, _card(WITH_GAPS))
    explorer.update()
    frame = explorer.__dict__.get("_card_gaps_frame")
    assert frame is not None and frame.winfo_ismapped()
    row = frame.winfo_children()[0]
    texts = [child.cget("text") for child in row.winfo_children() if child.winfo_class() == "Label"]
    assert texts == [NOTE_EN]
    detail = explorer._card_gaps_detail
    assert not detail.winfo_ismapped()
    explorer._card_gaps_toggle()
    explorer.update()
    assert detail.winfo_ismapped()
    assert detail.get("1.0", "end").strip().splitlines() == [EXPLANATION_EN, ""] + LINES_EN
    explorer._card_gaps_toggle()
    explorer.update()
    assert not detail.winfo_ismapped()


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_the_periods_are_in_no_count_of_the_window(explorer):  # noqa: F811
    """The same card with its nights entered or not: the counts of the window are the analysis's own."""
    _open_daily(explorer, _card(WITH_GAPS))
    explorer.update()
    report = explorer._regulation_report(explorer._dashboard_data)
    assert report["card_gaps"]["count"] == 2
    infringements, to_check = reg.card_titles()
    assert _kpi_value(explorer, infringements).cget("text") == str(report["summary"]["infringements"])
    assert _kpi_value(explorer, to_check).cget("text") == str(report["summary"]["indeterminate"])
    assert not [f for f in report["findings"] if f["article"] == "Art. 34(3) Reg. 165/2014"]


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_a_card_without_a_period_has_no_note(explorer):  # noqa: F811
    _open_daily(explorer, _card(WITHOUT))
    explorer.update()
    assert explorer.__dict__.get("_card_gaps_frame") is None


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_the_note_fits_the_minimum_window_and_leaves_a_row(explorer):  # noqa: F811
    """At 900x560 the note is whole on screen (wrapped, not cut) and the table keeps a row."""
    explorer.geometry("900x560")
    for _ in range(8):
        explorer.update()
    _open_daily(explorer, _card(WITH_GAPS))
    for _ in range(8):
        explorer.update()
    frame = explorer._card_gaps_frame
    assert frame.winfo_ismapped()
    top = frame.winfo_rooty() - explorer.winfo_rooty()
    assert top >= 0 and top + frame.winfo_height() <= explorer.winfo_height()
    label = [w for w in frame.winfo_children()[0].winfo_children() if w.winfo_class() == "Label"][0]
    assert label.winfo_height() >= label.winfo_reqheight()
    tv = explorer.table.tv
    whole = [iid for iid in tv.get_children("")
             if (box := tv.bbox(iid)) and box[1] + box[3] <= tv.winfo_height()]
    assert len(whole) >= 1
