"""The window gives the card-out periods (art. 34(3)) as one note, apart from the results.

``report["card_gaps"]`` is information: the window says it once, in one line at the end of the
status bar (no room taken from the table), and opens the list of the periods in a window of
its own. It is in no count, no KPI card and no panel. Synthetic data only.
"""
import os

import pytest

pytest.importorskip("tkinter")

from tkinter import font as tkfont  # noqa: E402

from app import gui_notice as notice  # noqa: E402
from app import gui_regulation as reg  # noqa: E402
from app import i18n  # noqa: E402
from app.gui_base import _px  # noqa: E402
from core.analysis import regulation_561 as r561  # noqa: E402
from tests.unit.test_gui_regulation_561 import _card, _kpi_value, _open_daily, explorer  # noqa: E402,F401
from tests.unit.test_regulation_561 import LEAD, make_days  # noqa: E402

BETWEEN = [("DRIVE", 120), ("REST", 30), ("DRIVE", 60)]
WITH_GAPS = make_days(LEAD + BETWEEN + [("UNKNOWN", 600)] + BETWEEN + [("UNKNOWN", 300), ("WORK", 60)])
WITHOUT = make_days(LEAD + BETWEEN + [("REST", 600), ("WORK", 60)])

NOTE_EN = "Card out, no manual entry (art. 34(3)): 2. Data of the card, not an infringement."
SHORT_EN = "Card out, no manual entry (art. 34(3)): 2."
NOTE_IT = "Carta estratta senza inserimento manuale (art. 34, par. 3): 2. Dato della carta, non un'infrazione."
EXPLANATION_EN = ("Periods with the card out and no manual entry (art. 34(3) of Regulation (EU) No "
                  "165/2014): 2. Data of the card, not an infringement: they are not counted among the "
                  "results. The card does not show what the driver did: the gap is not proof of rest or "
                  "of a break, but the unrecorded time is read like any unrecorded period, so the "
                  "favourable reading takes it as rest and can turn an infringement into “To be checked”.")
LINES_EN = ["01/01/2024 09:30 → 01/01/2024 19:30 (UTC): card out for 10 h, 10 h not covered by a manual entry.",
            "01/01/2024 23:00 → 02/01/2024 04:00 (UTC): card out for 5 h, 5 h not covered by a manual entry."]


def test_the_note_gives_the_number_and_says_it_is_no_result():
    report = r561.analyse_days(WITH_GAPS)
    assert report["card_gaps"]["count"] == 2
    assert reg.card_gap_note(report) == NOTE_EN
    assert reg.card_gap_lines(report) == LINES_EN
    assert reg.card_gap_explanation(report) == EXPLANATION_EN
    assert reg.card_gap_note_short(report) == SHORT_EN
    assert reg.card_gap_note_compact(report) == "\u24d8 34(3): 2"
    i18n.install("it")
    try:
        assert reg.card_gap_note(report) == NOTE_IT
    finally:
        i18n.install("en")


def test_no_period_no_note():
    report = r561.analyse_days(WITHOUT)
    assert report["card_gaps"]["count"] == 0
    assert reg.card_gap_note(report) is None and reg.card_gap_lines(report) == []
    assert reg.card_gap_note({"status": "not_applicable"}) is None
    assert reg.card_gap_note(None) is None and reg.card_gap_lines(None) == []
    assert reg.card_gap_note_short(report) is None and reg.card_gap_note_compact(report) is None
    assert reg.card_gap_explanation(report) is None
    assert reg.card_gap_lines({"status": "analysed", "card_gaps": {"items": [{"start": "x"}, "y"]}}) == []


def test_every_catalog_translates_the_note_the_explanation_and_the_lines():
    report = r561.analyse_days(WITH_GAPS)
    def texts():
        return (reg.card_gap_note(report), reg.card_gap_note_short(report),
                reg.card_gap_explanation(report), reg.card_gap_lines(report)[0])
    english = texts()
    try:
        for code in i18n.LANGUAGES:
            if code == i18n.DEFAULT_LANGUAGE:
                continue
            i18n.install(code)
            shown = texts()
            for text, base in zip(shown, english, strict=True):
                assert text != base, code
            assert shown[0].startswith(shown[1]) and "2" in shown[1] and "2" in shown[2], code
            assert "01/01/2024 09:30" in shown[3], code
    finally:
        i18n.install("en")


