"""A card image relayed through a generation-2 VU download (TREP 06).

DDP_049/DDP_050: the card's data are relayed as the card holds them, with the
signatures of its own EFs; the VU adds no SignatureRecordArray for them. So the
section is neither "a VU signature missing" nor bytes "no signature covers" (it
used to read both, and a valid download fell to *partial*). It counts as signed
only when the card itself verifies: a card that does not parse, does not read
"Verified" or has a failed EF signature puts its bytes back among the unsigned
ones. A region whose EF stream does not close was never left out. Generation 1
already excluded the card region from the missing VU signatures.

Synthetic keys, certificates and card data only.
"""
import tempfile

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.engine import TachoParser
from core.crypto.signature import SignatureValidator
from core.crypto.vu_signature import verify_vu_download
from core.utils.report_format import (
    VERDICT_UNVERIFIED, VERDICT_VERIFIED, integrity_verdict)
from tests.unit import card_crypto as C
from tests.unit import vu_crypto as V

CHA = bytes.fromhex("FF534D524454")


def _card(erca_key, root_chr=V.ROOT_CHR, tamper=False):
    """A generation-2 card chained to *erca_key* (a real, signed card image)."""
    msca = ec.generate_private_key(ec.SECP256R1())
    sign = ec.generate_private_key(ec.SECP256R1())
    msca_cert = C.cvc(msca, erca_key, root_chr, b"CMSCA001", CHA + bytes([14]))
    card_cert = C.cvc(sign, msca, b"CMSCA001", b"CARD0001", CHA + bytes([17]))
    payloads = C.g2_core_payloads()
    data = C.g2_cert_records(card_cert, msca_cert) + C.signed_pairs(payloads, sign, 2)
    if tamper:
        # One byte of a signed EF's data: its signature no longer matches.
        mark = next(iter(payloads.values()))
        at = data.index(mark)
        data = data[:at] + bytes([data[at] ^ 0xFF]) + data[at + 1:]
    return data


@pytest.fixture(scope="module")
def identity():
    return V.g2_vu_identity()


def _download(identity, relayed):
    return V.g2_vu_download(identity, sections=[]) + b"\x76\x06" + relayed


def _parse(identity, data):
    roots = V.write_test_roots(identity, tempfile.mkdtemp())
    return TachoParser.from_bytes(data, name="x.ddd", trust_dir=roots).parse()


def _report(identity, data):
    roots = V.write_test_roots(identity, tempfile.mkdtemp())
    keys = SignatureValidator(certs_dir=roots)._g2_erca_keys()
    return verify_vu_download(data, erca_keys=keys)


def test_a_valid_download_with_a_valid_relayed_card_is_verified(identity):
    data = _download(identity, _card(identity["erca_key"]))
    result = _parse(identity, data)
    sv = result["signature_verification"]
    assert sv["all_treps_valid"] is True and "unsigned_bytes" not in sv
    assert [(t["trep"], t["signature_valid"]) for t in sv["treps"]] == [
        ("0x21", True), ("0x06", None)]
    assert sv["treps"][1]["reason"] == "card data forwarded in the VU transfer"
    assert sv["summary"].count("TREP signatures: 1/1 valid") == 1
    assert [r["tlv_complete"] for r in sv["card_regions"]] == [True]
    assert result["metadata"]["integrity_check"] == "Verified (VU Chain)"
    assert integrity_verdict(result) == VERDICT_VERIFIED


def test_the_same_download_without_the_card_is_unchanged(identity):
    result = _parse(identity, V.g2_vu_download(identity, sections=[]))
    assert result["metadata"]["integrity_check"] == "Verified (VU Chain)"
    assert "card_regions" not in result["signature_verification"]


def test_a_relayed_card_with_a_failed_ef_signature_is_not_verified(identity):
    data = _download(identity, _card(identity["erca_key"], tamper=True))
    result = _parse(identity, data)
    sv = result["signature_verification"]
    # The VU's own signatures hold; the card's do not, and its bytes are not signed.
    assert sv["all_treps_valid"] is True and sv["msca_to_vu"] is True
    assert sv["embedded_cards_unverified"] and sv["unsigned_bytes"] > 0
    # A card whose own signatures fail is no better than before relayed cards
    # were left out of the VU's own signatures: unverified, not partial.
    assert sv["embedded_cards_rejected"]
    assert result["metadata"]["integrity_check"].startswith("Unverified (VU")
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


