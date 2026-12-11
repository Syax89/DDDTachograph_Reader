"""At the window's minimum size (900×560) every part of a view keeps its room.

* Daily Activities of a driver card with Reg. 561/2006 results: the KPI cards
  go compact and the 561 panel keeps two lines, so the table shows whole rows
  (it used to get none); the dates are not squeezed; no caption is cut.
* A day's speed chart: the "s recorded" row stays on screen, and no y-axis
  label is drawn over the "90 km/h" of the threshold line.

Every catalog, synthetic data only.
"""
import pytest

pytest.importorskip("tkinter")

from app import gui_regulation as reg  # noqa: E402
from app import i18n  # noqa: E402
import app.gui as gui  # noqa: E402
from tests.unit import regulation_561_samples as samples  # noqa: E402
from tests.unit.test_gui_regulation_561 import _card, _Dialogs, _open_daily  # noqa: E402
from tests.unit.test_i18n_minimum_window import _show_speed_day  # noqa: E402

MINIMUM = "900x560"
LARGE = "1360x860"


@pytest.fixture(scope="module")
def app():
    original = gui.messagebox
    gui.messagebox = _Dialogs()
    try:
        window = gui.TachoExplorer()
    except gui.tk.TclError:
        gui.messagebox = original
        pytest.skip("no display available")
    try:
        yield window
    finally:
        i18n.install("en")
        window.destroy()
        gui.messagebox = original


def _settle(window, size):
    window.geometry(size)
    for _ in range(8):
        window.update()


def _whole_rows(tv):
    height = tv.winfo_height()
    return [iid for iid in tv.get_children("")
            if (box := tv.bbox(iid)) and box[1] + box[3] <= height]


def _clipped(label):
    return label.winfo_reqwidth() > label.winfo_width() + 2


@pytest.mark.parametrize("lang", list(i18n.LANGUAGES))
def test_the_daily_table_keeps_whole_rows_at_the_minimum_size(app, lang, monkeypatch):
    # The note of the card-out periods has its own row (tests/unit/test_gui_card_gaps.py checks
    # that it fits); here the table's room is measured without it.
    monkeypatch.setattr(reg, "card_gap_note", lambda report: None)
    i18n.install(lang)
    _settle(app, MINIMUM)
    _open_daily(app, _card(samples.FLEET_WEEK))
    _settle(app, MINIMUM)
    tv = app.table.tv
    assert len(_whole_rows(tv)) >= 3, f"{lang}: {len(_whole_rows(tv))} whole rows"
    cards = app._kpi_frame.kpi_cards
    assert all(card.kpi_compact for card in cards)
    for card in cards:
        caption, value = card.kpi_labels
        assert not _clipped(caption), f"{lang}: {caption.cget('text')!r} is cut"
        assert not _clipped(value), f"{lang}: {value.cget('text')!r} is cut"
    date = gui._("Date")
    assert int(tv.column(date, "width")) >= app.table._content_width(date) - 2


def test_a_large_window_keeps_the_full_cards_and_goes_back_to_them(app):
    i18n.install("it")
    _settle(app, LARGE)
    _open_daily(app, _card(samples.FLEET_WEEK))
    _settle(app, LARGE)
    assert not any(card.kpi_compact for card in app._kpi_frame.kpi_cards)
    _settle(app, MINIMUM)
    assert all(card.kpi_compact for card in app._kpi_frame.kpi_cards)
    _settle(app, LARGE)
    assert not any(card.kpi_compact for card in app._kpi_frame.kpi_cards)
    assert len(_whole_rows(app.table.tv)) >= 8


def _axis_labels(chart):
    canvas = chart.canvas
    left = chart._plot[0]
    return [canvas.bbox(item) for item in canvas.find_all()
            if canvas.type(item) == "text" and canvas.bbox(item)[2] <= left]


@pytest.mark.parametrize("lang", list(i18n.LANGUAGES))
def test_the_speed_chart_keeps_its_summary_row_and_clear_axis_labels(app, lang):
    i18n.install(lang)
    chart = _show_speed_day(app, MINIMUM)
    _settle(app, MINIMUM)
    row = chart.summary_lbl
    assert row.cget("text")
    assert row.winfo_ismapped() and row.winfo_height() >= row.winfo_reqheight(), lang
    top = row.winfo_rooty() - chart.winfo_rooty()
    assert top + row.winfo_height() <= chart.winfo_height(), lang
    boxes = sorted(_axis_labels(chart), key=lambda box: box[1])
    for upper, lower in zip(boxes, boxes[1:], strict=False):
        assert upper[3] <= lower[1] + 4, f"{lang}: y-axis labels overlap {upper} {lower}"