def _settle(window, size="900x560"):
    window.geometry(size)
    for _ in range(8):
        window.update()


def _whole_rows(tv):
    height = tv.winfo_height()
    return [iid for iid in tv.get_children("")
            if (box := tv.bbox(iid)) and box[1] + box[3] <= height]


def _forms(view):
    """The three forms of the note in the current language, longest first."""
    report = view._regulation_report(view._dashboard_data)
    return [reg.card_gap_note(report), reg.card_gap_note_short(report), reg.card_gap_note_compact(report)]


def _cut(widget):
    return widget.winfo_width() < widget.winfo_reqwidth()


def _assert_form_rule(view, code=""):
    """The rule, whatever the fonts of the machine: the longest form that fits, never cut.

    A form longer than the one shown would not have fitted beside the rest of the
    bar; a whole note or first sentence takes nothing from the status text.
    """
    label = view._card_gaps_label
    forms, shown = _forms(view), str(label.cget("text"))
    assert shown in forms, (code, shown)
    assert label.winfo_ismapped() and not _cut(label), (code, shown, label.winfo_width(), label.winfo_reqwidth())
    bar = label.master
    room = bar.winfo_width() - sum(w.winfo_reqwidth() for w in bar.pack_slaves() if w is not label) - _px(16)
    measure = tkfont.Font(font=label.cget("font")).measure
    padding = label.winfo_reqwidth() - measure(shown)
    for longer in forms[:forms.index(shown)]:
        assert measure(longer) + padding > room, (code, shown, longer, room)
    if shown != forms[-1]:
        assert label.winfo_reqwidth() <= room and not _cut(view.status), (code, shown, room)


def _open_periods(view):
    """Click the note and return the window it opens."""
    view._card_gaps_open()
    for _ in range(4):
        view.update()
    window = notice.CardGapsWindow._open_window
    assert window is not None and window.winfo_exists()
    return window


def _close(window):
    window._on_close()


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_the_window_shows_the_note_in_the_status_bar_and_the_periods_in_a_window(explorer):  # noqa: F811
    _settle(explorer, "1100x700")
    _open_daily(explorer, _card(WITH_GAPS))
    explorer.update()
    label = explorer.__dict__.get("_card_gaps_label")
    assert label is not None and label.winfo_ismapped()
    assert label.master is explorer.integrity_banner.master
    _assert_form_rule(explorer)
    window = _open_periods(explorer)
    try:
        text = window.list
        assert text.get("1.0", "end").strip().splitlines() == [EXPLANATION_EN] + LINES_EN
        assert window.title() == SHORT_EN
    finally:
        _close(window)
    assert notice.CardGapsWindow._open_window is None


