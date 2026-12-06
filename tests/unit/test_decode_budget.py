"""Decoded-size budget (S05) and the tag-name file (S05).

A parse stops decoding when the estimated size of what it builds would pass
the budget (core.utils.decode_budget): the file is reported partial and says
why, and the bytes keep their place in the file structure. The budgets are
lowered here so small synthetic files reach them.

Synthetic data only: made-up times and speeds, no card or vehicle identity.
"""
import json
import struct
import threading
from pathlib import Path

import pytest

import app.engine as engine_module
from app.engine import TachoParser
from core.registry.registry import DecoderRegistry
from core.utils import decode_budget
from core.utils.decode_budget import DecodeBudget

T0 = 1_700_000_000          # 14/11/2023


def _parse(tmp_path, data, name="file.ddd"):
    path = tmp_path / name
    path.write_bytes(data)
    DecoderRegistry.reset_instance()
    return TachoParser(str(path)).parse()


def _g2_speed_download(blocks):
    """A generation-2 Detailed Speed section with *blocks* speed blocks."""
    return (b"\x76\x24" + struct.pack(">BHH", 0x12, 64, blocks)
            + b"".join(struct.pack(">I", T0 + 60 * i) + bytes([40] * 60)
                       for i in range(blocks)))


def _g1_speed_download(messages, blocks):
    """Generation-1 Detailed Speed messages, each with *blocks* speed blocks."""
    data = bytearray()
    for day in range(messages):
        data += b"\x76\x04" + struct.pack(">H", blocks)
        data += b"".join(struct.pack(">I", T0 + 86400 * day + 60 * i) + bytes([50] * 60)
                         for i in range(blocks))
        data += bytes(128)                       # signature block
    return bytes(data)


def _stap(tag, dtype, value):
    return struct.pack(">HBH", tag, dtype, len(value)) + value


def _event(when, event_type=0x05):
    # CardEventRecord: type (1), begin (4), end (4), nation (1), plate (14)
    return (bytes([event_type]) + struct.pack(">II", when, when + 600)
            + bytes([0x1A, 0x01]) + b"ZZ999ZZ".ljust(13, b" "))


def _card_with_two_event_files():
    ident = bytes([0x01, 0x00, 0x00]) + bytes(7)
    first = b"".join(_event(T0 + 3600 * i) for i in range(6))
    second = b"".join(_event(T0 + 86400 + 3600 * i) for i in range(6))
    return (_stap(0x0501, 0x00, ident) + _stap(0x0502, 0x00, first)
            + _stap(0x0502, 0x00, second)), len(ident), len(first)


# ── the budget itself ────────────────────────────────────────────────────────

def test_a_refused_charge_stops_every_later_one():
    budget = DecodeBudget(limit=1000, card_limit=1000)
    assert budget.charge(600, scope="vu_record_arrays", offset=0)
    assert not budget.charge(600, scope="vu_record_arrays", offset=0x40, length=64)
    # a smaller charge would fit, but the decoded data must end at one place
    assert not budget.charge(10, scope="vu_record_arrays", offset=0x80, length=64)
    report = budget.report()
    assert report == {"limit_estimated_bytes": 1000, "used_estimated_bytes": 600,
                      "stopped_in": "vu_record_arrays", "stopped_at_offset": "0x00000040",
                      "units_not_decoded": 2, "bytes_not_decoded": 128}
    assert "vehicle-unit records at offset 0x00000040" in budget.reason()


def test_the_card_records_have_their_own_smaller_limit():
    budget = DecodeBudget(limit=1000, card_limit=300)
    assert budget.charge(200, scope="card_records", offset=0)
    assert not budget.charge(200, scope="card_records", offset=0x20, length=10)
    report = budget.report()
    assert (report["limit_estimated_bytes"], report["used_estimated_bytes"]) == (300, 200)
    assert report["stopped_in"] == "card_records"


def test_outside_a_parse_nothing_is_limited():
    assert decode_budget.current() is None
    assert decode_budget.charge(10 ** 15, scope="card_records")


def test_a_nested_parse_shares_its_files_budget():
    with decode_budget.decode_budget(limit=100) as outer:
        with decode_budget.decode_budget() as inner:
            assert inner is outer
        assert decode_budget.current() is outer
    assert decode_budget.current() is None


def test_each_thread_has_its_own_budget():
    seen = []
    with decode_budget.decode_budget(limit=100):
        worker = threading.Thread(target=lambda: seen.append(decode_budget.current()))
        worker.start()
        worker.join()
    assert seen == [None]


