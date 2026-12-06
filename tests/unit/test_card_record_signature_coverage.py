"""Card records are decoded only when an EF signature covers them.

A card download reads as verified only when every record decoded into the
results is covered by a verified EF signature (or is one of the few records
the norm leaves unsigned: EF_ICC, EF_IC, the certificates, EF Card_Download,
each once per data type byte). Records with a type byte other than the data
appendices 0x00 (G1) and 0x02 (G2) are never decoded; their bytes, and any
bytes outside every record, make an otherwise verified card partial, as for a
vehicle-unit download with bytes outside its signed sections.

Real RSA / ECDSA throughout (tests.unit.card_crypto); synthetic data only.
"""
import logging

import pytest

from core.crypto.ef_signature import card_signature_coverage
from core.parser.deterministic import DeterministicParser
from core.utils.report_format import (
    VERDICT_PARTIAL, VERDICT_UNVERIFIED, VERDICT_VERIFIED, integrity_verdict)
from tests.unit.card_crypto import (
    g1_cert_records,
    g1_core_payloads,
    g1_identity,
    g2_cert_records,
    g2_core_payloads,
    parse_bytes,
    signed_pairs,
    stap,
    trust_store,
    trusted_root_and_msca,
)

EF_ICC = bytes(25)


def _identification(surname):
    """A G1 Identification EF (0x0520): CardIdentification(65) + holder(78)."""
    payload = bytearray(143)
    payload[65] = 1
    payload[66:101] = surname.encode().ljust(35)
    payload[102] = 1
    payload[103:138] = b"FIRST".ljust(35)
    return bytes(payload)


@pytest.fixture(scope="module")
def g1_card():
    logging.disable(logging.CRITICAL)
    identity = g1_identity()
    payloads = g1_core_payloads()
    payloads[0x0520] = _identification("SIGNED")
    card = (stap(0x0002, 0x00, EF_ICC)
            + g1_cert_records(identity["card_cert"], identity["msca_cert"])
            + signed_pairs(payloads, identity["card_key"], 1))
    yield identity, card
    logging.disable(logging.NOTSET)


@pytest.fixture(scope="module")
def g2_card():
    erca_cert, identity = trusted_root_and_msca()
    card = (stap(0x0002, 0x00, EF_ICC)
            + g2_cert_records(identity["card_cert"], identity["msca_cert"])
            + signed_pairs(g2_core_payloads(), identity["card_key"], 2))
    return erca_cert, card


def _parse_g1(g1_card, extra=b""):
    identity, card = g1_card
    with trust_store(g1_erca_key=identity["erca_key"]) as certs_dir:
        return parse_bytes(card + extra, certs_dir)


def _parse_g2(g2_card, extra=b""):
    erca_cert, card = g2_card
    with trust_store(g2_erca_cert=erca_cert) as certs_dir:
        return parse_bytes(card + extra, certs_dir)


# ── baselines ──────────────────────────────────────────────────────────────

def test_signed_g1_card_is_verified(g1_card):
    _parser, result = _parse_g1(g1_card)
    assert result["metadata"]["integrity_check"] == "Verified"
    assert integrity_verdict(result) == VERDICT_VERIFIED
    efv = result["ef_signature_verification"]
    assert efv["unsigned_records"] == [] and efv["unsigned_dtype_records"] == []
    assert "unsigned_bytes" not in efv
    assert result["driver"]["surname"] == "SIGNED"
    # internal walk data never leaks into the published result
    assert not any(key.startswith("_card_") for key in result)


def test_signed_g2_card_is_verified(g2_card):
    _parser, result = _parse_g2(g2_card)
    assert result["metadata"]["integrity_check"] == "Verified"
    assert integrity_verdict(result) == VERDICT_VERIFIED


# ── records with a type byte no EF signature covers ───────────────────────

@pytest.mark.parametrize("dtype", [0x04, 0x05, 0x0A, 0x0E])
def test_record_with_other_type_byte_is_not_decoded(g1_card, dtype):
    record = stap(0x0520, dtype, _identification("OTHER"))
    _parser, result = _parse_g1(g1_card, record)

    # The signed Identification is the one shown; the other copy is not decoded.
    assert result["driver"]["surname"] == "SIGNED"
    efv = result["ef_signature_verification"]
    assert efv["unsigned_dtype_records"] == [{
        "tag": "0x0520", "dtype": f"0x{dtype:02X}",
        "offset": len(g1_card[1]), "length": 143}]
    assert efv["unsigned_bytes"] == 5 + 143
    assert result["metadata"]["integrity_check"] == "Partial (148 byte(s) outside signed EFs)"
    assert integrity_verdict(result) == VERDICT_PARTIAL


