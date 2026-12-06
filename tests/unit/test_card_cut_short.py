"""Card downloads cut short inside a top-level record (issue #55).

A card download whose last record runs past the end of the file used to lose
every record of it, say nothing about the cut and report 100% byte coverage.
Now the file is flagged partial (``is_partial`` with a ``partial_reason``
naming the record's tag and offset), the complete records before the cut are
decoded, the byte coverage is measured against the declared extent, and the
integrity text names the cut after the verdict.

Synthetic data only: the generated mocks (``tests/mock_data``) and records
built here, with made-up values.
"""
import os
import struct

import pytest

from app.engine import TachoParser
from core.decoders.common import (parse_cut_cyclic_buffer_activities,
                                  parse_cyclic_buffer_activities)
from core.parser.truncation import complete_records, layout_of
from core.registry.registry import DecoderRegistry
from core.utils.report_format import (VERDICT_UNVERIFIED, VERDICT_VERIFIED,
                                      _parse_state_rows, integrity_verdict)
from tests.unit.card_crypto import (g1_cert_records, g1_core_payloads, g1_identity,
                                    g2_cert_records, g2_core_payloads, parse_bytes,
                                    signed_pairs, stap, trust_store,
                                    trusted_root_and_msca)

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MOCK_DIR = os.path.join(ROOT, "tests", "mock_data")
MOCKS = ("mock_g1_card.ddd", "mock_g2_card.ddd", "mock_g22_card.ddd")


def _mock(name):
    path = os.path.join(MOCK_DIR, name)
    if not os.path.exists(path):
        pytest.skip("synthetic mocks not generated")
    with open(path, "rb") as handle:
        return handle.read()


def _parse(tmp_path, data, name="cut.ddd"):
    path = tmp_path / name
    path.write_bytes(data)
    DecoderRegistry.reset_instance()
    return TachoParser(str(path)).parse()


def _top_level(raw):
    """``(offset, tag, length)`` of every top-level STAP record."""
    out, pos = [], 0
    while pos + 5 <= len(raw):
        tag, _dtype, length = struct.unpack(">HBH", raw[pos:pos + 5])
        out.append((pos, tag, length))
        pos += 5 + length
    assert pos == len(raw)
    return out


# ── the reproduction of the issue ─────────────────────────────────────────────

@pytest.mark.parametrize("name, cut, offset", [
    ("mock_g1_card.ddd", 1290, 0x108),
    ("mock_g2_card.ddd", 1245, 0xDB),
    ("mock_g22_card.ddd", 1245, 0xDB),
])
def test_a_card_cut_inside_its_activity_record_says_so(tmp_path, name, cut, offset):
    result = _parse(tmp_path, _mock(name)[:cut])
    meta = result["metadata"]

    assert result["is_partial"] is True
    assert "0x0504" in result["partial_reason"]
    assert f"0x{offset:08X}" in result["partial_reason"]
    record = meta["truncated_record"]
    assert (record["tag"], record["offset"]) == ("0x0504", f"0x{offset:08X}")
    assert record["declared_length"] == 2048
    assert record["present_length"] == cut - offset - 5
    # the day record lies before the cut, so it is still decoded
    assert record["records_decoded"] is True
    assert len(result["activities"]) == 1
    # coverage is not presented as complete
    coverage = result["coverage"]
    assert coverage["truncated"] is True
    assert coverage["byte_accounted_pct"] < 100
    assert coverage["declared_bytes_at_least"] == offset + 5 + 2048
    # the integrity text keeps its verdict first and names the cut
    integrity = meta["integrity_check"]
    assert integrity.startswith("Incomplete Certificates; ")
    assert "cut short in record 0x0504" in integrity
    assert integrity_verdict(result) != VERDICT_VERIFIED
    codes = [f["code"] for f in result["integrity_findings"]]
    assert "CARD_DOWNLOAD_TRUNCATED" in codes


def test_the_records_of_a_cut_file_match_the_intact_file_up_to_the_cut(tmp_path):
    raw = _mock("mock_g1_card.ddd")
    whole = _parse(tmp_path, raw, "whole.ddd")
    cut = _parse(tmp_path, raw[:1290])
    assert cut["activities"] == whole["activities"]
    assert cut["driver"] == whole["driver"]


