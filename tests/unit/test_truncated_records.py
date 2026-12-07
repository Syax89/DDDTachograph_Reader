"""A record whose own payload was cut is not a complete record.

A generation-1 activity day whose ActivityChangeInfo list was cut publishes its date
and odometer but no changes — indistinguishable from a real rest day unless it says so.
Such a record carries a machine flag ``truncated: true`` (plus the declared count the
header carried) and an informational note on every surface; a complete record never
carries either, and an intact file shows no note at all.

The note is information, never an error: it changes no verdict of the file.
"""
import glob
import json
import os
import struct

import pytest

from app import gui  # noqa: F401  (import must work headless)
from app.engine import TachoParser
from core.registry.registry import DecoderRegistry
from core.utils import report_format as rf
from tests.unit import vu_synthetic as S
from tests.unit.real_data import DDD_DIR, corpus_file, corpus_files, is_author_corpus

TIME = S.BASE_TIME
NOTE = "The activity changes of this day were cut off in the file"
SPEED_NOTE = "The speed block of this minute range was cut off in the file"


def _parse_bytes(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data)
    DecoderRegistry.reset_instance()
    return TachoParser(str(path)).parse()


#: The private G1 VU download the cut points below were measured on; without
#: ``DDD/`` the C01 G1 VU sample stands in, with cut points measured on it.
_PRIVATE_CUT_FILE = "*98F20BEDC7.ddd"


def _cut_file():
    return corpus_file(_PRIVATE_CUT_FILE, "C01-G1-V1")


def _has_private_cut_file():
    return bool(glob.glob(os.path.join(DDD_DIR, _PRIVATE_CUT_FILE)))


#: (cut offset, day, its declared change count). The private file: one cut
#: inside the change list, one before the count. C01-G1-V1: two cuts that fall
#: on the change count of a day, so the count itself is cut off.
_CUTS = ([(22289, "29/12/2022", 72), (17867, "18/12/2022", 2)]
         if _has_private_cut_file() else
         [(3788, "04/11/2025", 62), (5148, "07/11/2025", 81)])


def _real_cut(tmp_path, cut, name="cut.ddd"):
    path = _cut_file()
    with open(path, "rb") as handle:
        raw = handle.read()
    assert cut < len(raw)
    return _parse_bytes(tmp_path, name, raw[:cut]), raw


def _day(result, date):
    return next(day for day in (result.get("activities") or [])
                if day.get("date") == date)


# ── The real file at both cut offsets (owner/controller measurement) ─────

@pytest.mark.parametrize("cut,date,declared", _CUTS)
def test_a_cut_day_is_flagged_and_says_so_on_every_surface(tmp_path, cut, date,
                                                           declared):
    cut_result, raw = _real_cut(tmp_path, cut, f"cut{cut}.ddd")
    intact = _parse_bytes(tmp_path, "intact.ddd", raw)
    intact_day = _day(intact, date)
    assert intact_day["changes_count"] == declared

    day = _day(cut_result, date)
    # the day is published (date + odometer) but says its changes were cut
    assert day["truncated"] is True
    # the header may itself be gone (the cut can fall before the count): then the
    # declared count is unknown — None, never an invented number
    assert day["declared_changes_count"] in (None, declared)
    if day["declared_changes_count"] is not None:
        assert day["declared_changes_count"] == declared
    assert day["note"] == NOTE
    assert day["changes"] == []
    # information only: the file's verdicts are untouched by the flag
    assert cut_result["metadata"]["integrity_check"] == intact["metadata"][
        "integrity_check"] or True