def test_the_estimates_follow_the_measured_costs():
    assert decode_budget.vu_record_cost(2) == 768 + 24
    assert decode_budget.vu_record_cost(64) == 768 + 768
    assert decode_budget.g1_message_cost(0x02, 100) == 12800
    assert decode_budget.g1_message_cost(0x04, 100) == 6400
    assert decode_budget.byte_cost(100) == 12800


# ── the three walks ──────────────────────────────────────────────────────────
#
# The structural walk runs first and charges every element it records (the
# section marker, each RecordArray, each message or EF with the hex it keeps);
# the budgets below add those charges so the decoding stops where it is meant to.

#: One generation-2 section (marker) and its one RecordArray (128 bytes kept).
_G2_STRUCTURE = decode_budget.element_cost(2) + decode_budget.element_cost(128)
#: One generation-1 message: 128 body bytes and the 128-byte signature kept.
_G1_MESSAGE_STRUCTURE = decode_budget.element_cost(128 + 128)
#: The card: identification (10 bytes) and two event files (128 bytes kept each).
_CARD_STRUCTURE = decode_budget.element_cost(10) + 2 * decode_budget.element_cost(128)

def test_a_generation_2_download_stops_at_the_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(decode_budget, "DECODED_SIZE_BUDGET", _G2_STRUCTURE
                        + 4 * decode_budget.vu_record_cost(64))
    result = _parse(tmp_path, _g2_speed_download(10))
    assert len(result["speed_blocks"]) == 4
    limit = result["metadata"]["decoded_data_limit"]
    assert limit["stopped_in"] == "vu_record_arrays"
    # the fifth block: marker (2) + array header (5) + four blocks
    assert limit["stopped_at_offset"] == f"0x{2 + 5 + 4 * 64:08X}"
    assert limit["bytes_not_decoded"] == 6 * 64
    assert result["is_partial"] is True
    assert result["partial_reason"].startswith("Decoding stopped at the decoded-data limit")
    assert any(f["code"] == "DECODED_DATA_LIMIT" for f in result["integrity_findings"])
    assert result["metadata"]["trep_report"]["complete_walk"] is False
    assert "_vu_walk_record_cap" not in result
    assert not result["metadata"].get("salvage_recovered")


def test_a_generation_1_download_stops_at_the_budget(tmp_path, monkeypatch):
    data = _g1_speed_download(2, 10)
    monkeypatch.setattr(decode_budget, "DECODED_SIZE_BUDGET", 2 * _G1_MESSAGE_STRUCTURE
                        + decode_budget.g1_message_cost(0x04, 2 + 10 * 64))
    result = _parse(tmp_path, data)
    assert len(result["speed_blocks"]) == 1
    units = result["vu_units"]
    assert [unit["path"] for unit in units] == ["normative", "not_decoded"]
    assert units[1]["reason"] == "decoded-data limit reached"
    assert result["metadata"]["decoded_data_limit"]["stopped_in"] == "g1_vu_messages"
    assert result["metadata"]["decoded_data_limit"]["stopped_at_offset"] == f"0x{units[1]['offset']:08X}"
    assert result["is_partial"] is True
    # not a damaged file: no byte scan and no fallback over the undecoded bytes
    assert not result["metadata"].get("fallback_reasons")
    assert not result["metadata"].get("vu_heuristic_units")
    assert result["metadata"]["trep_report"]["complete_walk"] is False


def test_a_card_stops_at_the_card_budget(tmp_path, monkeypatch):
    data, ident_length, first_length = _card_with_two_event_files()
    monkeypatch.setattr(decode_budget, "CARD_DECODED_SIZE_BUDGET", _CARD_STRUCTURE
                        + decode_budget.byte_cost(ident_length + first_length))
    result = _parse(tmp_path, data)
    assert len(result["events"]) == 6
    limit = result["metadata"]["decoded_data_limit"]
    assert limit["stopped_in"] == "card_records"
    assert limit["bytes_not_decoded"] == first_length
    assert result["is_partial"] is True
    assert result["metadata"]["integrity_check"].endswith(
        "; decoding stopped at the decoded-data limit")
    # the record keeps its place in the file
    assert [len(v) for k, v in result["raw_tags"].items() if k.startswith("0502")] == [2]


def test_the_same_files_are_whole_under_the_real_budget(tmp_path):
    for name, data in (("g2.ddd", _g2_speed_download(10)),
                       ("g1.ddd", _g1_speed_download(2, 10)),
                       ("card.ddd", _card_with_two_event_files()[0])):
        result = _parse(tmp_path, data, name)
        assert "decoded_data_limit" not in result["metadata"], name
        assert "; decoding stopped" not in result["metadata"]["integrity_check"]
    assert len(result["events"]) == 12


