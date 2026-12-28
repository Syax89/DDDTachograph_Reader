"""Safe exports: formula guard, XML control bytes and atomic writes (audit 2026-12).

Every case here failed before the fix: the period report wrote raw cells to
the XLSX (a live formula, or an openpyxl crash on a control byte), the CSV
guard looked only at the very first character, GPX/KML kept control bytes
that make the XML unreadable, and a failed export truncated or destroyed the
file that was there before.
"""
import csv
import json
import os
import threading
import xml.etree.ElementTree as ET

import pytest

from core.analysis.period_report import build_period_report, write_period_report
from core.utils.safe_output import (
    atomic_target, cell_safe, formula_guard, spreadsheet_text, writes_atomically)

FORMULAS = (
    "=1+1",
    "\t=1+1",
    " =HYPERLINK(\"http://x\",\"y\")",
    "\x0b=1+1",                 # vertical tab: whitespace to Python and to Excel
    "\x01=1+1",                 # control byte a spreadsheet drops
    " =1+1",               # no-break space
    "　@SUM(A1)",           # ideographic space
    "\n-2+3",
)


# ── the helpers ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", FORMULAS)
def test_every_formula_shape_is_guarded(text):
    safe = spreadsheet_text(text)
    assert safe.startswith("'")
    assert not any(ch in safe for ch in "\x00\x01\x08\x0b\x0c\x1f")


@pytest.mark.parametrize("text", ["-42", "  -42", "+1.5", "1 234", "-2e3", "plain", ""])
def test_numbers_and_plain_text_are_left_alone(text):
    assert spreadsheet_text(text) == text


def test_non_text_values_pass_through():
    for value in (None, 42, -7, 1.5):
        assert spreadsheet_text(value) == value
        assert formula_guard(value) == value
        assert cell_safe(value) == value


def test_cell_safe_keeps_tabs_and_line_breaks():
    assert cell_safe("a\tb\nc\rd\x07e") == "a\tb\nc\rde"


# ── atomic writes ─────────────────────────────────────────────────────────

def test_atomic_target_replaces_only_on_success(tmp_path):
    target = tmp_path / "out.json"
    target.write_text("old")
    with atomic_target(target) as temp:
        assert temp != str(target) and temp.endswith(".json")
        with open(temp, "w") as handle:
            handle.write("new")
        assert target.read_text() == "old"
    assert target.read_text() == "new"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.json"]


def test_atomic_target_keeps_the_old_file_on_failure(tmp_path):
    target = tmp_path / "out.json"
    target.write_text("old")
    with pytest.raises(TypeError):
        with atomic_target(target) as temp:
            with open(temp, "w") as handle:
                json.dump({"half": object()}, handle)   # fails half-way
    assert target.read_text() == "old"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.json"]


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_atomic_target_gives_ordinary_permissions(tmp_path):
    new = tmp_path / "new.csv"
    umask = os.umask(0o022)
    try:
        with atomic_target(new) as temp:
            open(temp, "w").close()
    finally:
        os.umask(umask)
    assert new.stat().st_mode & 0o777 == 0o644
    kept = tmp_path / "kept.csv"
    kept.write_text("old")
    kept.chmod(0o640)
    with atomic_target(kept) as temp:
        open(temp, "w").close()
    assert kept.stat().st_mode & 0o777 == 0o640


def test_atomic_target_works_when_chmod_takes_only_a_path(tmp_path, monkeypatch):
    """Windows (issue #146): os.chmod() accepts only a path there, whereas
    mkstemp() returns an int descriptor. An export must still succeed, keep
    the permissions of the file it replaces and leave no temporary file."""
    import core.utils.safe_output as safe_output

    real_chmod = os.chmod

    def path_only_chmod(path, mode, *args, **kwargs):
        if isinstance(path, int):
            raise TypeError("chmod: path should be string, bytes or os.PathLike, not int")
        return real_chmod(path, mode, *args, **kwargs)

    target = tmp_path / "out.csv"
    target.write_text("old")
    target.chmod(0o640)
    monkeypatch.setattr(safe_output.os, "chmod", path_only_chmod)
    with atomic_target(target) as temp:
        with open(temp, "w") as handle:
            handle.write("new")
    assert target.read_text() == "new"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.csv"]
    if os.name == "posix":
        assert target.stat().st_mode & 0o777 == 0o640