@pytest.mark.parametrize("name", MOCKS)
def test_a_cut_inside_any_top_level_record_is_reported(tmp_path, name):
    raw = _mock(name)
    checked = 0
    for offset, tag, length in _top_level(raw):
        for cut in sorted({offset + 3, offset + 4, offset + 5,
                           offset + 5 + length // 2, offset + 5 + length - 1}):
            result = _parse(tmp_path, raw[:cut])
            record = result["metadata"].get("truncated_record")
            where = f"{name} record 0x{tag:04X} at {offset}, cut at {cut}"
            assert result.get("is_partial") is True, where
            assert record and record["tag"] == f"0x{tag:04X}", where
            assert record["offset"] == f"0x{offset:08X}", where
            assert record["header_complete"] is (cut >= offset + 5), where
            assert result["coverage"]["byte_accounted_pct"] < 100, where
            assert "cut short" in result["metadata"]["integrity_check"], where
            assert integrity_verdict(result) != VERDICT_VERIFIED, where
            checked += 1
    assert checked > 50


@pytest.mark.parametrize("name", MOCKS)
def test_an_intact_card_is_not_flagged(tmp_path, name):
    result = _parse(tmp_path, _mock(name))
    assert result.get("is_partial") is None
    assert "truncated_record" not in result["metadata"]
    assert result["coverage"]["byte_accounted_pct"] == 100.0
    assert "truncated" not in result["coverage"]
    assert "cut short" not in result["metadata"]["integrity_check"]


def test_a_cut_after_unrecognised_bytes_is_not_claimed(tmp_path):
    """Only a header where the previous record ended can say the file was cut."""
    raw = _mock("mock_g1_card.ddd")
    blocks = _top_level(raw)
    end_of_first = blocks[1][0]
    # a stray byte, then what looks like the header of a long activity record
    data = raw[:end_of_first] + b"\x7a" + struct.pack(">HBH", 0x0504, 0, 2048) + bytes(10)
    result = _parse(tmp_path, data)
    assert result.get("is_partial") is None
    assert "truncated_record" not in result["metadata"]


@pytest.mark.parametrize("tail", [
    b"\x05",                                    # one byte
    b"\x05\x04",                                # a tag, nothing more
    b"\x7f\x21\x0a\x11\x11\x11\x11\x11",          # a type byte no card record has
])
def test_stray_bytes_after_the_last_record_are_no_cut(tmp_path, tail):
    result = _parse(tmp_path, _mock("mock_g1_card.ddd") + tail)
    assert result.get("is_partial") is None
    assert result["coverage"]["unknown_bytes"] == len(tail)


def test_records_after_a_cut_never_come_from_the_resynchronised_bytes(tmp_path):
    result = _parse(tmp_path, _mock("mock_g1_card.ddd")[:1290])
    names = set(result["raw_tags"])
    assert "Unparsed Data" not in names
    assert not any(key.startswith(("0400_", "B980_", "03FC_")) for key in names)
    assert result["coverage"]["unknown_bytes"] == 0


# ── records of fixed size: the complete ones before the cut ──────────────────

def test_a_cut_vehicles_used_record_keeps_its_complete_vehicles(tmp_path):
    raw = _mock("mock_g1_card.ddd")
    offset = next(o for o, tag, _ in _top_level(raw) if tag == 0x0505)
    # pointer (2) + two complete 31-byte vehicle records + half of the third
    result = _parse(tmp_path, raw[:offset + 5 + 2 + 2 * 31 + 15])
    assert len(result["vehicle_sessions"]) == 2
    assert result["metadata"]["truncated_record"]["records_decoded"] is True


def test_a_cut_single_record_ef_is_not_decoded(tmp_path):
    raw = _mock("mock_g1_card.ddd")
    offset = next(o for o, tag, _ in _top_level(raw) if tag == 0x0520)
    result = _parse(tmp_path, raw[:offset + 5 + 100])
    record = result["metadata"]["truncated_record"]
    assert record["tag"] == "0x0520" and record["records_decoded"] is False
    assert (result.get("driver") or {}).get("surname") in (None, "", "N/A")


def test_complete_records_follows_the_declared_layout():
    present = bytes(range(2 + 31 * 2 + 10))
    assert layout_of(0x0505, 0x00, 2 + 31 * 3) == (2, 31)
    assert complete_records(0x0505, 0x00, present, 2 + 31 * 3) == present[:2 + 62]
    # G1 places: a 1-byte pointer and 10-byte records
    assert layout_of(0x0506, 0x00, 1 + 10 * 6) == (1, 10)
    assert complete_records(0x0506, 0x00, bytes(25), 61) == bytes(21)
    # nothing complete, or a length that is no layout of the EF: nothing
    assert complete_records(0x0505, 0x00, bytes(20), 2 + 31 * 3) is None
    assert complete_records(0x0502, 0x00, bytes(30), 25) is None
    # a single-record EF has no layout
    assert complete_records(0x0520, 0x00, bytes(100), 143) is None


# ── the cyclic activity record ────────────────────────────────────────────────

def _day(prev_len, day_ts, distance, changes):
    body = b"".join(struct.pack(">H", v) for v in changes)
    return (struct.pack(">HHI", prev_len, 12 + len(body), day_ts)
            + struct.pack(">HH", 1, distance) + body)


def _activity_buffer():
    older = _day(0, 1_600_000_000, 120, [0x0000, (3 << 11) | 480])
    newer = _day(len(older), 1_600_086_400, 205, [0x0000, (3 << 11) | 540])
    return b"\x00\x00" + struct.pack(">H", len(older)) + older + newer, len(older)


def test_the_cut_cyclic_walk_matches_the_full_walk_when_nothing_is_missing():
    buffer, _ = _activity_buffer()
    full, cut = {"activities": []}, {"activities": []}
    parse_cyclic_buffer_activities(buffer, full)
    parse_cut_cyclic_buffer_activities(buffer, len(buffer), cut)
    assert full == cut and len(full["activities"]) == 2


def test_a_day_cut_in_its_body_is_skipped_and_the_older_day_kept():
    buffer, older_len = _activity_buffer()
    results = {"activities": []}
    # the newer day's header is present, two bytes of its changes are not
    parse_cut_cyclic_buffer_activities(buffer[:-2], len(buffer), results)
    assert [d["date"] for d in results["activities"]] == ["13/09/2020"]


def test_a_day_cut_in_its_header_stops_the_walk():
    buffer, older_len = _activity_buffer()
    results = {"activities": []}
    # only 3 bytes of the newer day's header: its link to the older day is lost
    parse_cut_cyclic_buffer_activities(buffer[:4 + older_len + 3], len(buffer), results)
    assert results["activities"] == []


# ── a signed card cut short never reads as verified ──────────────────────────

@pytest.fixture(scope="module")
def g1_ids():
    return g1_identity()


def _signed_g1(g1_ids, payloads):
    return (g1_cert_records(g1_ids["card_cert"], g1_ids["msca_cert"])
            + signed_pairs(payloads, g1_ids["card_key"], 1))


def _parse_signed(g1_ids, data):
    with trust_store(g1_erca_key=g1_ids["erca_key"]) as certs_dir:
        return parse_bytes(data, certs_dir)[1]


def test_the_signed_card_is_verified_before_the_cut(g1_ids):
    result = _parse_signed(g1_ids, _signed_g1(g1_ids, g1_core_payloads()))
    assert result["metadata"]["integrity_check"] == "Verified"


@pytest.mark.parametrize("what, tail, keep", [
    # an unsigned-by-norm record (Card_Download), cut in its value
    ("unsigned record", stap(0x050E, 0x00, bytes(4)), 7),
    # a signed EF pair whose signature is cut
    ("signature", stap(0x0522, 0x00, bytes(10)) + stap(0x0522, 0x01, bytes(128)), 15 + 60),
    # a signed EF of fixed-size records cut after one complete record
    ("data", stap(0x0522, 0x00, struct.pack(">IB", 1_700_000_000, 1) * 2)
     + stap(0x0522, 0x01, bytes(128)), 5 + 7),
])
def test_a_signed_card_cut_short_is_never_verified(g1_ids, what, tail, keep):
    payloads = dict(g1_core_payloads())
    payloads.pop(0x0522)
    data = _signed_g1(g1_ids, payloads) + tail[:keep]
    result = _parse_signed(g1_ids, data)
    integrity = result["metadata"]["integrity_check"]
    assert result["is_partial"] is True, what
    assert "cut short" in integrity, what
    assert not integrity.startswith("Verified"), (what, integrity)
    assert integrity_verdict(result) != VERDICT_VERIFIED, (what, integrity)
    efv = result["ef_signature_verification"]
    assert efv.get("unsigned_bytes") or efv.get("unsigned_records") or efv.get("missing_core_efs"), what


# ── a cut copy of a signed EF: its records are unsigned data ─────────────────
#
# A card whose EFs all verify gets, at its end, a second record of an EF it
# already holds signed (same tag and type byte), cut short, whose complete
# records carry made-up values. Those records are decoded (they lie before the
# cut) but nothing signs them: the signed copy signs itself, and the cut
# record's own signature would follow it. They must count as unsigned data, so
# the card reads "Unverified (Unsigned Data: …)", never verified or partial.

_TS = 1_700_000_000


def _fake_activity(distance=777):
    """Driver_Activity_Data: pointers + one day of `distance` km, more slots declared."""
    changes = struct.pack(">HH", 0x0000, (3 << 11) | 480)
    day = struct.pack(">HHI", 0, 12 + len(changes), _TS) + struct.pack(">HH", 1, distance) + changes
    present = struct.pack(">HH", 0, 0) + day
    return present, len(present) + 200


def _fake_vehicles(size):
    """Vehicles_Used: pointer + one vehicle 'FAKE999', three records declared."""
    record = ((1000).to_bytes(3, "big") + (1777).to_bytes(3, "big")
              + struct.pack(">II", _TS, _TS + 3600) + bytes([0x1A]) + b"\x01"
              + b"FAKE999".ljust(13, b" ") + struct.pack(">H", 1))
    record = record.ljust(size, b"Z")
    present = struct.pack(">H", 0) + record + bytes(5)
    return present, 2 + 3 * size


def _fake_vehicle_units():
    """VehicleUnits_Used: pointer + one unit with software 'FAKE', five declared."""
    present = struct.pack(">H", 0) + struct.pack(">IBB", _TS, 0xA1, 0) + b"FAKE" + bytes(3)
    return present, 2 + 5 * 10


def _cut_record(tag, dtype, present, declared):
    return struct.pack(">HBH", tag, dtype, declared) + present


@pytest.fixture(scope="module")
def g2_ids():
    return trusted_root_and_msca()


def _signed(generation, g1_ids, g2_ids):
    if generation == 1:
        data = (g1_cert_records(g1_ids["card_cert"], g1_ids["msca_cert"])
                + signed_pairs(g1_core_payloads(), g1_ids["card_key"], 1))
        return data, 0x00, lambda d: _parse_signed(g1_ids, d)
    return _signed_with(g1_ids, g2_ids, {})


@pytest.mark.parametrize("generation", [1, 2])
def test_the_signed_cards_verify_before_anything_is_added(generation, g1_ids, g2_ids):
    data, _dtype, parse = _signed(generation, g1_ids, g2_ids)
    assert parse(data)["metadata"]["integrity_check"] == "Verified"


@pytest.mark.parametrize("generation, tag", [
    (1, 0x0504), (1, 0x0505), (1, 0x0523),
    (2, 0x0504), (2, 0x0505), (2, 0x0523),
])
def test_a_cut_copy_of_a_signed_ef_is_unsigned_data(generation, tag, g1_ids, g2_ids):
    data, dtype, parse = _signed(generation, g1_ids, g2_ids)
    if tag == 0x0504:
        present, declared = _fake_activity()
    elif tag == 0x0505:
        present, declared = _fake_vehicles(31 if generation == 1 else 48)
    else:
        present, declared = _fake_vehicle_units()
    result = parse(data + _cut_record(tag, dtype, present, declared))
    meta = result["metadata"]
    integrity = meta["integrity_check"]
    efv = result["ef_signature_verification"]
    where = (generation, hex(tag), integrity)

    assert meta["truncated_record"]["tag"] == f"0x{tag:04X}", where
    assert integrity_verdict(result) != VERDICT_VERIFIED, where
    # the signed copy itself still verifies: the problem is the extra record
    # (a generation-1 card holds no VehicleUnits_Used)
    signed = {(e["tag"], e["gen"]): e["status"] for e in efv["ef_results"]}
    if (generation, tag) != (1, 0x0523):
        assert signed[(f"0x{tag:04X}", f"G{generation}")] == "verified", where
    if meta["truncated_record"]["records_decoded"]:
        assert integrity_verdict(result) == VERDICT_UNVERIFIED, where
        assert integrity.startswith(f"Unverified (Unsigned Data: 0x{tag:04X})"), where
        cut = [r for r in efv["unsigned_records"] if r.get("truncated")]
        assert [r["tag"] for r in cut] == [f"0x{tag:04X}"], where
    else:
        # nothing decoded (a generation-2 EF under the generation-1 type
        # byte): no record of it is shown, its bytes are unsigned bytes and
        # the card reads partial, as with any bytes outside the signed EFs
        assert (generation, tag) == (1, 0x0523), where
        assert not result.get("vehicle_units"), where
        assert efv["unsigned_bytes"] > 0, where
        assert integrity.startswith("Partial ("), where


def test_the_made_up_values_are_shown_only_as_unsigned_data(g1_ids, g2_ids):
    data, dtype, parse = _signed(1, g1_ids, g2_ids)
    present, declared = _fake_activity(777)
    result = parse(data + _cut_record(0x0504, dtype, present, declared))
    assert 777 in [day.get("day_distance_km") for day in result["activities"]]
    assert integrity_verdict(result) == VERDICT_UNVERIFIED
    assert "Unsigned Data: 0x0504" in result["metadata"]["integrity_check"]


# ── what the reports say ─────────────────────────────────────────────────────

def test_the_summary_rows_and_findings_name_the_cut(tmp_path):
    from app.integrity_findings import KIND_INCOMPLETE, integrity_findings
    result = _parse(tmp_path, _mock("mock_g2_card.ddd")[:1245])
    rows = dict(_parse_state_rows(result["metadata"]))
    assert "0x0504" in rows["Download cut short"]
    kinds, warnings, _notices = integrity_findings(result)
    assert KIND_INCOMPLETE in kinds
    assert any("cut short inside record 0x0504" in w for w in warnings)


def test_the_file_structure_shows_the_complete_records_of_the_cut_record(tmp_path):
    from core.structure import build_layout
    data = _mock("mock_g1_card.ddd")[:1290]
    result = _parse(tmp_path, data)
    units = [u for top in build_layout(data, result) for u in top.walk()]
    cut = [u for u in units if u.tag == "EF 0x0504"]
    assert len(cut) == 1 and cut[0].end == len(data)
    assert len(cut[0].content()["activities"]) == 1


def test_a_cut_record_that_only_adds_fields_to_a_signed_record_is_unsigned(g1_ids, g2_ids):
    """A decoder may merge into a record already shown: Places adds the GNSS
    fields of a later copy to the record with the same time and type, without
    adding a record. That counts as decoded too, so the card is unverified."""
    place = struct.pack(">IBBB", _TS, 0, 0x1A, 0) + (1000).to_bytes(3, "big")
    # the signed EF: pointer (1) + the 10-byte PlaceRecord, no position
    data, dtype, parse = _signed_with(g1_ids, g2_ids, {0x0506: b"\x00" + place})
    whole = parse(data)
    assert whole["metadata"]["integrity_check"] == "Verified"
    assert len(whole["places"]) == 1 and "latitude" not in whole["places"][0]
    gnss = struct.pack(">IB", _TS, 1) + (45041).to_bytes(3, "big", signed=True) \
        + (9125).to_bytes(3, "big", signed=True)
    # the cut copy: pointer (2) + the same place with a position; three declared
    present = struct.pack(">H", 0) + place + gnss + bytes(4)
    result = parse(data + _cut_record(0x0506, dtype, present, 2 + 3 * 21))
    assert len(result["places"]) == 1 and "latitude" in result["places"][0]
    assert result["metadata"]["truncated_record"]["records_decoded"] is True
    assert integrity_verdict(result) == VERDICT_UNVERIFIED
    assert "Unsigned Data: 0x0506" in result["metadata"]["integrity_check"]


def _signed_with(g1_ids, g2_ids, payloads):
    erca_cert, identity = g2_ids
    data = (g2_cert_records(identity["card_cert"], identity["msca_cert"])
            + signed_pairs({**g2_core_payloads(), **payloads}, identity["card_key"], 2))

    def parse(d):
        with trust_store(g2_erca_cert=erca_cert) as certs_dir:
            return parse_bytes(d, certs_dir)[1]
    return data, 0x02, parse