def test_certificate_with_other_type_byte_does_not_feed_the_chain(g1_card):
    other = g1_identity()
    parser, result = _parse_g1(g1_card, stap(0xC100, 0x04, other["card_cert"]))

    assert parser.card_cert_g1 == g1_card[0]["card_cert"]
    assert integrity_verdict(result) == VERDICT_PARTIAL


def test_container_with_other_type_byte_is_not_walked():
    walker = DeterministicParser()
    walker.is_vu = False
    assert walker._may_walk_container(0x00) and walker._may_walk_container(0x02)
    assert walker._may_walk_container(None)
    assert not walker._may_walk_container(0x04)
    assert not walker._may_walk_container(0x01)
    walker.is_vu = True
    assert walker._may_walk_container(0x04)


# ── decoded data records that no EF signature covers ──────────────────────

def test_g1_data_record_outside_the_signed_set_keeps_card_unverified(g1_card):
    _parser, result = _parse_g1(g1_card, stap(0x0101, 0x00, bytes(30)))

    assert result["metadata"]["integrity_check"] == "Unverified (Unsigned Data: 0x0101)"
    assert integrity_verdict(result) == VERDICT_UNVERIFIED
    assert result["ef_signature_verification"]["unsigned_records"][0]["tag"] == "0x0101"


def test_g2_data_only_controller_activity_record_keeps_card_unverified(g2_card):
    # EF Controller_Activity_Data (050Ch, a control card's EF): pointer + one
    # 46-byte record with no signature record after it. On this driver card it
    # is not decoded into the results, but it still counts for the signature
    # check: the card stays unverified, as on master.
    record = bytes([0xC0]) + (1_700_000_000).to_bytes(4, "big") + bytes(41)
    _parser, result = _parse_g2(g2_card, stap(0x050C, 0x02, b"\x00\x00" + record))
    assert not result.get("controller_activities")

    assert result["metadata"]["integrity_check"] == "Unverified (Unsigned Data: 0x050C)"
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


def test_second_copy_of_a_spec_unsigned_record_keeps_card_unverified(g2_card):
    _parser, result = _parse_g2(g2_card, stap(0x0002, 0x00, EF_ICC))

    assert result["metadata"]["integrity_check"] == "Unverified (Unsigned Data: 0x0002)"
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


def test_card_download_record_is_accepted_unsigned_once(g1_card):
    _parser, result = _parse_g1(g1_card, stap(0x050E, 0x00, bytes(4)))
    assert result["metadata"]["integrity_check"] == "Verified"

    _parser, result = _parse_g1(
        g1_card, stap(0x050E, 0x00, bytes(4)) + stap(0x050E, 0x00, bytes(4)))
    assert result["metadata"]["integrity_check"] == "Unverified (Unsigned Data: 0x050E)"


# ── bytes outside every record ─────────────────────────────────────────────

def test_unknown_trailing_bytes_make_a_signed_g1_card_partial(g1_card):
    _parser, result = _parse_g1(g1_card, b"\xAB" * 7)

    efv = result["ef_signature_verification"]
    assert efv["unsigned_bytes"] == 7
    assert efv["unsigned_ranges"] == [[len(g1_card[1]), len(g1_card[1]) + 7]]
    assert result["metadata"]["integrity_check"] == "Partial (7 byte(s) outside signed EFs)"
    assert integrity_verdict(result) == VERDICT_PARTIAL


def test_unknown_trailing_bytes_make_a_signed_g2_card_partial(g2_card):
    _parser, result = _parse_g2(g2_card, b"\x05\x04\x02\xff\xff" + bytes(30))

    assert result["metadata"]["integrity_check"].startswith("Partial (")
    assert integrity_verdict(result) == VERDICT_PARTIAL


def test_padding_after_a_signed_card_stays_verified(g1_card):
    _parser, result = _parse_g1(g1_card, b"\x00" * 16)
    assert result["metadata"]["integrity_check"] == "Verified"


# ── records without a type byte (BER-TLV) ─────────────────────────────────