def test_writes_atomically_passes_a_temporary_path(tmp_path):
    seen = []

    @writes_atomically
    def write(data, path):
        seen.append(path)
        with open(path, "w") as handle:
            handle.write(data)

    target = tmp_path / "r.csv"
    write("x", str(target))
    assert seen[0] != str(target) and target.read_text() == "x"


# ── period report (the HIGH finding) ──────────────────────────────────────

def _rows(surname):
    day = {"date": "30/01/2025", "day_distance_km": 10,
           "changes": [{"time": "00:00", "activity": "REST", "slot": "First"},
                       {"time": "06:00", "activity": "DRIVE", "slot": "First"},
                       {"time": "08:00", "activity": "REST", "slot": "First"}]}
    data = {"metadata": {"is_vu": False},
            "driver": {"card_number": "X1", "surname": surname, "firstname": "J"},
            "activities": [day]}
    return build_period_report([("a.ddd", data)])


@pytest.mark.parametrize("surname", ["=CMD", "\t=CMD", " =HYPERLINK(\"x\")", "\x0b=CMD"])
def test_period_report_xlsx_guards_formulas(tmp_path, surname):
    from openpyxl import load_workbook
    path = tmp_path / "p.xlsx"
    write_period_report(_rows(surname), str(path))
    sheet = load_workbook(path).active
    name = sheet["C2"].value
    assert name.startswith("'"), name
    assert sheet["C2"].data_type != "f"


def test_period_report_xlsx_survives_control_bytes(tmp_path):
    from openpyxl import load_workbook
    path = tmp_path / "p.xlsx"
    write_period_report(_rows("Bad\x07Name"), str(path))
    assert "BadName" in load_workbook(path).active["C2"].value


@pytest.mark.parametrize("surname", ["\t=CMD", " =CMD", "\x01=CMD", " =CMD"])
def test_period_report_csv_guards_formulas_behind_whitespace(tmp_path, surname):
    path = tmp_path / "p.csv"
    write_period_report(_rows(surname), str(path))
    with open(path, encoding="utf-8-sig", newline="") as handle:
        table = list(csv.reader(handle, delimiter=";"))
    assert table[1][2].startswith("'"), table[1][2]


def test_failed_period_report_keeps_the_previous_file(tmp_path, monkeypatch):
    import core.analysis.period_report as pr
    path = tmp_path / "p.csv"
    path.write_text("previous")

    def boom(*_args):
        raise OSError("disk full")
    monkeypatch.setattr(pr, "_write_csv", boom)
    with pytest.raises(OSError):
        write_period_report(_rows("Doe"), str(path))
    assert path.read_text() == "previous"
    assert [p.name for p in tmp_path.iterdir()] == ["p.csv"]


# ── window exports ────────────────────────────────────────────────────────

def _export_data(number):
    # The card number is written alone in its cell (the name is joined).
    return {"metadata": {"filename": "x.ddd", "is_vu": False},
            "driver": {"card_number": number, "surname": "Doe", "firstname": "J"}}


@pytest.mark.parametrize("name", ["\x01=1+1", " =1+1"])
def test_csv_export_guards_formulas_behind_control_bytes(tmp_path, name):
    from app.export import ExportManager
    path = tmp_path / "e.csv"
    ExportManager.export_to_csv(_export_data(name), str(path))
    text = path.read_text(encoding="utf-8-sig")
    assert "\x01" not in text
    assert "'" + name.replace("\x01", "") in text


def test_failed_excel_export_keeps_the_previous_file(tmp_path, monkeypatch):
    import openpyxl.workbook.workbook as wb_module
    from app.export import ExportManager
    path = tmp_path / "e.xlsx"
    path.write_bytes(b"previous")

    def boom(self, filename):
        with open(filename, "wb") as handle:
            handle.write(b"half")
        raise OSError("disk full")
    monkeypatch.setattr(wb_module.Workbook, "save", boom)
    with pytest.raises(OSError):
        ExportManager.export_to_excel(_export_data("Doe"), str(path))
    assert path.read_bytes() == b"previous"
    assert [p.name for p in tmp_path.iterdir()] == ["e.xlsx"]