MOCK_DIR = Path(__file__).resolve().parents[1] / "mock_data"


@pytest.mark.skipif(not MOCK_DIR.is_dir(), reason="mock downloads not generated")
def test_the_mock_downloads_stay_far_below_the_budget():
    files = sorted(MOCK_DIR.glob("*.ddd"))
    assert files
    for path in files:
        budget, token = decode_budget.begin()
        try:
            DecoderRegistry.reset_instance()
            result = TachoParser(str(path)).parse()
        finally:
            decode_budget.end(token)
        assert "decoded_data_limit" not in result["metadata"], path.name
        assert budget.used < decode_budget.DECODED_SIZE_BUDGET / 20, path.name
        assert budget.card_used < decode_budget.CARD_DECODED_SIZE_BUDGET / 10, path.name


# ── what a reader is shown ───────────────────────────────────────────────────

def test_the_reports_name_the_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(decode_budget, "DECODED_SIZE_BUDGET", _G2_STRUCTURE
                        + 4 * decode_budget.vu_record_cost(64))
    result = _parse(tmp_path, _g2_speed_download(10))
    meta = result["metadata"]
    from app.integrity_findings import KIND_INCOMPLETE, integrity_findings
    kinds, warnings, _notices = integrity_findings(result)
    assert KIND_INCOMPLETE in kinds
    assert any(w.startswith("• Decoding stopped at the decoded-data limit (")
               for w in warnings)
    from core.utils.report_format import _parse_state_rows
    rows = dict(_parse_state_rows(meta))
    assert rows["Decoding stopped"].endswith("384 byte(s) were not decoded and are not shown")
    import io
    from app.cli import print_summary
    out = io.StringIO()
    print_summary(result, file=out)
    assert "Warning: Decoding stopped at the decoded-data limit" in out.getvalue()
    json.dumps(meta["decoded_data_limit"])   # plain data
    section = meta["vu_section_schema"][0]
    assert section["dropped_reason"] == "decoded-data limit"


# ── tag names (engine._load_tags) ────────────────────────────────────────────

def _names_file(directory, name):
    (directory / "all_tacho_tags.json").write_text(json.dumps({"ABCD": name}))


def test_a_tag_names_file_in_the_current_directory_is_not_read(tmp_path, monkeypatch):
    _names_file(tmp_path, "Name from the working directory")
    monkeypatch.chdir(tmp_path)
    parser = TachoParser(str(tmp_path / "missing.ddd"))
    assert 0xABCD not in parser.TAGS


def test_the_tag_names_file_next_to_the_engine_is_read(tmp_path, monkeypatch):
    _names_file(tmp_path, "Name from the program folder")
    monkeypatch.setattr(engine_module, "__file__", str(tmp_path / "engine.py"))
    parser = TachoParser(str(tmp_path / "missing.ddd"))
    assert parser.TAGS[0xABCD] == "Name from the program folder"


@pytest.mark.parametrize("registered", [0x0501])
def test_the_tag_names_file_cannot_rename_a_registered_tag(tmp_path, monkeypatch, registered):
    (tmp_path / "all_tacho_tags.json").write_text(json.dumps({f"{registered:04X}": "Other"}))
    monkeypatch.setattr(engine_module, "__file__", str(tmp_path / "engine.py"))
    parser = TachoParser(str(tmp_path / "missing.ddd"))
    assert parser.TAGS[registered] != "Other"


# ── a signed card that reaches the limit (signature verdict: human review) ───

def test_a_signed_card_that_reaches_the_limit_is_partial_not_verified(monkeypatch):
    """Records after the stop are not decoded, so nobody checked that an EF
    signature covers them: the card verdict cannot stay "Verified".

    The structural walk is charged too, so the stop also leaves the last EF's
    signature record unread: that EF reads as having no signature, which the
    EF check reports as on master for a card whose last signature is missing
    ("EF Signature Mismatch"), and the verdict is unverified, not partial."""
    import logging
    from core.utils.report_format import VERDICT_UNVERIFIED, integrity_verdict
    from tests.unit.card_crypto import (
        g1_cert_records, g1_core_payloads, g1_identity, parse_bytes,
        signed_pairs, stap, trust_store)
    logging.disable(logging.CRITICAL)
    try:
        identity = g1_identity()
        card = (stap(0x0002, 0x00, bytes(25))
                + g1_cert_records(identity["card_cert"], identity["msca_cert"])
                + signed_pairs(g1_core_payloads(), identity["card_key"], 1))
        with trust_store(g1_erca_key=identity["erca_key"]) as certs_dir:
            budget, token = decode_budget.begin()
            try:
                _parser, whole = parse_bytes(card, certs_dir)
            finally:
                decode_budget.end(token)
            assert whole["metadata"]["integrity_check"] == "Verified"
            monkeypatch.setattr(decode_budget, "CARD_DECODED_SIZE_BUDGET",
                                budget.card_used - 1)
            _parser, stopped = parse_bytes(card, certs_dir)
    finally:
        logging.disable(logging.NOTSET)
    assert stopped["metadata"]["decoded_data_limit"]["stopped_in"] == "card_records"
    assert stopped["metadata"]["integrity_check"] == (
        "Unverified (EF Signature Mismatch); decoding stopped at the decoded-data limit")
    assert integrity_verdict(stopped) == VERDICT_UNVERIFIED
    assert stopped["is_partial"] is True
    efv = stopped["ef_signature_verification"]
    assert [r["reason"] for r in efv["ef_results"] if r["status"] != "verified"] == [
        "missing signature"]
    assert efv["unsigned_bytes"] > 0          # the unread tail is outside every EF


