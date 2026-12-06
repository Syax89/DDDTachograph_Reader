"""File Structure: a group of records has one shape, whatever its record count.

A day with one activity change used to read down (Field / Value) while a day
with several read across (a table), so the right-hand panel changed form from
one day to the next. Now only the groups that hold one record by structure
(Annex IC Appendix 7 DDP_029..DDP_033 and the single-record parts listed in
``_SINGLE_RECORD_GROUPS``) read down; every other list of records is a table
with the same columns, also with one record. An array of zero records keeps
the sentence that says it is empty.

Synthetic data only: made-up dates, odometers and activities.
"""
import struct

import pytest

from app.engine import TachoParser
from app.gui_explorer_structure import _SINGLE_RECORD_GROUPS, content_rows
from core.structure import build_layout

FIELD_VALUE = ["Field", "Value"]
DAY = 1_700_006_400                       # 15/11/2023 00:00 UTC


def _array(rt, records, size=2):
    size = len(records[0]) if records else size
    return struct.pack(">BHH", rt, size, len(records)) + b"".join(records)


def _change(index):
    """Rest and drive in turn, one hour apart (ActivityChangeInfo)."""
    activity = 0x1800 if index % 2 else 0x0000
    return struct.pack(">H", activity | (index * 60))


def _g2_vu(changes_per_day):
    """Generation-2 Activities transfers, one per day, with these change counts."""
    out = b""
    for day, count in enumerate(changes_per_day):
        out += (b"\x76\x32" + _array(0x06, [struct.pack(">I", DAY + day * 86400)])
                + _array(0x05, [b"\x00\x10\x00"])
                + _array(0x01, [_change(i) for i in range(count)])
                + _array(0x08, [bytes(64)]))
    return out


def _activity_arrays(tmp_path, changes_per_day):
    path = tmp_path / "vu.ddd"
    path.write_bytes(_g2_vu(changes_per_day))
    raw = path.read_bytes()
    units = build_layout(raw, TachoParser(str(path)).parse())
    return [a for section in units for a in section.children
            if a.tag == "RecordArray 0x01"]


def _day(date, changes):
    return {"date": date, "odometer_km": 1000, "changes": [
        {"activity": activity, "time": time, "slot": "First"}
        for activity, time in changes]}


# ── variable groups: the same table with 1 and with 3 records ────────────────

def test_activity_changes_of_a_vehicle_unit_day_are_a_table_with_one_change(tmp_path):
    one, three = _activity_arrays(tmp_path, [1, 3])
    (key_one, records_one), = one.content().items()
    (key_three, records_three), = three.content().items()
    assert key_one == key_three == "VuActivityDailyRecord"
    cols_one, rows_one = content_rows(records_one, key_one)
    cols_three, rows_three = content_rows(records_three, key_three)
    assert (len(rows_one), len(rows_three)) == (1, 3)
    assert list(cols_one) == list(cols_three)
    assert list(cols_one)[:2] != FIELD_VALUE
    assert cols_one.technical == cols_three.technical


def test_a_day_without_activity_changes_says_so(tmp_path):
    empty, one = _activity_arrays(tmp_path, [0, 1])
    assert empty.empty == "array" and empty.content() == {}
    assert one.empty == "" and one.content()


def test_one_card_day_and_three_card_days_have_the_same_columns():
    days = [_day(f"0{d}/05/2025", [("REST", "00:00"), ("DRIVE", "06:00")])
            for d in (1, 2, 3)]
    cols_one, rows_one = content_rows(days[:1], "activities")
    cols_three, rows_three = content_rows(days, "activities")
    assert (len(rows_one), len(rows_three)) == (1, 3)
    assert list(cols_one) == list(cols_three)
    assert rows_one[0] == rows_three[0]


@pytest.mark.parametrize("key, record", [
    ("events", {"description": "Card conflict", "begin": "2025-05-01T06:00:00+00:00",
                "end": "2025-05-01T07:00:00+00:00", "vehicle_plate": "ZZ999ZZ"}),
    ("faults", {"description": "Sensor fault", "begin": "2025-05-01T06:00:00+00:00",
                "end": "2025-05-01T06:10:00+00:00"}),
    ("places", {"timestamp": "2025-05-01T06:00:00+00:00", "entry_type": "Begin",
                "nation": "I", "odometer_km": 1000}),
    ("vehicle_sessions", {"vehicle_plate": "ZZ999ZZ", "start": "2025-05-01T06:00:00+00:00",
                          "odometer_begin": 1000, "odometer_end": 1200}),
    ("card_iw_records", {"holder_surname": "DOE", "insertion_time": "2025-05-01T06:00:00+00:00"}),
    ("control_activities", {"control_type": 1, "timestamp": "2025-05-01T06:00:00+00:00"}),
    ("card_downloads", {"download_time": "2025-05-01T06:00:00+00:00"}),
    ("VuEventRecord", {"event_type": 1, "begin": "2025-05-01T06:00:00+00:00"}),
    ("VuCardIWRecord", {"holder_surname": "DOE", "insertion_time": "2025-05-01T06:00:00+00:00"}),
])
def test_a_variable_group_is_a_table_with_one_record(key, record):
    cols_one, rows_one = content_rows([record], key)
    cols_three, rows_three = content_rows([record] * 3, key)
    assert (len(rows_one), len(rows_three)) == (1, 3)
    assert list(cols_one) == list(cols_three)
    assert list(cols_one)[:2] != FIELD_VALUE


# ── groups that hold one record by structure still read down ─────────────────

@pytest.mark.parametrize("key, record, field", [
    ("OdometerValueMidnight", {"odometer_km": 1000}, "Odometer KM"),
    ("VehicleIdentificationNumber", {"vin": "XXXXXXXXXXXXXXXXX"}, "VIN"),
    ("certificates", {"format": "G1_RSA", "total_size": 194}, "Format"),
])
def test_a_single_record_group_reads_down(key, record, field):
    cols, rows = content_rows([record], key)
    assert list(cols) == FIELD_VALUE
    assert field in [row[0] for row in rows]


def test_the_single_record_arrays_are_record_types_the_dispatcher_knows():
    from core.parser.vu_dispatcher import RECORD_TYPES
    names = {name for name, _confidence in RECORD_TYPES.values()}
    arrays = {key for key in _SINGLE_RECORD_GROUPS if key[0].isupper()}
    assert arrays and arrays <= names
    # the arrays the regulation sends with a varying count are not listed
    assert not arrays & {"VuActivityDailyRecord", "VuCardIWRecord",
                         "VuPlaceDailyWorkPeriodRecord", "VuEventRecord",
                         "VuFaultRecord", "VuCalibrationRecord", "VuCardRecord",
                         "VuCompanyLocksRecord", "VuControlActivityRecord",
                         "VuDetailedSpeedBlock", "VuSensorPairedRecord"}