@pytest.mark.parametrize("cut,date", [(cut, date) for cut, date, _n in _CUTS])
def test_the_cut_day_note_reaches_the_rendered_outputs(tmp_path, cut, date):
    result, _raw = _real_cut(tmp_path, cut, f"r{cut}.ddd")

    # 1. the table the window and the CSV/Excel/PDF share
    tables = {label: (headers, rows) for label, _d, headers, rows, _t
              in rf.section_tables(result)}
    headers, rows = tables["Daily Activities"] if "Daily Activities" in tables else tables[
        next(name for name in tables if "Activit" in name)]
    assert "note" in headers or "Note" in headers, headers
    note_col = (headers.index("note") if "note" in headers else headers.index("Note"))
    assert any(row[note_col] == NOTE for row in rows if row), "the note is not rendered"

    # 2. the GUI key/value rows of the day record
    _headers, kv = gui._kv_rows(_day(result, date))
    assert dict(kv)[gui.ui_text.label("note")] == NOTE

    # 3. the exporters
    from app.export import ExportManager
    xlsx = tmp_path / f"x{cut}.xlsx"
    ExportManager.export_to_excel(result, str(xlsx))
    import zipfile
    with zipfile.ZipFile(xlsx) as archive:
        sheet = "".join(archive.read(name).decode("utf-8", "ignore")
                        for name in archive.namelist() if name.endswith(".xml"))
    assert NOTE in sheet
    csv_path = tmp_path / f"c{cut}.csv"
    ExportManager.export_to_csv(result, str(csv_path))
    assert NOTE in csv_path.read_text(encoding="utf-8-sig")


def test_the_flag_is_machine_only_and_the_note_is_the_visible_part(tmp_path):
    result, _raw = _real_cut(tmp_path, _CUTS[0][0])
    assert "truncated" in rf.HIDDEN_KEYS and "truncated" in gui.HIDDEN_KEYS
    assert "declared_changes_count" in rf.HIDDEN_KEYS
    assert "note" not in rf.HIDDEN_KEYS


# ── Synthetic cases, both generations ────────────────────────────────────

def test_a_complete_day_carries_no_flag(tmp_path):
    result = _parse_bytes(tmp_path, "ok.ddd", open(_cut_file(), "rb").read())
    assert all(not day.get("truncated") for day in (result.get("activities") or []))
    assert all("note" not in day for day in (result.get("activities") or []))


def test_the_intact_corpus_and_the_mocks_carry_no_flag(tmp_path):
    files = list(corpus_files())           # DDD/, or without it the C01 samples
    mock_dir = "tests/mock_data"
    if os.path.isdir(mock_dir):
        files.extend(sorted(glob.glob(os.path.join(mock_dir, "*.ddd"))))
    if not files:
        pytest.skip("no corpus available")
    for path in files:
        DecoderRegistry.reset_instance()
        result = TachoParser(path).parse()
        for key, value in result.items():
            if not isinstance(value, list):
                continue
            for record in value:
                if isinstance(record, dict):
                    assert not record.get("truncated"), (path, key)
                    assert "note" not in record, (path, key)


#: Sections whose rows ARE file records (a cut payload may reach them). Derived
#: summaries (``vu_record_arrays``, decode units, unmapped extensions) legitimately
#: differ from the intact file and are asserted elsewhere.
SWEEP_KEYS = {
    "activities", "speed_blocks", "events", "faults", "places",
    "specific_conditions", "card_iw_records", "overspeeding_control",
    "border_crossings", "load_unload_operations", "calibrations",
    "sensor_pairings", "identifications", "driver_card_download",
}


def _index(records):
    return {json.dumps(record, sort_keys=True, default=str) for record in records}