def _status_leaving(view, room):
    """Fill the status text until only about *room* pixels are left to the note."""
    bar = view.status.master
    target = bar.winfo_width() - view.integrity_banner.winfo_reqwidth() - _px(16) - room
    measure = tkfont.Font(font=view.status.cget("font") or "TkDefaultFont").measure
    view.status.config(text="")
    empty = view.status.winfo_reqwidth()
    view.status.config(text="i" * max(0, (target - empty) // measure("i")))


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_the_note_has_its_room_before_the_status_text_and_the_integrity_link(explorer):  # noqa: F811
    """Each form in turn, with the room made by the status text, not by a font or a screen."""
    _open_daily(explorer, _card(WITH_GAPS))
    explorer.update()
    label = explorer._card_gaps_label
    full, short, compact = _forms(explorer)
    measure = tkfont.Font(font=label.cget("font")).measure
    padding = label.winfo_reqwidth() - measure(str(label.cget("text")))
    explorer.integrity_banner.config(text="1 integrity warning")
    _settle(explorer, f"{measure(full) + explorer.integrity_banner.winfo_reqwidth() + _px(200)}x700")
    wanted = [(measure(full) + padding + 30, full),
              ((measure(short) + measure(full)) // 2 + padding, short),
              (measure(compact) // 2, compact)]
    for room, form in wanted:
        _status_leaving(explorer, room)
        explorer._card_gaps_fit()
        explorer.update()
        assert str(label.cget("text")) == form
        _assert_form_rule(explorer)
        assert not _cut(explorer.integrity_banner)
    # A status text far too long: it is what gives way.
    explorer.status.config(text="i" * 2000)
    explorer._card_gaps_fit()
    explorer.update()
    assert str(label.cget("text")) == compact and not _cut(label)
    assert _cut(explorer.status) and not _cut(explorer.integrity_banner)
    # A link wider than the whole bar: the note still keeps its own room.
    explorer.integrity_banner.config(text="w" * 2000)
    explorer._card_gaps_fit()
    explorer.update()
    assert str(label.cget("text")) == compact and not _cut(label)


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
    assert explorer.__dict__.get("_card_gaps_label") is None


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_the_note_goes_with_the_view(explorer):  # noqa: F811
    bar = explorer.status.master
    before = bar.pack_slaves()
    _open_daily(explorer, _card(WITH_GAPS))
    explorer.update()
    label = explorer._card_gaps_label
    explorer._cleanup_regulation_view()
    assert explorer._card_gaps_label is None
    assert not label.winfo_exists()
    assert bar.pack_slaves() == before


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_in_every_language_at_the_minimum_size_the_note_takes_no_room_and_the_periods_are_seen(explorer):  # noqa: F811
    """900x560, the note not switched off: the table keeps what it has without the note.

    The note is shown in the longest form that fits and is never cut, the
    integrity link stays on screen, and the window of the periods shows every period line (visible, not
    only present in the widget) and lies on the screen.
    """
    try:
        for code in i18n.LANGUAGES:
            i18n.install(code)
            _settle(explorer)
            _open_daily(explorer, _card(WITH_GAPS))
            _settle(explorer)
            label = explorer._card_gaps_label
            assert label is not None and label.winfo_ismapped(), code
            tv = explorer.table.tv
            with_note = (len(_whole_rows(tv)), tv.winfo_height())
            _assert_form_rule(explorer, code)
            # The note ends inside the window; the link beside it is whole whenever
            # the two fit in the bar together (the note has its room first).
            right = label.winfo_rootx() + label.winfo_width() - explorer.winfo_rootx()
            assert 0 <= right <= explorer.winfo_width(), code
            banner = explorer.integrity_banner
            if banner.winfo_reqwidth() + label.winfo_reqwidth() <= label.master.winfo_width() - _px(16):
                assert not _cut(banner), code
            assert explorer.integrity_banner.winfo_rootx() + explorer.integrity_banner.winfo_width() \
                <= explorer.winfo_rootx() + explorer.winfo_width(), code
            shown = label.cget("text")
            report = explorer._regulation_report(explorer._dashboard_data)
            # Whatever form is shown, its tip is the whole note in this language, read on
            # keyboard focus, whole inside the window; with the whole note shown, no tip.
            tip = explorer._card_gaps_tip
            assert tip.cget("text") == reg.card_gap_note(report), code
            label.focus_force()
            for _ in range(4):
                explorer.update()
            if shown == reg.card_gap_note(report):
                assert not tip.winfo_ismapped(), code
            else:
                assert tip.winfo_ismapped() and tip.cget("text").strip(), code
                assert tip.winfo_width() >= tip.winfo_reqwidth(), code
                assert tip.winfo_rootx() >= explorer.winfo_rootx(), code
                assert tip.winfo_rootx() + tip.winfo_width() <= explorer.winfo_rootx() + explorer.winfo_width(), code
                assert tip.winfo_rooty() >= explorer.winfo_rooty(), code
                assert tip.winfo_rooty() + tip.winfo_height() <= label.winfo_rooty(), code
                explorer.focus_force()
                for _ in range(4):
                    explorer.update()
                assert not tip.winfo_ismapped(), code
            label.pack_forget()
            _settle(explorer)
            assert (len(_whole_rows(tv)), tv.winfo_height()) == with_note, code
            window = _open_periods(explorer)
            try:
                window.update()
                assert window.list.winfo_ismapped(), code
                for number in (1, 2, 3):            # the explanation, then each period, in view
                    assert window.list.dlineinfo(f"{number}.0") is not None, (code, number)
                assert window.winfo_rootx() >= 0 and window.winfo_rooty() >= 0, code
                assert window.winfo_rootx() + window.winfo_width() <= window.winfo_screenwidth(), code
                assert window.winfo_rooty() + window.winfo_height() <= window.winfo_screenheight(), code
            finally:
                _close(window)
    finally:
        i18n.install("en")