@pytest.mark.parametrize("extra", [
    b"\x7f\x21\x0a" + b"\x11" * 10,             # constructed (certificate) tag
    b"\x7f\x4e\x0a\x42\x08" + b"C" * 8,        # constructed container
    b"\x5f\x20\x08" + b"B" * 8,                  # primitive tag
])
def test_ber_tlv_records_after_a_signed_card_are_not_decoded(g1_card, extra):
    """A card is walked record by record with a type byte (STAP): BER-TLV bytes
    at its top level are never decoded, only counted as unsigned bytes."""
    _parser, result = _parse_g1(g1_card, extra)

    efv = result["ef_signature_verification"]
    assert efv["unsigned_records"] == []
    assert efv["unsigned_bytes"] == len(extra)
    assert result["metadata"]["integrity_check"] == (
        f"Partial ({len(extra)} byte(s) outside signed EFs)")
    assert integrity_verdict(result) == VERDICT_PARTIAL


# ── the coverage function itself ──────────────────────────────────────────

def _record(tag, dtype, offset=0, length=10, decoded=True):
    return {"tag": tag, "dtype": dtype, "offset": offset, "length": length,
            "decoded": decoded}


def test_coverage_accounts_records_by_tag_and_generation():
    ef_results = [{"tag": "0x0520", "gen": "G1", "status": "verified"},
                  {"tag": "0x0504", "gen": "G2", "status": "failed"}]
    records = [
        _record(0x0520, 0x00),             # verified pair
        _record(0x0504, 0x02),             # failed pair: reported there, not here
        _record(0x0520, 0x02, 20),         # no G2 entry at all
        _record(0x0520, 0x01, 40),         # signature block: not a data record
        _record(0x9001, 0x00, 60, decoded=False),  # framed, never decoded
    ]
    coverage = card_signature_coverage(records, [], [(100, 104)], ef_results)

    assert [r["tag"] for r in coverage["unsigned_records"]] == ["0x0520"]
    assert coverage["unsigned_records"][0]["dtype"] == "0x02"
    assert coverage["unsigned_ranges"] == [[60, 75], [100, 104]]
    assert coverage["unsigned_bytes"] == 15 + 4


def test_coverage_allows_each_spec_unsigned_record_once_per_application():
    from core.crypto.ef_signature import (
        SPEC_UNSIGNED_APPLICATION_TAGS, SPEC_UNSIGNED_COMMON_TAGS)
    records = [_record(tag, 0x00, i * 20) for i, tag in enumerate(sorted(SPEC_UNSIGNED_COMMON_TAGS))]
    for dtype, tags in SPEC_UNSIGNED_APPLICATION_TAGS.items():
        records += [_record(tag, dtype, 100 * (dtype + 1) + i * 20)
                    for i, tag in enumerate(sorted(tags))]
    assert card_signature_coverage(records, [], [], [])["unsigned_records"] == []

    records.append(_record(0xC108, 0x02, 900))   # a second G2 copy is not
    unsigned = card_signature_coverage(records, [], [], [])["unsigned_records"]
    assert [(r["tag"], r["offset"]) for r in unsigned] == [("0xC108", 900)]


def test_common_records_are_accepted_once_per_application_when_identical():
    def common(dtype, offset, digest):
        return {**_record(0x0002, dtype, offset), "digest": digest}

    # The same EF ICC stored for each application: both accepted.
    records = [common(0x00, 0, "aa"), common(0x02, 40, "aa")]
    assert card_signature_coverage(records, [], [], [])["unsigned_records"] == []

    # A third copy, a copy with other bytes, or a copy without a digest is not.
    for extra in (common(0x02, 80, "aa"), common(0x00, 80, "aa")):
        unsigned = card_signature_coverage(records + [extra], [], [], [])["unsigned_records"]
        assert [(r["tag"], r["offset"]) for r in unsigned] == [("0x0002", 80)]
    for second in (common(0x02, 40, "bb"), _record(0x0002, 0x02, 40)):
        unsigned = card_signature_coverage([records[0], second], [], [], [])["unsigned_records"]
        assert [(r["tag"], r["dtype"]) for r in unsigned] == [("0x0002", "0x02")]


EF_IC = b"\x11" * 8