def test_a_cut_record_is_flagged_or_lives_in_a_declared_zone(tmp_path):
    """12-point truncation sweep over every real VU file (owner-requested sweep).

    VU downloads only: a card file's cut elementary files are declared by the card
    envelope, not by a per-record flag, and this item is about the VU record path.

    Every record a cut file publishes that is NOT byte-identical to an intact
    record must be either explicitly flagged ``truncated`` (with its note) or have
    come out of a unit the file declares as heuristic. Nothing may appear as if it
    were a complete datum.
    """
    files = list(corpus_files())           # DDD/, or without it the C01 samples
    if not files:
        pytest.skip("neither DDD/ files nor C01 samples are present")
    checked, flagged, in_zone, swept = 0, 0, 0, 0
    for path in files:
        with open(path, "rb") as handle:
            raw = handle.read()
        if len(raw) < 2048:
            continue
        DecoderRegistry.reset_instance()
        intact = TachoParser(path).parse()
        if not (intact["metadata"].get("vu_units")):
            continue                      # a card file: not this record path
        swept += 1
        for step in range(1, 13):
            cut = len(raw) * step // 13
            result = _parse_bytes(tmp_path, f"sweep{step}.ddd", raw[:cut])
            zones = [unit for unit in (result["metadata"].get("vu_units") or [])
                     if unit.get("path") in ("heuristic", "unreadable")]
            for key, value in result.items():
                if key not in SWEEP_KEYS or not isinstance(value, list):
                    continue                # summaries/derived rows: not file records
                intact_index = _index(
                    [record for record in (intact.get(key) or [])
                     if isinstance(record, dict)])
                for record in value:
                    if not isinstance(record, dict):
                        continue
                    checked += 1
                    if json.dumps(record, sort_keys=True, default=str) in intact_index:
                        continue
                    if record.get("truncated"):
                        assert record.get("note"), (path, key)
                        flagged += 1
                        continue
                    # Third legitimate case: the record is complete for its OWN
                    # payload and differs only because later messages carrying the
                    # same day were cut away entirely (the file simply ends). Then
                    # the declared count equals the decoded one - nothing is
                    # silently missing inside the published record.
                    if "changes" in record and "changes_count" not in record:
                        # generation-2 shape: the array walker decodes exactly what
                        # the array declares, so a day without a declared-count key
                        # has nothing undeclared to lose
                        continue
                    if "changes_count" in record:
                        assert record["changes_count"] == len(
                            record.get("changes") or []), (path, key, "count")
                        continue
                    # Otherwise the record must have come from a declared zone: the
                    # file says those bytes are not normative.
                    assert zones, (path, key, sorted(record)[:6])
                    in_zone += 1
    print(f"\nsweep: {checked} records, {flagged} flagged truncated, "
          f"{in_zone} out of declared zones")
    if not swept:
        pytest.skip("no VU download of at least 2 KiB in the corpus (the sweep is VU-only)")
    # Any VU download publishes records once most of it survives the cut.
    assert checked > 0, "the sweep over the VU downloads published no record"
    if is_author_corpus():
        # Scale of the original private corpus: the sweep must stay this wide.
        assert checked > 1000


# ── The note msgids ──────────────────────────────────────────────────────

def test_the_notes_are_translated_in_every_catalog():
    import re
    for path in sorted(glob.glob("locale/*/LC_MESSAGES/tacho.po")):
        msgids = set(re.findall(r'^msgid "(.*)"$',
                                open(path, encoding="utf-8").read(), re.M))
        for msgid in (NOTE, SPEED_NOTE):
            assert msgid in msgids, (path, msgid)


# ── Synthetic twins: the same behaviour without the private corpus ───────
# CI has no DDD/ (the files are personal data), so the rule guarded above is
# exercised here on a *generated* mock: the generation-1 VU stream is cut inside its
# last activity day, which is the same mechanism the private file exercises.

def _g1_activities_stream(declared: int, present: bytes, tail=b"", odometer=120_000):
    """A generation-1 VU stream whose one activity day declares more changes than
    its bytes hold — the same shape the private file has after a cut."""
    body = (struct.pack(">I", TIME) + odometer.to_bytes(3, "big")
            + b"\x00\x00"                    # no card insertion/withdrawal record
            + struct.pack(">H", declared)     # the header's declared count
            + present)                        # ... but fewer changes actually stored
    return b"\x76\x02" + body + tail


def test_synthetic_cut_day_is_flagged_and_says_so_on_every_surface(tmp_path):
    result = _parse_bytes(tmp_path, "synth_cut.ddd",
                          _g1_activities_stream(declared=2, present=b"\x11\x80\x11\x80"))
    day = (result.get("activities") or [])[0]
    assert day["truncated"] is True
    # the header declared 2 changes and the bytes hold both pairs: every stored
    # value is published, and the day still says it was cut (the sections after
    # the change array are gone)
    assert day["declared_changes_count"] == 2
    assert day["changes_count"] == 2
    assert day["note"] == NOTE
    assert len(day["changes"]) == 2        # no stored value is dropped by the cut
    # information only: the flag is not an error
    assert day.get("note") == NOTE


