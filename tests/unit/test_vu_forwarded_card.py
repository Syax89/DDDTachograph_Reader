"""A card image relayed in a generation-2 VU download (TREP 06).

The VU signs none of those bytes: the card carries its own EF signatures
(Annex 1C Appendix 7, DDP_049 and DDP_050). The generation-1 verifier already
leaves the region out of the VU signatures. The generation-2 verifier counted
it as a VU section with a missing signature, so a valid download that relayed a
card read "not all signatures checked".

The relayed region must stop counting against the VU, and must never make the
download better than the card inside it is: only a card that verifies by itself
authenticates its bytes. Synthetic chains and data only.
"""
import os

import pytest

from app.engine import TachoParser
from core.crypto.vu_signature import settle_forwarded_cards, verify_vu_download
from core.utils.report_format import (
    VERDICT_PARTIAL, VERDICT_UNVERIFIED, VERDICT_VERIFIED, integrity_verdict)
from tests.unit import card_crypto, vu_crypto
from tests.unit import vu_synthetic as S
from tests.unit.test_card_resign import _card


@pytest.fixture(scope="module")
def parts(tmp_path_factory):
    """A signed VU download, a signed card image and one trust store for both."""
    base = tmp_path_factory.mktemp("forwarded")
    vu_identity = vu_crypto.g2_vu_identity()
    roots = vu_crypto.write_test_roots(vu_identity, str(base / "roots"))
    card, card_identity = card_crypto.resign_card(b"\x76\x06" + _card())
    card_crypto.write_card_test_roots(card_identity, roots)
    return {"vu": vu_crypto.g2_vu_download(vu_identity), "card": card, "roots": roots}


def _parse(data, roots):
    return TachoParser.from_bytes(data, name="d.ddd", trust_dir=roots).parse()


def test_a_valid_download_with_a_valid_relayed_card_reads_verified(parts):
    result = _parse(parts["vu"] + parts["card"], parts["roots"])
    sv = result["signature_verification"]
    assert [(t["trep"], t["signature_valid"]) for t in sv["treps"]] == [
        ("0x21", True), ("0x06", None)]
    assert sv["treps"][1]["reason"] == "card data forwarded in the VU transfer"
    assert sv["all_treps_valid"] is True
    assert "unsigned_bytes" not in sv and "unsigned_ranges" not in sv
    assert "1/1 valid" in sv["summary"] and "unsigned" not in sv["summary"]
    assert result["metadata"]["integrity_check"] == "Verified (VU Chain)"
    assert integrity_verdict(result) == VERDICT_VERIFIED


def test_the_relayed_card_is_verified_as_a_card_of_its_own(parts):
    result = _parse(parts["vu"] + parts["card"], parts["roots"])
    verdicts = result["metadata"]["embedded_card_verdicts"]
    assert len(verdicts) == 1 and verdicts[0]["integrity_check"] == "Verified"
    assert verdicts[0]["ef_signatures"]["failed"] == 0


