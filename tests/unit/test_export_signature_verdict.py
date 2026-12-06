"""P-1b: Excel and CSV state the window's signature verdict, like the PDF.

* The Integrity row of the workbook's Summary and of the CSV header block is
  one of the four verdict words, never "Signatures verified" when the core
  verdict is not verified; the fixed scope note and the parser's own text
  ("Integrity check (technical)") follow it.
* Everything else in both files is what the export wrote before: the tests
  rebuild that older export by giving it ``summary_rows`` back, and compare
  cell by cell (Excel) and line by line (CSV) once the Integrity rows are set
  aside.
* PDF: the Activity Totals notes stay on the page of their table, and the
  fixed note gets a line of its own on the cover, so mock_g1_card is 6 pages
  again.
"""
import csv
from pathlib import Path

import pytest

import app.export as export
from app.integrity_findings import CATEGORY_LABELS, SCOPE_NOTE
from core.utils.report_format import VERDICT_VERIFIED, integrity_verdict, summary_rows

MOCK_DIR = Path(__file__).resolve().parents[2] / "tests" / "mock_data"
MOCKS = ("mock_g1_card.ddd", "mock_g2_card.ddd", "mock_g22_card.ddd",
         "mock_g1_vu.ddd", "mock_g2_vu.ddd", "mock_g22_vu.ddd")
#: The rows P-1b writes; "Integrity" was the one row before it.
NEW_ROWS = ("Integrity", "Note", "Integrity check (technical)")
WORDS = set(CATEGORY_LABELS.values())

_parsed: dict[str, dict] = {}


def parsed(name):
    path = MOCK_DIR / name
    if not path.is_file():
        pytest.skip(f"{name} is not generated")
    if name not in _parsed:
        from app.engine import TachoParser
        _parsed[name] = TachoParser(str(path)).parse()
    return _parsed[name]


def _before(monkeypatch):
    """The export as it was before P-1b: ``summary_rows`` unchanged."""
    monkeypatch.setattr(export, "_verdict_summary_rows", summary_rows)


# ── CSV ───────────────────────────────────────────────────────────────────

def _csv_rows(data, path):
    export.ExportManager.export_to_csv(data, str(path))
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return list(csv.reader(handle, delimiter=";"))


@pytest.mark.parametrize("name", MOCKS)
def test_csv_integrity_is_the_verdict_word(name, tmp_path):
    data = parsed(name)
    rows = _csv_rows(data, tmp_path / "after.csv")
    # The header block's rows, which come before the first section marker (a
    # section table can have a "Note" column of its own).
    header = rows[:next(i for i, row in enumerate(rows)
                        if row and row[0].startswith("=== "))]
    found = {row[0]: row[1:] for row in header if row}
    word = found["Integrity"][0]
    assert word in WORDS
    if integrity_verdict(data) != VERDICT_VERIFIED:
        assert word != "Signatures verified"
    assert found["Note"] == [SCOPE_NOTE]
    assert found["Integrity check (technical)"] == [data["metadata"]["integrity_check"]]


@pytest.mark.parametrize("name", MOCKS)
def test_csv_is_unchanged_outside_the_integrity_rows(name, tmp_path, monkeypatch):
    data = parsed(name)
    after = _csv_rows(data, tmp_path / "after.csv")
    _before(monkeypatch)
    before = _csv_rows(data, tmp_path / "before.csv")
    labels = [row[0] if row else "" for row in after]
    at = labels.index("Integrity")
    assert labels[at:at + 3] == list(NEW_ROWS)          # together, in that order
    assert before[at][0] == "Integrity"
    assert after[:at] == before[:at]
    assert after[at + 3:] == before[at + 1:]


# ── Excel ─────────────────────────────────────────────────────────────────

openpyxl = pytest.importorskip("openpyxl")


def _cell(cell):
    fill = cell.fill.fgColor.rgb if cell.fill and cell.fill.fill_type else None
    link = cell.hyperlink.location or cell.hyperlink.target if cell.hyperlink else None
    return (cell.value, fill, bool(cell.font and cell.font.bold),
            cell.number_format, link)


def _workbook(data, path):
    export.ExportManager.export_to_excel(data, str(path))
    book = openpyxl.load_workbook(path)
    sheets = {}
    for sheet in book.worksheets:
        rows = []
        for row in sheet.iter_rows(min_row=1, max_row=sheet.max_row,
                                   max_col=sheet.max_column):
            rows.append((tuple(_cell(cell) for cell in row),
                         sheet.row_dimensions[row[0].row].height if row else None))
        sheets[sheet.title] = (rows, sorted(str(r) for r in sheet.merged_cells.ranges),
                               {key: dim.width for key, dim in sheet.column_dimensions.items()})
    return book.sheetnames, sheets


