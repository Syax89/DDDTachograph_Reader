"""B06: the download interval in the window, not only in the exports.

Texts agreed with DDD Normativa (``testi-avviso-scarico-B06.md``):

* the Summary's FILE block gets a "Download interval" row when the exports
  get their interval note (same rule, ``download_interval_facts``), with the
  days counted and the maximum (28 for a card, 90 for a vehicle unit), or the
  calendar days and no conclusion when the file does not reach back;
* the row is a computed judgment: the note P5-11 and its link go under the
  panel (P-2b), and its tip (what it is measured on) shows on hover and when
  the row is selected from the keyboard;
* the Legal notice gets the 28 / 90 / 56 days as a fourth paragraph, always;
* "What is not assessed" gets a "Download intervals." entry in a group of its
  own, after the Reg. 561/2006 points;
* the exports' sentences do not change.

Synthetic data only.
"""
import copy
import os
import time
from datetime import date, timedelta

import pytest

from app import i18n
from core.utils.legal_notice import download_interval_facts, download_interval_notes

pytest.importorskip("tkinter")

import app.gui as gui  # noqa: E402
from app import gui_notice  # noqa: E402
from app.gui_notice import SUMMARY, note_shown  # noqa: E402


def _days(first, count, step=1):
    start = date.fromisoformat(first)
    return [{"date": (start + timedelta(days=k * step)).strftime("%d/%m/%Y"),
             "changes": [{"activity": "REST", "time": "00:00", "card_inserted": True}]}
            for k in range(count)]


def _card(previous="2025-03-01T09:00:00+00:00", activities=None):
    return {"metadata": {"is_vu": False},
            "activities": _days("2025-03-01", 30) if activities is None else activities,
            "card_downloads": [{"download_time": previous}]}


def _vu(count=95):
    return {"metadata": {"is_vu": True},
            "activities": _days("2025-01-01", count),
            "download_activities": [{"downloading_time": "2025-01-01T09:00:00+00:00"}]}


@pytest.fixture(autouse=True)
def _english():
    i18n.install("en")
    yield
    i18n.install("en")


# ── the facts and the sentences ───────────────────────────────────────────

def test_the_facts_follow_the_exports_rule():
    (card,) = download_interval_facts(_card())
    assert (card["kind"], card["what"], card["days"], card["limit"]) == ("counted", "card", 29, 28)
    (vu,) = download_interval_facts(_vu())
    assert (vu["kind"], vu["what"], vu["days"], vu["limit"]) == ("counted", "vu", 94, 90)
    (calendar,) = download_interval_facts(_card(activities=_days("2025-03-20", 20)))
    assert (calendar["kind"], calendar["days"]) == ("calendar", 38)
    assert download_interval_facts(_card(previous="2025-03-05T09:00:00+00:00")) == []
    assert download_interval_facts({"metadata": {}}) == []
    # Same cases, same notes in the exports: one per fact.
    for data in (_card(), _vu(), _card(activities=_days("2025-03-20", 20))):
        assert len(download_interval_notes(data)) == len(download_interval_facts(data)) == 1


def test_the_row_says_what_was_counted_and_the_maximum():
    (fact,) = download_interval_facts(_card())
    assert gui_notice.download_interval_value(fact) == (
        "Days with recorded activity since the previous download (01/03/2025): 29; "
        "maximum for a driver card: 28")
    (fact,) = download_interval_facts(_vu())
    assert gui_notice.download_interval_value(fact).endswith("maximum for a vehicle unit: 90")
    (fact,) = download_interval_facts(_card(activities=_days("2025-03-20", 20)))
    assert gui_notice.download_interval_value(fact) == (
        "Calendar days since the previous download (01/03/2025): 38. The file does not "
        "reach back to it, so days with activity cannot be counted: no conclusion.")


def test_the_texts_are_translated():
    i18n.install("it")
    (fact,) = download_interval_facts(_card())
    assert gui_notice.download_interval_value(fact) == (
        "Giorni con attività registrata dopo lo scarico precedente (01/03/2025): 29; "
        "massimo per la carta conducente: 28")
    assert gui_notice.download_interval_label() == "  Intervallo di scarico"
    assert gui_notice.download_interval_tip().startswith("Misurato sui dati registrati")
    assert gui_notice.download_limits_paragraph().startswith("Limiti di scarico:")
    assert gui_notice.download_interval_not_assessed()[0] == "Intervalli di scarico."


def test_the_summary_gets_the_note_with_the_interval():
    assert note_shown(SUMMARY, download_interval=True)
    assert not note_shown(SUMMARY)


