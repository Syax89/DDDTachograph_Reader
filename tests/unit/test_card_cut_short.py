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
from core.utils.report_format import (VERDICT_VERIFIED, _parse_state_rows,
                                      integrity_verdict)
from tests.unit.card_crypto import (g1_cert_records, g1_core_payloads, g1_identity,
                                    parse_bytes, signed_pairs, stap, trust_store)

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