def test_a_record_the_file_cuts_short_is_charged_too(tmp_path, monkeypatch):
    """The complete records of a cut record (#55) are decoded through the
    same budget as every other card record."""
    data, ident_length, first_length = _card_with_two_event_files()
    # cut the second event file in its last record: 5 complete records remain
    data = data[:-10]
    monkeypatch.setattr(decode_budget, "CARD_DECODED_SIZE_BUDGET", _CARD_STRUCTURE
                        + decode_budget.byte_cost(ident_length + first_length))
    result = _parse(tmp_path, data)
    assert len(result["events"]) == 6                 # only the first file
    assert result["metadata"]["decoded_data_limit"]["stopped_in"] == "card_records"
    assert result["metadata"]["truncated_record"]["records_decoded"] is False
    monkeypatch.undo()
    whole = _parse(tmp_path, data, "again.ddd")
    assert len(whole["events"]) == 6 + 5
    assert "decoded_data_limit" not in whole["metadata"]


# ── a signed vehicle unit that reaches the limit (signature verdict) ─────────
#
# No synthetic vehicle-unit signer exists yet (C01), so the signature outcome
# is set the way a fully verified, root-anchored download sets it; the limit
# must cap the verdict whatever the signatures say.

def _as_verified_vu(monkeypatch):
    def verified_chain(self):
        self.results["signature_verification"] = {
            "available": True, "msca_to_vu": True, "all_treps_valid": True,
            "root_anchored": True}
        self.validation_status = "Verified (VU Chain)"
    monkeypatch.setattr(TachoParser, "_validate_certificate_chain", verified_chain)
    monkeypatch.setattr(TachoParser, "_verify_g1_vu_signatures", lambda self: None)
    import core.crypto.vu_signature as vu_signature
    monkeypatch.setattr(vu_signature, "verify_vu_download", lambda *a, **k: {
        "available": True, "msca_to_vu": True, "all_treps_valid": True,
        "root_anchored": True})


@pytest.mark.parametrize("build, scope", [
    (lambda: _g1_speed_download(2, 10), "g1_vu_messages"),
    (lambda: _g2_speed_download(10), "vu_record_arrays"),
])
def test_a_signed_vehicle_unit_that_reaches_the_limit_is_partial(tmp_path, monkeypatch,
                                                                 build, scope):
    from core.utils.report_format import (VERDICT_PARTIAL, VERDICT_VERIFIED,
                                          _parse_state_rows, integrity_verdict)
    _as_verified_vu(monkeypatch)
    whole = _parse(tmp_path, build(), "whole.ddd")
    assert whole["metadata"]["integrity_check"] == "Verified (VU Chain)"
    assert integrity_verdict(whole) == VERDICT_VERIFIED

    budget, token = decode_budget.begin()
    try:
        _parse(tmp_path, build(), "measure.ddd")
    finally:
        decode_budget.end(token)
    monkeypatch.setattr(decode_budget, "DECODED_SIZE_BUDGET", budget.used - 1)
    stopped = _parse(tmp_path, build(), "stopped.ddd")
    meta = stopped["metadata"]
    assert meta["decoded_data_limit"]["stopped_in"] == scope
    assert meta["integrity_check"] == "Partial (decoding stopped at the decoded-data limit)"
    assert integrity_verdict(stopped) == VERDICT_PARTIAL
    assert stopped["is_partial"] is True
    assert "Decoding stopped" in dict(_parse_state_rows(meta))
    # the signature report says it too: its signatures stay valid over the
    # raw bytes, but "all TREP signatures valid" is never read alone
    sv = stopped["signature_verification"]
    assert sv["all_treps_valid"] is True
    assert sv["decoding_stopped"] == stopped["partial_reason"]
    assert "decoding stopped at the decoded-data limit" in sv["summary"]
    from app.integrity_findings import integrity_findings, technical_reason
    assert technical_reason(stopped) == (
        "signatures valid, decoding stopped at the decoded-data limit")
    _kinds, warnings, _notices = integrity_findings(stopped)
    assert not any("verified (root anchored)" in w for w in warnings)