def test_g2_card_with_common_files_stored_for_both_applications_is_verified(g2_card):
    """Tools that read both applications store EF ICC and EF IC twice, with
    type bytes 0x00 and 0x02: the same files, unsigned by design."""
    common = (stap(0x0002, 0x02, EF_ICC) + stap(0x0005, 0x00, EF_IC)
              + stap(0x0005, 0x02, EF_IC))
    _parser, result = _parse_g2(g2_card, common)

    assert result["ef_signature_verification"]["unsigned_records"] == []
    assert result["metadata"]["integrity_check"] == "Verified"
    assert integrity_verdict(result) == VERDICT_VERIFIED


@pytest.mark.parametrize("extra", [
    stap(0x0002, 0x02, EF_ICC) + stap(0x0002, 0x02, EF_ICC),   # a third copy
    stap(0x0002, 0x02, b"\x22" + EF_ICC[1:]),                  # other bytes
])
def test_g2_card_with_a_third_or_different_common_file_is_unverified(g2_card, extra):
    _parser, result = _parse_g2(g2_card, extra)

    assert result["metadata"]["integrity_check"] == "Unverified (Unsigned Data: 0x0002)"
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


@pytest.mark.parametrize("tag, dtype", [
    (0xC100, 0x02),   # Card_Certificate is a first-generation application file
    (0xC101, 0x00),   # CardSignCertificate is second-generation only
    (0xC109, 0x00),   # Link_Certificate is second-generation only
])
def test_application_record_outside_its_application_is_not_accepted(tag, dtype):
    unsigned = card_signature_coverage([_record(tag, dtype)], [], [], [])["unsigned_records"]
    assert [(r["tag"], r["dtype"]) for r in unsigned] == [(f"0x{tag:04X}", f"0x{dtype:02X}")]


def test_workshop_card_download_record_is_accepted_once_per_application():
    records = [_record(0x0509, 0x00, 0), _record(0x0509, 0x02, 20)]
    assert card_signature_coverage(records, [], [], [])["unsigned_records"] == []
    records.append(_record(0x0509, 0x00, 40))
    unsigned = card_signature_coverage(records, [], [], [])["unsigned_records"]
    assert [(r["tag"], r["offset"]) for r in unsigned] == [("0x0509", 40)]


# ── the more severe outcome wins ───────────────────────────────────────────

def _fold(status, efv):
    """Run the card verdict fold on a given chain status and EF report."""
    from app.engine import TachoParser

    parser = object.__new__(TachoParser)
    parser.is_vu = False
    parser.validation_status = status
    parser.results = {"ef_signature_verification": efv}
    parser._apply_ef_verdict(True)
    return parser.validation_status


def test_partial_chain_with_unsigned_data_reads_unverified():
    """With a chain verdict that is already partial, decoded data that no EF
    signature covers still makes the card unverified: the more severe
    outcome wins."""
    unsigned = [{"tag": "0x050C", "dtype": "0x02", "offset": 0, "length": 10}]

    assert _fold("Partial (chain)", {"unsigned_records": []}) == "Partial (chain)"
    assert _fold("Partial (chain)", {"unsigned_records": unsigned}) == (
        "Unverified (Unsigned Data: 0x050C)")
    # A negative chain verdict is kept as it is.
    assert _fold("Invalid Certificate Chain", {"unsigned_records": unsigned}) == (
        "Invalid Certificate Chain")


def test_report_verdict_puts_unsigned_data_before_a_partial_string():
    result = {"metadata": {"is_vu": False,
                           "integrity_check": "Partial (7 byte(s) outside signed EFs)"},
              "ef_signature_verification": {"unsigned_records": [
                  {"tag": "0x0101", "dtype": "0x00", "offset": 0, "length": 30}]}}
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


def test_coverage_treats_records_without_a_type_byte_as_unsigned():
    """No type byte means no EF signature can cover the record: decoded, it
    keeps the card unverified; undecoded, it counts as unsigned bytes. The
    unsigned-file exceptions never apply to it."""
    records = [_record(0x7F21, None, 0, 10),
               _record(0x0002, None, 20, 25),
               _record(0x5F20, None, 60, 3, decoded=False)]
    coverage = card_signature_coverage(records, [], [], [])
    assert [(r["tag"], r["dtype"]) for r in coverage["unsigned_records"]] == [
        ("0x7F21", None), ("0x0002", None)]
    assert coverage["unsigned_ranges"] == [[60, 68]]
    assert coverage["unsigned_bytes"] == 8


