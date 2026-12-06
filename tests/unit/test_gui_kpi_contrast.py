"""P-3a: every KPI card of the dashboards reads at WCAG AA (4.5:1).

``test_theme_contrast.py`` measures palette *pairs*; this measures what the
window actually paints. It builds the real daily-activities dashboard and the
detailed-speed chart, reads every label's foreground and the background it is
drawn on from the widgets themselves, and computes the WCAG ratio. A colour
passed to a card later (a new KPI, another palette) is measured the same way,
whatever token it comes from.

Before P-3a the Work, Rest and Available values were drawn in their bar
fills: 2.9:1, 3.2:1 and 1.9:1 on the card. The speed chart's 0 and top axis
labels were drawn in the gridline colour: 1.3:1 on the canvas.
"""
import pytest

pytest.importorskip("tkinter")

import tkinter as tk  # noqa: E402

import app.gui as gui  # noqa: E402
from app.gui import DetailedSpeedChart, TachoExplorer  # noqa: E402
from tests.unit.test_theme_contrast import contrast_ratio  # noqa: E402
from tests.unit.gui_wait import wait_for_daily_summary  # noqa: E402

AA = 4.5

#: Two days with every activity, so each KPI card has a non-zero value.
DAYS = [
    {"date": "01/05/2025", "changes": [
        {"activity": "REST", "time": "00:00", "slot": "First"},
        {"activity": "DRIVE", "time": "06:00", "slot": "First"},
        {"activity": "WORK", "time": "10:00", "slot": "First"},
        {"activity": "AVAILABLE", "time": "11:00", "slot": "First"},
        {"activity": "DRIVE", "time": "11:30", "slot": "First"},
        {"activity": "REST", "time": "15:00", "slot": "First"},
    ]},
    {"date": "02/05/2025", "changes": [
        {"activity": "REST", "time": "00:00", "slot": "First"},
        {"activity": "DRIVE", "time": "07:00", "slot": "First"},
        {"activity": "REST", "time": "11:00", "slot": "First"},
    ]},
]

CARD_DATA = {"metadata": {"is_vu": False, "generation": "G2 (Smart)"},
             "vehicle": {"plate": "AB123CD", "registration_nation": "I"}}


class _Dialogs:
    def __getattr__(self, name):
        return lambda *args, **kwargs: None


@pytest.fixture
def explorer(monkeypatch):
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


def _hex(widget, colour):
    """``#rrggbb`` for any colour Tk accepts (a name, ``#rgb``, …)."""
    red, green, blue = (value // 257 for value in widget.winfo_rgb(colour))
    return f"#{red:02x}{green:02x}{blue:02x}"


def _card_labels(frame):
    """``(text, foreground, background)`` of every label inside a KPI frame."""
    out = []
    stack = list(frame.winfo_children())
    while stack:
        widget = stack.pop()
        stack.extend(widget.winfo_children())
        if isinstance(widget, tk.Label) and widget.cget("text"):
            out.append((widget.cget("text"), _hex(widget, widget.cget("fg")),
                        _hex(widget, widget.cget("bg"))))
    return out


def test_every_daily_kpi_card_reads_at_aa(explorer):
    explorer._show_daily_summary(DAYS, CARD_DATA)
    wait_for_daily_summary(explorer)
    explorer.update_idletasks()
    labels = _card_labels(explorer._kpi_frame)
    # Captions and values of at least Drive, Work, Rest, Available, Days.
    assert len(labels) >= 10, labels
    failing = [(text, fg, bg, round(contrast_ratio(fg, bg), 2))
               for text, fg, bg in labels if contrast_ratio(fg, bg) < AA]
    assert not failing, failing


def test_the_activity_values_use_the_text_tokens_not_the_fills(explorer):
    """The three values that failed before, by caption, with their colour."""
    import app.theme as theme
    from app.i18n import _
    explorer._show_daily_summary(DAYS, CARD_DATA)
    wait_for_daily_summary(explorer)
    explorer.update_idletasks()
    by_caption = {}
    for card in explorer._kpi_frame.winfo_children():
        labels = [w for w in card.winfo_children() if isinstance(w, tk.Label)]
        if len(labels) >= 2:
            by_caption[labels[0].cget("text")] = _hex(card, labels[1].cget("fg"))
    assert by_caption[_("Work")] == theme.ACTIVITY_WORK_TEXT
    assert by_caption[_("Rest")] == theme.ACTIVITY_REST_TEXT
    assert by_caption[_("Available")] == theme.ACTIVITY_AVAILABLE_TEXT


def test_every_speed_chart_axis_label_reads_at_aa():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available")
    try:
        root.geometry("1100x760")
        chart = DetailedSpeedChart(root)
        chart.pack(fill="both", expand=True)
        root.update()
        samples = [(second, 40 + (second // 60) % 60) for second in range(6 * 3600, 8 * 3600)]
        chart.show("01/05/2025", samples, speed_limit=90)
        root.update_idletasks()
        chart._draw()
        canvas = chart.canvas
        background = _hex(canvas, canvas.cget("background"))
        texts = [(canvas.itemcget(item, "text"), _hex(canvas, canvas.itemcget(item, "fill")))
                 for item in canvas.find_all() if canvas.type(item) == "text"]
        axis = [(text, fill) for text, fill in texts
                if text.replace(" km/h", "").isdigit()]
        assert {"0", "90 km/h"} <= {text for text, _fill in axis}, axis
        failing = [(text, fill, round(contrast_ratio(fill, background), 2))
                   for text, fill in axis if contrast_ratio(fill, background) < AA]
        assert not failing, failing
    finally:
        root.destroy()
