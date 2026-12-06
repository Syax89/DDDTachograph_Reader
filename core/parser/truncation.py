"""Card downloads cut short inside a top-level record (issue #55).

A card download is a sequence of top-level records (tag, type byte, length,
value). When the file ends before the value of a record does, the record's
declared length runs past the end of the file. The structural walk used to
reject such a record and resynchronise byte by byte, so every record in it was
lost, the bytes read as accounted for and nothing said the file was cut.

This module decides what can still be read from such a record:

* a cyclic activity EF (Driver_Activity_Data): the day records whose bytes are
  all present (:func:`core.decoders.common.parse_cut_cyclic_buffer_activities`);
* an EF made of fixed-size records: the records before the cut, i.e. the value
  trimmed to the EF's header plus a whole number of records
  (:func:`complete_records`);
* anything else (a single-record EF, a certificate, a signature): nothing, as
  a record cut in two is not a record.

The layouts are those the field decoders already use; the header and record
size that apply are the ones the record's *declared* length is made of, so the
decoder reads the trimmed value the way it reads a complete one.
"""

from __future__ import annotations

from typing import Dict, Optional, Sequence, Tuple

#: Cyclic activity EFs, decoded by their own walk.
CYCLIC_ACTIVITY_TAGS = frozenset({0x0504})

_G1 = 0x00
_G2 = 0x02

#: ``tag -> {data type byte -> ((header bytes, record size), ...)}``, most
#: likely layout first. Card EFs made of fixed-size records only.
RECORD_LAYOUTS: Dict[int, Dict[int, Sequence[Tuple[int, int]]]] = {
    # CardEventData / CardFaultData: records of 24 bytes, no header.
    0x0502: {_G1: ((0, 24),), _G2: ((0, 24),)},
    0x0503: {_G1: ((0, 24),), _G2: ((0, 24),)},
    # CardVehiclesUsed: newest-record pointer (2) + CardVehicleRecord.
    0x0505: {_G1: ((2, 31), (2, 48), (2, 35)), _G2: ((2, 48), (2, 31), (2, 35))},
    # CardPlaceDailyWorkPeriod: pointer (1 in G1, 2 from G2) + PlaceRecord.
    0x0506: {_G1: ((1, 10),), _G2: ((2, 21), (2, 22), (1, 10))},
    # SpecificConditions: records of 5 bytes, a 2-byte pointer from G2.
    0x0522: {_G1: ((0, 5), (2, 5)), _G2: ((2, 5), (0, 5))},
    # VehicleUnits_Used and GNSS_Places (G2): pointer (2) + records.
    0x0523: {_G2: ((2, 10),)},
    0x0524: {_G2: ((2, 18), (2, 19))},
    # Version 2 EFs: pointer (2) + records.
    0x0526: {_G2: ((2, 5),)},
    0x0527: {_G2: ((2, 5),)},
    0x0528: {_G2: ((2, 17),)},
    0x0529: {_G2: ((2, 20),)},
    0x0530: {_G2: ((2, 5),)},
}


def layout_of(tag: int, dtype: Optional[int], declared_length: int) -> Optional[Tuple[int, int]]:
    """``(header, record size)`` the declared length is made of, or ``None``."""
    layouts = RECORD_LAYOUTS.get(tag, {}).get(dtype if dtype is not None else _G2, ())
    for header, size in layouts:
        body = declared_length - header
        if body >= size and body % size == 0:
            return header, size
    return None


def complete_records(tag: int, dtype: Optional[int], present: bytes,
                     declared_length: int) -> Optional[bytes]:
    """The present value trimmed to its complete records, or ``None``.

    ``None`` when the EF is not made of fixed-size records, when its declared
    length matches none of its layouts, or when not one record is complete.
    """
    layout = layout_of(tag, dtype, declared_length)
    if layout is None:
        return None
    header, size = layout
    count = (len(present) - header) // size if len(present) >= header else 0
    if count <= 0:
        return None
    return bytes(present[:header + count * size])
