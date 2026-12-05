"""P-4: "Export Complete" says which sections were cut, and by how much.

Excel stops each section at 50 000 rows and the PDF at 1 500. The workbook and
the PDF say so inside, but the dialog only said "saved to": a fleet manager
could take a cut table for the whole record. The exports now return the
sections they cut (``RowLimit``: section, rows written, rows available), and
the dialog names each one with its counts. For PDF, Excel and CSV it also
says that the texts in the file are in English.
"""
import os
import time
from pathlib import Path

import pytest

import app.export as export
from app.export import ExportManager, RowLimit
from app.gui_explorer_export import ENGLISH_EXPORTS, export_done_message

MOCK = Path(__file__).resolve().parents[2] / "tests" / "mock_data" / "mock_g2_card.ddd"


@pytest.fixture(scope="module")
def card_data():
    if not MOCK.is_file():
        pytest.skip("mock_g2_card.ddd is not generated (tests/integration/generate_mock_ddd.py)")
    from app.engine import TachoParser
    return TachoParser(str(MOCK)).parse()


def _longest_section(data, skip=()):
    """(label, row count) of the export section with the most rows."""
    from core.utils.report_format import section_tables
    return max(((label, len(rows)) for label, _d, _h, rows, _t in section_tables(data)
                if label not in skip),
               key=lambda item: item[1])


# ── the dialog text ───────────────────────────────────────────────────────

def test_a_complete_export_says_where_and_that_the_file_is_in_english():
    assert export_done_message("PDF", "/x/report.pdf", []) == (
        "PDF saved to:\n/x/report.pdf\n\nThe texts in the exported file are in English.")


@pytest.mark.parametrize("kind", ["JSON", "GPX", "KML"])
def test_data_exports_carry_no_language_note(kind):
    assert export_done_message(kind, "/x/f", None) == f"{kind} saved to:\n/x/f"
    assert kind not in ENGLISH_EXPORTS


def test_each_cut_section_is_named_with_its_counts():
    text = export_done_message("Excel", "/x/report.xlsx", [
        RowLimit("Daily Activities", 50000, 63412),
        RowLimit("Events", 50000, 50001)])
    assert ("The section “Daily Activities” contains the first 50 000 of "
            "63 412 rows (the program's limit for Excel).") in text
    assert "first 50 000 of 50 001 rows" in text
    assert text.endswith("The texts in the exported file are in English.")


def test_the_message_follows_the_window_language():
    import app.i18n as i18n
    try:
        assert i18n.install("it") == "it"
        text = export_done_message("Excel", "/x/r.xlsx",
                                   [RowLimit("Daily Activities", 50000, 63412)])
        assert ("La sezione «Attività giornaliere» contiene le prime "
                "50 000 righe su 63 412 (limite del programma per Excel).") in text
        assert "I testi del file esportato sono in inglese." in text
    finally:
        i18n.install("en")


# ── what the exports return ───────────────────────────────────────────────

def test_excel_returns_the_sections_it_cut(card_data, monkeypatch, tmp_path):
    pytest.importorskip("openpyxl")
    # Key/value sheets are never cut in Excel: take the longest table.
    label, available = _longest_section(card_data, skip=export._EXCEL_UNCAPPED_LABELS)
    assert available >= 3, "the mock needs a section of at least 3 rows"
    monkeypatch.setattr(export, "_EXCEL_MAX_ROWS", available - 1)
    limits = ExportManager.export_to_excel(card_data, str(tmp_path / "r.xlsx"))
    assert RowLimit(label, available - 1, available) in limits
    assert all(limit.exported < limit.available for limit in limits)


def test_excel_returns_nothing_cut_when_every_section_fits(card_data, tmp_path):
    pytest.importorskip("openpyxl")
    assert ExportManager.export_to_excel(card_data, str(tmp_path / "r.xlsx")) == []


def test_pdf_returns_the_sections_it_cut(card_data, monkeypatch, tmp_path):
    pytest.importorskip("reportlab")
    label, available = _longest_section(card_data)
    monkeypatch.setattr(export, "_PDF_MAX_ROWS", available - 1)
    limits = ExportManager.export_to_pdf(card_data, str(tmp_path / "r.pdf"))
    assert RowLimit(label, available - 1, available) in limits


def test_pdf_cuts_the_same_rows_as_before(card_data, monkeypatch, tmp_path):
    """The cut moved from section_tables(max_rows=…) into the PDF: same bytes."""
    pytest.importorskip("reportlab")
    from reportlab import rl_config
    from core.utils import report_format
    monkeypatch.setattr(rl_config, "invariant", 1)
    label, available = _longest_section(card_data)
    cap = available - 1
    monkeypatch.setattr(export, "_PDF_MAX_ROWS", cap)
    new = tmp_path / "new.pdf"
    ExportManager.export_to_pdf(card_data, str(new))

    # The old path: section_tables cuts, the PDF takes its rows as they come.
    real = report_format.section_tables

    def old_style(data, max_rows=None):
        yield from real(data, max_rows=cap)

    monkeypatch.setattr(export, "section_tables", old_style)
    old = tmp_path / "old.pdf"
    ExportManager.export_to_pdf(card_data, str(old))
    assert new.read_bytes() == old.read_bytes()


def test_csv_has_no_row_limit(card_data, tmp_path):
    assert ExportManager.export_to_csv(card_data, str(tmp_path / "r.csv")) == []


# ── the dialog in the window ──────────────────────────────────────────────

class _Dialogs:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *args, **kwargs: self.calls.append((name, args))


@pytest.fixture
def explorer(monkeypatch, tmp_path):
    pytest.importorskip("tkinter")
    import app.gui as gui
    if not os.environ.get("DISPLAY"):
        pytest.skip("needs a display")
    dialogs = _Dialogs()
    monkeypatch.setattr(gui, "messagebox", dialogs)
    try:
        app = gui.TachoExplorer()
    except gui.tk.TclError:
        pytest.skip("no display available")
    app._test_dialogs = dialogs
    app.current_data = {"metadata": {}}
    app.current_file = str(tmp_path / "card.ddd")
    try:
        yield app
    finally:
        for after_id in app.tk.call("after", "info"):
            app.tk.call("after", "cancel", after_id)
        app.destroy()


def _wait_for(app, predicate, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not predicate():
        app.update()
        time.sleep(0.01)
    assert predicate()


def test_the_complete_dialog_shows_the_counts(explorer, monkeypatch, tmp_path):
    import app.gui as gui
    target = tmp_path / "report.xlsx"
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **_k: str(target))
    explorer._run_export("Excel", ".xlsx", [],
                         lambda _d, _p: [RowLimit("Daily Activities", 50000, 63412)])
    _wait_for(explorer, lambda: explorer._test_dialogs.calls)
    name, (title, message) = explorer._test_dialogs.calls[-1]
    assert (name, title) == ("showinfo", "Export Complete")
    assert message == export_done_message(
        "Excel", str(target), [RowLimit("Daily Activities", 50000, 63412)])


def test_a_json_export_keeps_the_plain_dialog(explorer, monkeypatch, tmp_path):
    import app.gui as gui
    target = tmp_path / "data.json"
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **_k: str(target))
    explorer._export_json()
    _wait_for(explorer, lambda: explorer._test_dialogs.calls)
    name, (title, message) = explorer._test_dialogs.calls[-1]
    assert (name, title) == ("showinfo", "Export Complete")
    assert message == f"JSON saved to:\n{target}"