def _summary_labels(rows):
    return [cells[0][0] if cells else None for cells, _height in rows]


@pytest.mark.parametrize("name", MOCKS)
def test_excel_integrity_is_the_verdict_word(name, tmp_path):
    data = parsed(name)
    _names, sheets = _workbook(data, tmp_path / "after.xlsx")
    rows = sheets["Summary"][0]
    labels = _summary_labels(rows)
    at = labels.index("Integrity")
    assert labels[at:at + 3] == list(NEW_ROWS)
    word = rows[at][0][1][0]
    assert word in WORDS
    if integrity_verdict(data) != VERDICT_VERIFIED:
        assert word != "Signatures verified"
    assert rows[at + 1][0][1][0] == SCOPE_NOTE
    assert rows[at + 2][0][1][0] == data["metadata"]["integrity_check"]


@pytest.mark.parametrize("name", MOCKS)
def test_excel_is_unchanged_outside_the_integrity_rows(name, tmp_path, monkeypatch):
    data = parsed(name)
    names_after, after = _workbook(data, tmp_path / "after.xlsx")
    _before(monkeypatch)
    names_before, before = _workbook(data, tmp_path / "before.xlsx")
    assert names_after == names_before
    for title in names_after:
        if title == "Summary":
            continue
        assert after[title] == before[title], title           # cell by cell
    rows_after, merged_after, widths_after = after["Summary"]
    rows_before, merged_before, widths_before = before["Summary"]
    at = _summary_labels(rows_after).index("Integrity")
    assert _summary_labels(rows_before)[at] == "Integrity"
    assert rows_after[:at] == rows_before[:at]
    assert rows_after[at + 3:] == rows_before[at + 1:]
    assert widths_after == widths_before
    assert len(merged_after) == len(merged_before)
    # The Integrity row keeps its tint rule: red only for a corrupt file.
    assert rows_after[at][0][1][1] == rows_before[at][0][1][1]


# ── PDF ───────────────────────────────────────────────────────────────────

def _render(tmp_path, data):
    pytest.importorskip("reportlab")
    from tests.unit.test_export_pdf_layout import render
    return render(tmp_path, data)[1]


def _page_of(spy, start):
    pages = [page for page, items in spy.drawn_items.items()
             if any(kind == "paragraph" and text.startswith(start)
                    for kind, text in items)]
    assert len(pages) == 1, (start, pages)
    return pages[0]


def test_the_totals_notes_stay_with_their_table_and_the_pdf_is_five_pages(tmp_path):
    spy = _render(tmp_path, parsed("mock_g1_card.ddd"))
    # Five since the generated driver card no longer carries a calibration
    # record under 050Ch, a control card's EF (F09).
    assert spy.pages == 5
    page = _page_of(spy, "Activity Totals")
    assert _page_of(spy, "Unknown time is not evidence") == page
    assert _page_of(spy, "These totals add up") == page
    items = spy.drawn_items[page]
    heading = items.index(("paragraph", "Activity Totals"))
    note = next(i for i, item in enumerate(items)
                if item[1].startswith("Unknown time is not evidence"))
    assert ("table", "") in items[heading:note]              # the totals table
    assert items[note + 1][1].startswith("These totals add up")


@pytest.mark.parametrize("name", MOCKS)
def test_the_note_has_a_cover_line_of_its_own(name, tmp_path):
    spy = _render(tmp_path, parsed(name))
    # The cover's File State table: the one with both the verdict and the note
    # (a record card in the appendix can have a "Note" field of its own).
    # (Each setStyle call of the table is recorded: the grid, then the span.)
    note_rows = [(rows, commands) for rows, commands in spy.commands
                 if any(row and row[0] == "Note" for row in rows)
                 and any("Integrity" in row for row in rows)]
    assert note_rows, "the cover's File State table has no Note"
    rows = note_rows[0][0]
    assert all(other == rows for other, _commands in note_rows)    # one table
    commands = [command for _rows, batch in note_rows for command in batch]
    at = next(i for i, row in enumerate(rows) if row[0] == "Note")
    assert rows[at][1] == SCOPE_NOTE and rows[at][2:] == ["", ""]
    assert ("SPAN", (1, at), (3, at)) in commands
    # Right under the line that holds the Integrity verdict.
    assert any(cell == "Integrity" for cell in rows[at - 1])
