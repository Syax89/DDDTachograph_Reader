"""Monthly period report: overlapping downloads merged, distances, outputs."""
import csv
import os
import subprocess
import sys
from pathlib import Path

import pytest

from core.analysis.period_report import (
    COLUMNS, NOTES, build_period_report, format_table, merge_days, write_period_report)
from core.analysis import working_time
from core.analysis.regulation_561 import analyse_days
from tests.integration import generate_mock_ddd as mock

ROOT = Path(__file__).resolve().parents[2]


def _ch(time, activity):
    return {"time": time, "activity": activity, "slot": "First"}


def _card_day(date, drive_h, km, cut=None):
    day = {"date": date, "day_distance_km": km,
           "changes": [_ch("00:00", "REST"), _ch("06:00", "DRIVE"),
                       _ch(f"{6 + drive_h:02d}:00", "REST")]}
    if cut:
        day["recorded_until"] = cut
    return day


def _card(days, card="X100", surname="DOE", first="JANE"):
    return {"metadata": {"is_vu": False},
            "driver": {"card_number": card, "surname": surname, "firstname": first},
            "activities": days}


def _vu(days, plate="AB123CD"):
    return {"metadata": {"is_vu": True}, "vehicle": {"plate": plate, "vin": "VIN1"},
            "activities": days}


def test_overlapping_card_downloads_count_each_day_once():
    first = _card([_card_day("30/01/2025", 4, 300), _card_day("31/01/2025", 2, 100, cut="08:00")])
    second = _card([_card_day("31/01/2025", 8, 600), _card_day("01/02/2025", 5, 400)])
    rows = build_period_report([("a.ddd", first), ("b.ddd", second)])
    assert [(r["month"], r["days_recorded"], r["drive_min"], r["distance_km"]) for r in rows] == [
        ("2025-01", 2, (4 + 8) * 60, 900),   # 31/01 taken from the complete copy
        ("2025-02", 1, 5 * 60, 400),
    ]
    assert rows[0]["entity_name"] == "DOE JANE"
    assert rows[0]["sources"] == "a.ddd, b.ddd"
    # Art. 7 (4h30 without a break), counted in the month the stretch starts:
    # 30/01 drives 4 h (fine), 31/01 8 h and 01/02 5 h (both over).
    assert rows[0]["infringements_561"] == 1
    assert rows[1]["infringements_561"] == 1


def _counts(rows):
    return [(r["month"], r["days_recorded"], r["infringements_561"], r["indeterminate_561"]) for r in rows]


def _totals(days):
    summary = analyse_days(days)["summary"]
    return summary["infringements"], summary["indeterminate"]


def test_a_week_that_starts_before_the_first_record_is_counted_in_the_first_month():
    # Five 12 h driving days from Wednesday 01/05/2024: the week of 29/04 is over 56 h.
    days = [_card_day(f"{d:02d}/05/2024", 12, 700) for d in range(1, 6)]
    rows = build_period_report([("a.ddd", _card(days))])
    assert [row["month"] for row in rows] == ["2024-05"]
    assert (rows[0]["infringements_561"], rows[0]["indeterminate_561"]) == _totals(days)
    assert any(f["rule"] == "weekly_driving" and f["start"].startswith("2024-04-29")
               for f in analyse_days(days)["findings"])


def test_results_wholly_in_a_month_without_records_get_a_row_of_their_own():
    # Records end in January and resume in March: February has none.
    days = ([_card_day(f"{d:02d}/01/2025", 5, 300) for d in range(20, 25)]
            + [_card_day(f"{d:02d}/03/2025", 5, 300) for d in range(3, 8)])
    rows = build_period_report([("a.ddd", _card(days))])
    february = [r for r in rows if r["month"] == "2025-02"]
    assert [row["month"] for row in rows] == ["2025-01", "2025-02", "2025-03"]
    assert (february[0]["days_recorded"], february[0]["drive_min"], february[0]["distance_km"]) == (0, 0, 0)
    assert (sum(r["infringements_561"] for r in rows), sum(r["indeterminate_561"] for r in rows)) == _totals(days)