def test_a_relayed_card_under_another_root_is_not_verified(identity):
    stranger = ec.generate_private_key(ec.SECP256R1())
    result = _parse(identity, _download(identity, _card(stranger)))
    assert result["signature_verification"]["embedded_cards_unverified"]
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


def test_a_bare_card_marker_with_nothing_behind_it_is_not_verified(identity):
    """No unsigned byte is left, yet a card that was never there is not verified."""
    result = _parse(identity, _download(identity, b""))
    assert result["signature_verification"]["embedded_cards_rejected"]
    assert result["metadata"]["integrity_check"].startswith("Unverified (VU")
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


def test_two_valid_relayed_cards_read_verified(identity):
    card = _card(identity["erca_key"])
    result = _parse(identity, _download(identity, card + b"\x76\x06" + card))
    assert len(result["metadata"]["embedded_card_verdicts"]) == 2
    assert result["metadata"]["integrity_check"] == "Verified (VU Chain)"
    assert integrity_verdict(result) == VERDICT_VERIFIED


def test_one_damaged_relayed_card_among_two_is_not_verified(identity):
    good = _card(identity["erca_key"])
    bad = _card(identity["erca_key"], tamper=True)
    result = _parse(identity, _download(identity, good + b"\x76\x06" + bad))
    assert result["metadata"]["integrity_check"].startswith("Unverified (VU")
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


def test_a_relayed_card_followed_by_stray_bytes_is_not_verified(identity):
    card = _card(identity["erca_key"])
    result = _parse(identity, _download(identity, card + b"\xff\xff\xff\xff"))
    assert result["metadata"]["integrity_check"].startswith("Unverified (VU")
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


def test_a_relayed_card_that_does_not_close_stays_among_the_unsigned_bytes(identity):
    junk = bytes(range(1, 40))
    report = _report(identity, _download(identity, junk))
    assert report["card_regions"][0]["tlv_complete"] is False
    assert report["unsigned_bytes"] >= len(junk)
    result = _parse(identity, _download(identity, junk))
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


def test_the_verifier_alone_does_not_count_a_closed_card_as_unsigned(identity):
    report = _report(identity, _download(identity, _card(identity["erca_key"])))
    assert report["all_treps_valid"] is True
    assert "unsigned_bytes" not in report
    assert report["card_regions"][0]["bytes"] > 0


def test_the_window_names_the_unverified_relayed_card(identity):
    from app.integrity_findings import technical_reason
    result = _parse(identity, _download(identity, _card(identity["erca_key"], tamper=True)))
    assert technical_reason(result) == \
        "a card image relayed through the vehicle unit is not verified"


def test_an_unverified_relayed_card_does_not_hide_a_failed_vu_signature(identity):
    from app.integrity_findings import technical_reason
    result = _parse(identity, _download(identity, _card(identity["erca_key"], tamper=True)))
    result["signature_verification"]["all_treps_valid"] = False
    assert technical_reason(result) != \
        "a card image relayed through the vehicle unit is not verified"


def test_the_summary_says_the_relayed_card_is_not_verified(identity):
    result = _parse(identity, _download(identity, _card(identity["erca_key"], tamper=True)))
    sv = result["signature_verification"]
    assert f"{sv['unsigned_bytes']} unsigned byte(s)" in sv["summary"]
    assert "relayed through the VU is not verified" in sv["summary"]
    ok = _parse(identity, _download(identity, _card(identity["erca_key"])))
    assert "unsigned" not in ok["signature_verification"]["summary"]


def test_the_summary_counts_unsigned_bytes_once(identity):
    junk = bytes(range(1, 40))
    data = _download(identity, _card(identity["erca_key"], tamper=True)) + junk
    result = _parse(identity, data)
    summary = result["signature_verification"]["summary"]
    assert summary.count("unsigned byte(s) outside signed sections") == 1
    assert f"{result['signature_verification']['unsigned_bytes']} unsigned byte(s)" in summary