def test_the_legal_notice_has_the_limits_always():
    paragraphs = gui_notice.legal_notice_paragraphs()
    assert len(paragraphs) == 4
    assert paragraphs[3] == gui_notice.download_limits_paragraph()
    assert "28 days" in paragraphs[3] and "90 days" in paragraphs[3]
    assert "56 days" in paragraphs[3]


# ── the window ────────────────────────────────────────────────────────────

class _Dialogs:
    def __getattr__(self, _name):
        return lambda *args, **kwargs: None


@pytest.fixture
def explorer(monkeypatch):
    if not os.environ.get("DISPLAY"):
        pytest.skip("needs a display")
    monkeypatch.setattr(gui, "messagebox", _Dialogs())
    try:
        app = gui.TachoExplorer()
    except gui.tk.TclError:
        pytest.skip("no display available")
    app.geometry("1360x860")
    try:
        yield app
    finally:
        for after_id in app.tk.call("after", "info"):
            app.tk.call("after", "cancel", after_id)
        app.destroy()


def _settle(app, seconds=0.6):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.update()
        time.sleep(0.02)


def _open(app, changes):
    data = gui.TachoParser("tests/mock_data/mock_g2_card.ddd").parse()
    data = copy.deepcopy(data)
    data.update(changes)
    app._parse_done(data, "/samples/synthetic.ddd")
    _settle(app, 1.5)
    while app._parsing or app._rendering:
        _settle(app, 0.3)
    summary = next(iid for iid in app.tree.get_children("")
                   if app.tree.item(iid, "text").strip() == i18n._("Summary"))
    app.tree.selection_set(summary)
    app.tree.focus(summary)
    _settle(app)
    return summary


def _row(app, label):
    tv = app.table.tv
    return next((iid for iid in tv.get_children("")
                 if str(tv.item(iid, "values")[0]).strip() == label.strip()), None)


def test_the_summary_shows_the_row_the_note_and_the_tip(explorer):
    _open(explorer, {"activities": _days("2025-03-01", 30),
                     "card_downloads": [{"download_time": "2025-03-01T09:00:00+00:00"}]})
    row = _row(explorer, gui_notice.download_interval_label())
    assert row is not None, "no Download interval row"
    value = str(explorer.table.tv.item(row, "values")[1])
    assert value.startswith("Days with recorded activity since the previous download")
    # Right under "Period covered", in the FILE block.
    rows = list(explorer.table.tv.get_children(""))
    period = _row(explorer, i18n._("  Period covered"))
    assert rows.index(row) == rows.index(period) + 1
    # The note under the panel.
    note = explorer._judgment_note
    assert note is not None and note.winfo_manager()

    # The tip on hover, even though the value fits the wide window.
    tv = explorer.table.tv
    x, y, width, height = tv.bbox(row, "Value")
    shown = explorer._clipped_summary_cell(x + 5, y + height // 2)
    assert shown == f"{value}\n\n{gui_notice.download_interval_tip()}"

    # The tip from the keyboard: select the row.
    tv.focus_set()
    tv.selection_set(row)
    _settle(explorer, 0.3)
    tip = explorer._summary_tip_lbl
    assert tip.winfo_manager() == "place"
    assert gui_notice.download_interval_tip() in tip.cget("text")
    tv.selection_set(period)
    _settle(explorer, 0.3)
    assert not tip.winfo_manager()


def test_no_row_and_no_note_within_the_limit(explorer):
    _open(explorer, {"activities": _days("2025-03-01", 10),
                     "card_downloads": [{"download_time": "2025-02-27T09:00:00+00:00"}]})
    assert _row(explorer, gui_notice.download_interval_label()) is None
    note = explorer._judgment_note
    assert note is None or not note.winfo_manager()


def test_what_is_not_assessed_ends_with_the_download_intervals(explorer):
    window = gui_notice.show_not_assessed(explorer)
    try:
        text = window.list.get("1.0", "end").rstrip("\n")
        title, sentence = gui_notice.download_interval_not_assessed()
        assert text.endswith(f"\n{title} {sentence}")
        last_561 = gui_notice.not_assessed_items()[-1]
        assert text.index(last_561[0]) < text.index(title)
        # The opening is general now; the 561 sentence follows it.
        opening = i18n._("The program does not assess the points below.")
        assert text.index(opening) < text.index("Regulation (EC) No 561/2006")
        assert text.count("does not assess the points below") == 1
    finally:
        window.destroy()


def test_the_legal_notice_window_shows_the_limits(explorer):
    window = gui_notice.show_legal_notice(explorer)
    try:
        assert gui_notice.download_limits_paragraph() in window.text.get("1.0", "end")
    finally:
        window.destroy()