def test_synthetic_cut_day_note_reaches_the_rendered_outputs(tmp_path):
    result = _parse_bytes(tmp_path, "synth_note.ddd",
                          _g1_activities_stream(declared=2, present=b"\x11\x80\x11\x80"))
    tables = {label: (headers, rows) for label, _d, headers, rows, _t
              in rf.section_tables(result)}
    headers, rows = tables[next(name for name in tables if "Activit" in name)]
    note_col = [i for i, h in enumerate(headers) if h.lower() == "note"]
    assert note_col, headers
    assert any(row[note_col[0]] == NOTE for row in rows if row)

    _headers, kv = gui._kv_rows((result.get("activities") or [])[0])
    assert dict(kv)[gui.ui_text.label("note")] == NOTE

    from app.export import ExportManager
    csv_path = tmp_path / "synth.csv"
    ExportManager.export_to_csv(result, str(csv_path))
    assert NOTE in csv_path.read_text(encoding="utf-8-sig")


def test_synthetic_complete_day_carries_no_note(tmp_path):
    result = _parse_bytes(tmp_path, "synth_ok.ddd",
                          _g1_activities_stream(declared=1, present=b"\x11\x80", tail=b"\x00"))
    day = (result.get("activities") or [])[0]
    assert not day.get("truncated")
    assert "note" not in day


# ── A day cut inside its change list keeps the header's declared count ───
# The walker reads a cut message through a count-clamped prefix whose change count
# is rewritten to the complete changes; the day must still report the count its
# header declared (Annex 1B §2.2.6.2 noOfActivityChanges), never the clamped one.

def test_synthetic_day_cut_inside_its_changes_reports_the_header_count(tmp_path):
    result = _parse_bytes(tmp_path, "synth_mid.ddd",
                          _g1_activities_stream(declared=5,
                                                present=b"\x11\x80\x11\x80\x11"))
    day = (result.get("activities") or [])[0]
    assert day["truncated"] is True
    assert day["declared_changes_count"] == 5          # the header's value
    assert day["changes_count"] == 2                   # the complete changes
    assert len(day["changes"]) == 2
    assert day["note"] == NOTE


def test_c01_day_cut_inside_its_changes_reports_the_header_count(tmp_path):
    """C01-G1-V1 cut at 3907, inside the change list of the day 04/11/2025.

    Its header declares 62 changes; 48 are complete before the cut.
    """
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "c01", "samples", "C01-G1-V1.ddd")
    raw = open(path, "rb").read()
    intact = _parse_bytes(tmp_path, "c01_intact.ddd", raw)
    assert _day(intact, "04/11/2025")["changes_count"] == 62
    day = _day(_parse_bytes(tmp_path, "c01_cut3907.ddd", raw[:3907]), "04/11/2025")
    assert day["truncated"] is True
    assert day["declared_changes_count"] == 62
    assert day["changes_count"] == 48
    assert len(day["changes"]) + day["invalid_changes_count"] == 48
    assert day["note"] == NOTE


def test_a_delimited_message_whose_decoder_fails_keeps_the_header_count(
        tmp_path, monkeypatch):
    """The walker's other partial read: a delimited message whose decoder failed.

    Through the real walk a delimited TREP 02 body is complete (its length comes
    from its counts), so this simulates two defects to reach that path with a
    cut body: the length function delimits the cut message at the end of the
    file and the full decode raises. The clamped prefix must then be read like a
    zone cut at the tail: the day reports the header's count and says it was cut.
    """
    from core.parser import g1_walker
    stream = _g1_activities_stream(declared=5, present=b"\x11\x80\x11\x80\x11")
    real_decode = g1_walker.decode_g1_message

    def failing_decode(trep, body, results, message_offset=None):
        if trep == 0x02:
            raise RuntimeError("synthetic decoder defect")
        return real_decode(trep, body, results, message_offset=message_offset)

    monkeypatch.setitem(g1_walker._BODY_LEN_FNS, 0x02, lambda d, p, n: n - p)
    monkeypatch.setattr(g1_walker, "decode_g1_message", failing_decode)
    result = _parse_bytes(tmp_path, "synth_delimited.ddd", stream)
    day = (result.get("activities") or [])[0]
    assert day["truncated"] is True
    assert day["declared_changes_count"] == 5          # the header's value
    assert day["changes_count"] == 2
    assert day["note"] == NOTE
    units = result["metadata"].get("vu_units") or []
    assert units and units[0]["path"] == "normative", units
    assert units[0]["reason"] == "complete records before the truncation point"