# ── GPX / KML ─────────────────────────────────────────────────────────────

def test_gpx_and_kml_drop_control_bytes(tmp_path):
    from app.geo_export import export_positions
    result = {"metadata": {"filename": "bad\x07\x1bname.ddd"},
              "places": [{"timestamp": "2025-01-01T08:00:00+00:00",
                          "entry_type_description": "Begin\x0b here",
                          "latitude": 45.1, "longitude": 9.1}]}
    for ext in ("gpx", "kml"):
        path = tmp_path / f"p.{ext}"
        assert export_positions(result, str(path)) == 1
        ET.parse(path)          # raised "not well-formed" before the fix
        assert "badname.ddd" in path.read_text(encoding="utf-8")


# ── the window's load thread ──────────────────────────────────────────────

def test_start_parse_gives_the_window_back_when_the_thread_cannot_start(monkeypatch):
    tk = pytest.importorskip("tkinter")
    from app import gui
    try:
        app = gui.TachoExplorer()
    except tk.TclError:
        pytest.skip("no display available")
    try:
        zones = []
        real_zone = app._week_zone

        def zone():
            zones.append(threading.current_thread())
            return real_zone()
        monkeypatch.setattr(app, "_week_zone", zone)

        def refuse(self):
            raise RuntimeError("can't start new thread")
        monkeypatch.setattr(threading.Thread, "start", refuse)
        with pytest.raises(RuntimeError):
            app._start_parse("/tmp/none.ddd")
        assert app._parsing is False
        assert str(app.btn_open.cget("state")) == tk.NORMAL
        assert zones == [threading.main_thread()]
    finally:
        try:
            for after_id in app.tk.call("after", "info"):
                app.tk.call("after", "cancel", after_id)
        except tk.TclError:
            pass
        app.destroy()


def test_the_worker_uses_the_zone_it_was_given(monkeypatch):
    tk = pytest.importorskip("tkinter")
    from app import gui
    from app import gui_regulation as reg
    try:
        app = gui.TachoExplorer()
    except tk.TclError:
        pytest.skip("no display available")
    try:
        class Parser:
            def __init__(self, _path):
                pass

            def parse(self):
                return {"metadata": {"is_vu": False}, "activities": []}
        monkeypatch.setattr(gui, "TachoParser", Parser)

        def no_zone():
            raise AssertionError("the worker read the zone itself")
        monkeypatch.setattr(app, "_week_zone", no_zone)
        app._parse_worker("/tmp/x.ddd", reg.UTC)
        _path, _data, error = app._parse_queue.get_nowait()
        assert error is None
        assert app._regulation_from_worker[2] is reg.UTC
    finally:
        app.destroy()


# ── review notes (Revisore, v2) ───────────────────────────────────────────

def test_non_characters_and_lone_surrogates_are_dropped():
    assert cell_safe("a￾b￿c\ud800d") == "abcd"


def test_gpx_and_kml_drop_non_characters(tmp_path):
    from app.geo_export import export_positions
    result = {"metadata": {"filename": "x￿.ddd"},
              "places": [{"timestamp": "2025-01-01T08:00:00+00:00",
                          "entry_type_description": "Begin￾",
                          "latitude": 45.1, "longitude": 9.1}]}
    for ext in ("gpx", "kml"):
        path = tmp_path / f"p.{ext}"
        export_positions(result, str(path))
        ET.parse(path)


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="no symbolic links")
def test_a_symbolic_link_is_followed_as_open_would(tmp_path):
    real = tmp_path / "real.csv"
    real.write_text("old")
    link = tmp_path / "link.csv"
    try:
        link.symlink_to(real)
    except OSError:
        pytest.skip("symbolic links not allowed")
    with atomic_target(link) as temp:
        with open(temp, "w") as handle:
            handle.write("new")
    assert link.is_symlink() and real.read_text() == "new"


def test_exports_still_take_filepath_as_a_keyword(tmp_path):
    from app.export import ExportManager
    path = tmp_path / "k.csv"
    ExportManager.export_to_csv(_export_data("X1"), filepath=str(path))
    assert path.is_file()