def test_out_of_scope_conditions_of_every_download_reach_the_561_counts():
    # 01/02 drives 06:00 → 11:00 without a break; 10:00 → 11:00 was out of scope (OUT).
    conditions = [{"timestamp": "2025-02-01T10:00:00+00:00", "type_code": 1},
                  {"timestamp": "2025-02-01T11:00:00+00:00", "type_code": 2}]
    first = _card([_card_day("31/01/2025", 2, 100)])
    second = {**_card([_card_day("01/02/2025", 5, 400)]), "specific_conditions": conditions}
    rows = build_period_report([("a.ddd", first), ("b.ddd", second)])
    assert [(r["month"], r["infringements_561"]) for r in rows] == [("2025-01", 0), ("2025-02", 0)]
    assert len(merge_days([("a", second), ("b", second)])[("driver", "X100")]["conditions"]) == 2


def test_conditions_keep_the_generation_of_their_download():
    g1 = {**_card([_card_day("31/01/2025", 2, 100)]),
          "metadata": {"is_vu": False, "generation": "G1 (Digital)"},
          "specific_conditions": [{"timestamp": "2025-01-31T10:00:00+00:00", "type_code": 3}]}
    g2 = {**_card([_card_day("01/02/2025", 2, 100)]),
          "metadata": {"is_vu": False, "generation": "G2 (Smart)"},
          "specific_conditions": [{"timestamp": "2025-02-01T10:00:00+00:00", "type_code": 3}]}
    conditions = merge_days([("a", g1), ("b", g2)])[("driver", "X100")]["conditions"]
    assert sorted(c["generation"] for c in conditions.values()) == ["G1 (Digital)", "G2 (Smart)"]
    # The same time and code from both generations are two records, in either order.
    same = {**g2, "specific_conditions": [{"timestamp": "2025-01-31T10:00:00+00:00", "type_code": 3}]}
    for order in ([("a", g1), ("b", same)], [("b", same), ("a", g1)]):
        conditions = merge_days(order)[("driver", "X100")]["conditions"]
        assert sorted(c["generation"] for c in conditions.values()) == ["G1 (Digital)", "G2 (Smart)"]


def test_a_cut_day_loses_to_a_complete_copy_whatever_the_order():
    complete = _card([_card_day("31/01/2025", 8, 600)])
    cut = _card([_card_day("31/01/2025", 2, 100, cut="08:00")])
    for order in ([("a", complete), ("b", cut)], [("b", cut), ("a", complete)]):
        days = merge_days(order)[("driver", "X100")]["days"]
        assert "recorded_until" not in next(iter(days.values()))


def test_vu_distance_is_the_odometer_increase_between_consecutive_days():
    def vu_day(date, odo):
        return {"date": date, "odometer_km": odo,
                "changes": [_ch("00:00", "REST")]}
    rows = build_period_report([("v.ddd", _vu([
        vu_day("01/03/2025", 1000), vu_day("02/03/2025", 1300),
        vu_day("05/03/2025", 2000),          # gap: not attributed to one day
        vu_day("06/03/2025", 2100)]))])
    assert rows[0]["distance_km"] == 300 + 100
    assert rows[0]["infringements_561"] == ""    # no 561 analysis for vehicles


def test_inputs_without_identity_are_left_out():
    assert build_period_report([("x", {"metadata": {}, "activities": []})]) == []
    assert "no driver card" in format_table([])[1]


def test_csv_and_xlsx_outputs(tmp_path):
    rows = build_period_report([("a.ddd", _card([_card_day("30/01/2025", 4, 300)],
                                                 surname="=CMD"))])
    path = tmp_path / "out.csv"
    write_period_report(rows, str(path))
    with open(path, encoding="utf-8-sig", newline="") as handle:
        table = list(csv.reader(handle, delimiter=";"))
    assert table[0][0] == "Type" and table[1][3] == "2025-01"
    assert table[1][2].startswith("'=")       # formula injection guarded
    xlsx = tmp_path / "out.xlsx"
    write_period_report(rows, str(xlsx))
    from openpyxl import load_workbook
    sheet = load_workbook(xlsx).active
    assert sheet["D2"].value == "2025-01" and sheet["G2"].value == 240