def test_a_relayed_card_with_a_damaged_ef_makes_the_download_unverified(parts):
    damaged = bytearray(parts["card"])
    damaged[len(damaged) // 2] ^= 0x55
    result = _parse(parts["vu"] + bytes(damaged), parts["roots"])
    sv = result["signature_verification"]
    assert sv["all_treps_valid"] is True            # the VU's own sections hold
    assert sv["unsigned_bytes"] > 0                 # the card's bytes stay unsigned
    assert sv["forwarded_cards_unverified"]
    assert result["metadata"]["integrity_check"].startswith("Unverified")
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


def test_a_relayed_card_that_does_not_close_never_improves_the_verdict(parts):
    result = _parse(parts["vu"] + parts["card"] + b"\x00\x01\x02\x03\x04\x05",
                    parts["roots"])
    assert integrity_verdict(result) == VERDICT_UNVERIFIED
    assert result["signature_verification"]["unsigned_bytes"] > 0


def test_a_relayed_card_without_its_roots_is_not_verified(parts, tmp_path):
    only_vu_roots = str(tmp_path / "roots")
    os.makedirs(only_vu_roots)
    for name in ("test_erca_root.bin",):
        with open(os.path.join(parts["roots"], name), "rb") as src, \
                open(os.path.join(only_vu_roots, name), "wb") as dst:
            dst.write(src.read())
    result = _parse(parts["vu"] + parts["card"], only_vu_roots)
    assert integrity_verdict(result) != VERDICT_VERIFIED


def test_a_download_made_of_a_relayed_card_alone_has_no_valid_vu_signature(parts):
    report = verify_vu_download(parts["card"], erca_keys=None)
    assert report["all_treps_valid"] is False


def test_the_vu_sections_are_still_required_to_verify(parts):
    data = bytearray(parts["vu"])
    data[bytes(data).index(S.VIN.encode("ascii")) + 3] ^= 0x01     # inside the VIN, signed
    result = _parse(bytes(data) + parts["card"], parts["roots"])
    assert result["signature_verification"]["all_treps_valid"] is False
    assert integrity_verdict(result) != VERDICT_VERIFIED


def test_settle_removes_only_the_cleared_ranges():
    report = {"unsigned_ranges": [[10, 50], [60, 70]], "unsigned_bytes": 50,
              "forwarded_card_ranges": [[20, 40]],
              "summary": "MSCA→VU: OK; 50 unsigned byte(s) outside signed sections"}
    assert settle_forwarded_cards(report, [[20, 40]]) is False
    assert report["unsigned_ranges"] == [[10, 20], [40, 50], [60, 70]]
    assert report["unsigned_bytes"] == 30
    assert report["summary"].endswith("30 unsigned byte(s) outside signed sections")


def test_settle_ignores_a_range_the_verifier_did_not_report():
    report = {"unsigned_ranges": [[10, 50]], "unsigned_bytes": 40,
              "forwarded_card_ranges": [[20, 40]], "summary": "x"}
    assert settle_forwarded_cards(report, [[0, 100]]) is False
    assert report["unsigned_bytes"] == 40


def test_settle_clears_everything_when_the_card_covers_all_unsigned_bytes():
    report = {"unsigned_ranges": [[20, 40]], "unsigned_bytes": 20,
              "forwarded_card_ranges": [[20, 40]],
              "summary": "ok; 20 unsigned byte(s) outside signed sections"}
    assert settle_forwarded_cards(report, [[20, 40]]) is True
    assert "unsigned_bytes" not in report and "unsigned_ranges" not in report
    assert report["summary"] == "ok"


def test_unsigned_bytes_between_the_vu_and_the_card_keep_the_download_partial(parts):
    result = _parse(parts["vu"] + b"\x00\x00\x00" + parts["card"], parts["roots"])
    sv = result["signature_verification"]
    assert sv["unsigned_bytes"] >= 3
    assert integrity_verdict(result) in (VERDICT_PARTIAL, VERDICT_UNVERIFIED)


def test_a_relayed_card_marker_with_nothing_behind_it_is_not_verified(parts):
    """A bare ``76 06`` leaves no unsigned byte, yet it is a card that was never there."""
    result = _parse(parts["vu"] + b"\x76\x06", parts["roots"])
    assert result["metadata"]["integrity_check"].startswith("Unverified")
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


def test_two_verified_relayed_cards_read_verified(parts):
    result = _parse(parts["vu"] + parts["card"] + parts["card"], parts["roots"])
    assert len(result["metadata"]["embedded_card_verdicts"]) == 2
    assert result["metadata"]["integrity_check"] == "Verified (VU Chain)"
    assert integrity_verdict(result) == VERDICT_VERIFIED


def test_two_relayed_cards_one_of_them_damaged_is_not_verified(parts):
    damaged = bytearray(parts["card"])
    damaged[len(damaged) // 2] ^= 0x55
    result = _parse(parts["vu"] + parts["card"] + bytes(damaged), parts["roots"])
    assert result["metadata"]["integrity_check"].startswith("Unverified")
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


def test_settle_ignores_an_empty_range():
    report = {"unsigned_ranges": [[10, 50]], "unsigned_bytes": 40,
              "forwarded_card_ranges": [[20, 20]], "summary": "x"}
    assert settle_forwarded_cards(report, [[20, 20]]) is False
    assert report["unsigned_ranges"] == [[10, 50]]
    assert report["unsigned_bytes"] == 40


def test_settle_survives_a_report_without_the_unsigned_count():
    report = {"unsigned_ranges": [[10, 50]], "forwarded_card_ranges": [[20, 40]],
              "summary": "x"}
    assert settle_forwarded_cards(report, [[20, 40]]) is False
    assert report["unsigned_bytes"] == 20


def test_a_download_without_a_relayed_card_is_unchanged(parts):
    result = _parse(parts["vu"], parts["roots"])
    sv = result["signature_verification"]
    assert "forwarded_card_ranges" not in sv and "forwarded_cards_unverified" not in sv
    assert [t["trep"] for t in sv["treps"]] == ["0x21"]
    assert result["metadata"]["integrity_check"] == "Verified (VU Chain)"


def test_the_window_names_the_unverified_relayed_card(parts):
    from app.integrity_findings import technical_reason
    damaged = bytearray(parts["card"])
    damaged[len(damaged) // 2] ^= 0x55
    result = _parse(parts["vu"] + bytes(damaged), parts["roots"])
    assert technical_reason(result) == "a card relayed in the download was not verified"