def test_coverage_counts_records_with_other_type_bytes_as_unsigned_bytes():
    coverage = card_signature_coverage(
        [], [{"tag": 0x0520, "dtype": 0x04, "offset": 10, "length": 20}], [], [])
    assert coverage["unsigned_dtype_records"] == [
        {"tag": "0x0520", "dtype": "0x04", "offset": 10, "length": 20}]
    assert coverage["unsigned_ranges"] == [[10, 35]]
    assert coverage["unsigned_bytes"] == 25


# ── the window's status label follows the core verdict ─────────────────────

def _status_label(data):
    pytest.importorskip("tkinter")
    from app.gui_explorer_status import StatusMixin
    return StatusMixin._integrity_label(None, data)


def test_status_label_is_never_better_than_the_core_verdict():
    """A ``Partial`` integrity text with decoded unsigned data is unverified for
    the core verdict, and must not read as a partial verification."""
    data = {"metadata": {"is_vu": False,
                         "integrity_check": "Partial (7 byte(s) outside signed EFs)"},
            "ef_signature_verification": {
                "ef_results": [{"tag": "0x0520", "gen": "G1", "status": "verified"}],
                "unsigned_records": [
                    {"tag": "0x0101", "dtype": "0x00", "offset": 0, "length": 30}]}}

    assert integrity_verdict(data) == VERDICT_UNVERIFIED
    label = _status_label(data)
    assert label == "Not all signatures checked"
    assert "Partial" not in label
    # The reason is named in the integrity window's technical bullet.
    from app.integrity_findings import integrity_findings
    _kinds, warnings, _notices = integrity_findings(data)
    assert "\u2022 Card integrity: EF signatures incomplete" in warnings


def test_status_label_for_a_verified_text_with_unsigned_bytes_is_partial():
    data = {"metadata": {"is_vu": False, "integrity_check": "Verified"},
            "ef_signature_verification": {
                "verified": 3, "total": 3,
                "ef_results": [{"tag": "0x0520", "gen": "G1", "status": "verified"}],
                "unsigned_records": [], "unsigned_bytes": 7}}

    assert integrity_verdict(data) == VERDICT_PARTIAL
    assert _status_label(data) == "Not all signatures checked"


@pytest.mark.parametrize("extra, expected", [
    ({"missing_core_efs": [0x0504]}, "EF signatures incomplete"),
    ({"untrusted_generations": ["G2"]}, "Card signing key not trusted"),
    ({"verified": 0}, "EF signatures incomplete"),
])
def test_status_label_never_shows_a_verified_text_the_core_rejects(extra, expected):
    """A "Verified" integrity text with a missing signed EF, an untrusted card
    key or nothing verified is unverified for the core verdict: the label says
    why, and never repeats the raw "Verified" text."""
    efv = {"verified": 3, "failed": 0, "skipped": 0, "total": 3,
           "ef_results": [{"tag": "0x0520", "gen": "G1", "status": "verified"}],
           "unsigned_records": [], "missing_core_efs": [],
           "untrusted_generations": []}
    efv.update(extra)
    data = {"metadata": {"is_vu": False, "integrity_check": "Verified"},
            "ef_signature_verification": efv}

    assert integrity_verdict(data) == VERDICT_UNVERIFIED
    label = _status_label(data)
    assert label == "Not all signatures checked"
    # The window's label is one of four words; the reason is the technical
    # bullet of the integrity window.
    from app.integrity_findings import integrity_findings, technical_reason
    assert technical_reason(data) == expected
    _kinds, warnings, _notices = integrity_findings(data)
    assert f"\u2022 Card integrity: {expected}" in warnings


@pytest.mark.parametrize("tag", [0x050A, 0x050C])
def test_an_ef_of_another_card_type_still_counts_for_the_signature_check(g1_card, tag):
    """050Ah/050Ch on a driver card are not decoded; an unsigned copy still
    keeps the card unverified (never better than with a decoder)."""
    _parser, result = _parse_g1(g1_card, stap(tag, 0x00, bytes(2 + 46 * 3)))
    assert not result.get("controller_activities") and not result.get("calibrations")
    # The same verdicts as on master: "Unsigned Data: 0x050C" for 050Ch, and
    # for 050Ah the EF signature check's own "EF Signature Mismatch".
    assert result["metadata"]["integrity_check"].startswith("Unverified (")
    assert integrity_verdict(result) == VERDICT_UNVERIFIED