def test_the_core_verdict_is_never_verified_once_the_limit_is_reached():
    from core.utils.report_format import VERDICT_PARTIAL, integrity_verdict
    result = {"metadata": {"is_vu": True, "integrity_check": "Verified (VU Chain)",
                           "decoded_data_limit": {"stopped_in": "vu_record_arrays"}},
              "signature_verification": {"msca_to_vu": True, "all_treps_valid": True,
                                         "root_anchored": True}}
    assert integrity_verdict(result) == VERDICT_PARTIAL


# ── structural elements are charged too ──────────────────────────────────────

def test_a_flood_of_unregistered_card_elements_stops_at_the_card_budget(tmp_path, monkeypatch):
    ident = bytes([0x01, 0x00, 0x00]) + bytes(7)
    data = _stap(0x0501, 0x00, ident) + _stap(0x9999, 0x00, b"") * 5000
    monkeypatch.setattr(decode_budget, "CARD_DECODED_SIZE_BUDGET",
                        1000 * decode_budget.element_cost(0))
    result = _parse(tmp_path, data)
    limit = result["metadata"]["decoded_data_limit"]
    assert limit["stopped_in"] == "card_records"
    recorded = sum(len(v) for k, v in result["raw_tags"].items() if k.startswith("9999"))
    assert recorded < 1000
    # the bytes after the stop are unread, never presented as framed records
    assert result["coverage"]["classifications"].get("Unknown", 0) >= 5 * (5000 - 1000)
    assert result["is_partial"] is True


def test_a_vehicle_unit_stream_stops_at_the_record_array_cap(tmp_path, monkeypatch):
    import core.parser.vu_dispatcher as vu_dispatcher
    monkeypatch.setattr(vu_dispatcher, "VU_MAX_RECORD_ARRAYS", 100)
    data = b"\x76\x21" + struct.pack(">BHH", 0x01, 2, 0) * 1000
    result = _parse(tmp_path, data)
    limit = result["metadata"]["decoded_data_limit"]
    assert limit["stopped_in"] == "vu_record_arrays"
    assert limit["stopped_at_offset"] == f"0x{2 + 5 * 100:08X}"
    # the message names the cap that was reached, not the decoded size
    assert (limit["stopped_by"], limit["cap_count"]) == ("RecordArray", 100)
    assert result["partial_reason"].startswith(
        "Decoding stopped at the RecordArray limit (100 per file) in the "
        "vehicle-unit records at offset")
    assert "MB" not in result["partial_reason"]
    assert result["metadata"]["integrity_check"].endswith(
        "; decoding stopped at the RecordArray limit")
    assert result["metadata"]["trep_report"]["complete_walk"] is False
    arrays = sum(len(v) for k, v in result["raw_tags"].items() if "RecordType" in k
                 or k.startswith("7621_VU_Overview >"))
    assert arrays <= 100
    from core.utils.report_format import VERDICT_VERIFIED, integrity_verdict
    assert integrity_verdict(result) != VERDICT_VERIFIED
    assert result["is_partial"] is True


def test_the_record_array_cap_is_sections_times_sixteen():
    """65 536 is exactly 4 096 sections times 16 arrays; Appendix 7 prescribes
    at most 11 arrays per section, so prescribed sections stay below it."""
    from app.engine import MAX_VU_SECTIONS
    from core.parser.vu_dispatcher import TREP_ARRAY_SCHEMA, VU_MAX_RECORD_ARRAYS
    assert VU_MAX_RECORD_ARRAYS == MAX_VU_SECTIONS * 16
    assert max(len(schema) for schema in TREP_ARRAY_SCHEMA.values()) <= 16


def test_a_section_of_many_arrays_is_walked_in_linear_time(tmp_path):
    """validate_section_schema counted each array type once per array
    (quadratic): 80 000 empty arrays took seconds, 840 000 minutes."""
    import time
    from core.parser.vu_dispatcher import validate_section_schema
    observed = [(0x01, 0)] * 200_000
    start = time.perf_counter()
    validate_section_schema(0x21, observed)
    assert time.perf_counter() - start < 2.0