def test_cli_period_report_over_a_folder(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    mock.generate_g2_card(str(folder / "card.ddd"))
    mock.generate_g22_vu(str(folder / "vu.ddd"))
    out = tmp_path / "months.csv"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run([sys.executable, "-m", "app.cli", str(folder),
                           "--period-report", str(out), "-q"],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr
    data, notes = _csv_blocks(out)
    kinds = {row[0] for row in data[1:]}
    assert kinds <= {"driver", "vehicle"} and kinds
    assert notes == [list(note) for note in NOTES]


def test_cli_single_file_prints_the_table_not_json(tmp_path):
    source = tmp_path / "card.ddd"
    mock.generate_g2_card(str(source))
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run([sys.executable, "-m", "app.cli", str(source), "--period-report"],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr
    assert "PERIOD REPORT" in proc.stdout
    assert not proc.stdout.lstrip().startswith("{")


# ── the notes: every export says the 561 counts are indicative ───────────────

def _csv_blocks(path):
    """``(data, notes)``: the rows up to the first blank row, and those after it."""
    with open(path, encoding="utf-8-sig", newline="") as handle:
        table = list(csv.reader(handle, delimiter=";"))
    blank = table.index([])
    return table[:blank], table[blank + 1:]


def _report(case):
    if case == "no rows":
        return []
    if case == "vehicle only":                     # no 561 counts: the cells are empty
        return build_period_report([("v.ddd", _vu([
            {"date": "30/01/2025", "odometer_km": 1000,
             "changes": [_ch("00:00", "REST"), _ch("06:00", "DRIVE")]}]))])
    # a driver with an 11 h driving day: the 561 columns hold counts
    return build_period_report([("a.ddd", _card([_card_day("30/01/2025", 11, 300),
                                                 _card_day("31/01/2025", 4, 100)]))])


CASES = ["driver with 561 counts", "vehicle only", "no rows"]


def test_the_cases_are_what_they_say():
    with_counts, vehicle, empty = (_report(case) for case in CASES)
    assert with_counts and all(isinstance(r["infringements_561"], int) for r in with_counts)
    assert sum(r["infringements_561"] + r["indeterminate_561"] for r in with_counts) > 0
    assert vehicle and all(r["infringements_561"] == "" for r in vehicle)
    assert empty == []


@pytest.mark.parametrize("case", CASES)
def test_csv_writes_the_notes_after_the_data(tmp_path, case):
    rows = _report(case)
    path = tmp_path / "out.csv"
    write_period_report(rows, str(path))
    data, notes = _csv_blocks(path)
    # the data block is the one the report wrote before: header, then one row
    # per entity and month, every row as wide as the header
    assert data[0] == [label for _key, label in COLUMNS]
    assert data[1:] == [[str(r[key]) for key, _label in COLUMNS] for r in rows]
    assert notes == [list(note) for note in NOTES]
    assert notes[0][1] == "Indicative only; not a legal determination."
    assert [label for label, _text in notes] == ["561 counts", "2002/15 counts", "Legal notice"]


@pytest.mark.parametrize("case", CASES)
def test_xlsx_keeps_the_table_alone_and_the_notes_on_their_sheet(tmp_path, case):
    from openpyxl import load_workbook
    rows = _report(case)
    path = tmp_path / "out.xlsx"
    write_period_report(rows, str(path))
    book = load_workbook(path)
    assert book.sheetnames == ["Period report", "Notes"]
    sheet = book.active
    assert sheet.title == "Period report"
    table = [[cell for cell in row] for row in sheet.iter_rows(values_only=True)]
    assert list(table[0]) == [label for _key, label in COLUMNS]
    assert [list(row) for row in table[1:]] == [
        [r[key] if r[key] != "" else None for key, _label in COLUMNS] for r in rows]
    headings = {cell.value: cell.comment for cell in sheet[1]}
    for label in ("561 infringements (indicative)", "561 indeterminate"):
        assert "not a legal determination" in headings[label].text
    assert "not an infringement" in headings["Card out, no manual entry (periods, information)"].text
    assert all(comment is None for label, comment in headings.items()
               if not str(label).startswith(("561", "Working time 2002/15")) and "no manual entry" not in str(label))
    notes = [list(row) for row in book["Notes"].iter_rows(values_only=True)]
    assert notes == [list(note) for note in NOTES]


def test_the_terminal_table_ends_with_the_561_note():
    for case in CASES:
        assert format_table(_report(case))[-1] == "561 counts: Indicative only; not a legal determination."


# ── art. 34(3): card out, no manual entry: a column of its own, in no 561 count ──
def _night(date, entered=False):
    """A day that ends with the card taken out; the next one starts with it still out, then inserted."""
    return {"date": date, "day_distance_km": 10, "changes": [
        _ch("00:00", "REST"), _ch("06:00", "DRIVE"), _ch("10:00", "REST"),
        {"time": "12:00", "activity": "REST", "slot": "First", "crew": entered, "card_inserted": False}]}


def _morning(date):
    return {"date": date, "day_distance_km": 10, "changes": [
        {"time": "00:00", "activity": "REST", "slot": "First", "crew": False, "card_inserted": False},
        {"time": "06:00", "activity": "REST", "slot": "First", "crew": False, "card_inserted": True},
        _ch("07:00", "DRIVE"), _ch("11:00", "REST")]}


def test_card_out_periods_have_their_own_column_and_are_in_no_561_count():
    days = [_night("29/01/2025"), _morning("30/01/2025"), _night("31/01/2025"), _morning("01/02/2025")]
    rows = build_period_report([("a.ddd", _card(days))])
    assert "card_gaps_34" in [key for key, _label in COLUMNS]
    assert [(r["month"], r["card_gaps_34"]) for r in rows] == [("2025-01", 2), ("2025-02", 0)]
    report = analyse_days(days)
    assert report["card_gaps"]["count"] == 2
    # the 561 columns hold the analysis's own counts: the card-out periods are not among them
    assert (sum(r["infringements_561"] for r in rows), sum(r["indeterminate_561"] for r in rows)) == _totals(days)
    assert not [f for f in report["findings"] if f.get("article") == "Art. 34(3) Reg. 165/2014"]
    # entered by hand: no period
    entered = build_period_report([("a.ddd", _card([
        _night("29/01/2025", True), {**_morning("30/01/2025"), "changes": [
            {"time": "00:00", "activity": "REST", "slot": "First", "crew": True, "card_inserted": False},
            *_morning("30/01/2025")["changes"][1:]]},
        _night("31/01/2025", True), {**_morning("01/02/2025"), "changes": [
            {"time": "00:00", "activity": "REST", "slot": "First", "crew": True, "card_inserted": False},
            *_morning("01/02/2025")["changes"][1:]]}]))])
    assert [r["card_gaps_34"] for r in entered] == [0, 0]


def test_a_vehicle_has_no_card_out_count():
    rows = _report("vehicle only")
    assert rows and all(r["card_gaps_34"] == "" for r in rows)


def test_the_terminal_table_has_the_column_and_says_what_it_is():
    lines = format_table(_report("driver with 561 counts"))
    assert lines[0].endswith("| 34(3) info")
    assert any(line.startswith("34(3) info: Periods with the card out") for line in lines)


def test_the_working_time_has_columns_of_its_own_and_adds_to_no_561_count():
    days = [_card_day("30/01/2025", 11, 300), _card_day("31/01/2025", 4, 100)]
    rows = build_period_report([("a.ddd", _card(days))])
    report = working_time.analyse_days(days)
    assert report["findings"]                     # 11 h of driving with no break
    assert (sum(r["infringements_2002_15"] for r in rows), sum(r["indeterminate_2002_15"] for r in rows)) == (
        report["summary"]["infringements"], report["summary"]["indeterminate"])
    assert (sum(r["infringements_561"] for r in rows), sum(r["indeterminate_561"] for r in rows)) == _totals(days)
    assert all(r["infringements_2002_15"] == "" for r in _report("vehicle only"))
