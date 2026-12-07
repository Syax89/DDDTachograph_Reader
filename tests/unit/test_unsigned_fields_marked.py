"""What no signature covers is marked, never shown as verified (audit 2026-12-07 B1, B2).

* EF_ICC, EF_IC, EF_Card_Download and the Link_Certificate are stored without
  an EF signature by the specification. The result lists them under
  ``ef_signature_verification.unsigned_by_specification`` with the result
  keys they feed. The card's Link_Certificate is checked against the trusted
  roots and declared ``used_in_chain: False``.
* The CAR a generation-1 certificate carries in clear (its last 8 bytes) is
  outside its signature: it must equal the signed CAR, or the chain fails.
* A G2 signature RecordArray whose noOfRecords is wrong, with the next
  section right after its one signature, is a structure note: the count comes
  from the grid (Annex 1C §2.150 sets it to 1), nothing is "truncated".

Synthetic changes to the committed C01 samples only.
"""
import pytest

from app.engine import TachoParser
from core.utils.report_format import VERDICT_VERIFIED, integrity_verdict
from tests.unit.real_data import c01_path, c01_trust_dir


def _parse(code, change=None, roots=True):
    path = c01_path(code)
    if path is None:
        pytest.skip("C01 samples not available")
    with open(path, "rb") as handle:
        data = bytearray(handle.read())
    if change:
        change(data)
    return TachoParser.from_bytes(bytes(data), name="s.ddd",
                                  trust_dir=c01_trust_dir(path) if roots else None).parse()


def _marked(result):
    return result["ef_signature_verification"].get("unsigned_by_specification") or []


def _flip(offset):
    def change(data):
        data[offset] ^= 0x01
    return change


# ── B1: the files no signature covers ───────────────────────────────────────

def test_a_g2_card_lists_what_no_signature_covers():
    result = _parse("C01-G2-C1")
    assert result["metadata"]["integrity_check"] == "Verified"
    marked = _marked(result)
    assert {(e["file"], e["dtype"]) for e in marked} == {
        ("EF_ICC", "0x00"), ("EF_ICC", "0x02"), ("EF_IC", "0x00"), ("EF_IC", "0x02"),
        ("EF_Card_Download", "0x00"), ("EF_Card_Download", "0x02"),
        ("EF_Link_Certificate", "0x02")}
    shown = {e["file"]: e["shown_as"] for e in marked}
    assert shown == {"EF_ICC": ["card_chip"], "EF_IC": ["card_icc"],
                     "EF_Card_Download": ["card_downloads"],
                     "EF_Link_Certificate": ["certificates"]}
    offsets = {e["offset"] for occ in result["raw_tags"].values() for e in occ}
    assert all(e["offset"] in offsets for e in marked)


def test_a_relayed_card_gives_file_offsets():
    marked = _marked(_parse("C01-G1-C1"))           # stored behind 76 06
    assert [(e["file"], e["offset"]) for e in marked] == [
        ("EF_ICC", "0x00000002"), ("EF_IC", "0x00000020")]


def test_a_changed_chip_byte_stays_verified_and_marked():
    result = _parse("C01-G1-C1", _flip(2 + 5 + 3))  # inside EF_ICC
    assert integrity_verdict(result) == VERDICT_VERIFIED
    assert any(e["file"] == "EF_ICC" for e in _marked(result))


def test_the_link_certificate_is_checked_and_not_used():
    link = lambda result: next(e["certificate_check"] for e in _marked(result)  # noqa: E731
                               if e["file"] == "EF_Link_Certificate")
    good = link(_parse("C01-G2-C1"))
    assert good["status"] == "verified" and good["used_in_chain"] is False
    assert link(_parse("C01-G2-C1", roots=False))["status"] == "issuer_not_trusted"
    changed = _parse("C01-G2-C1", _flip(0x6A29 + 5 + 68))  # inside its signed body
    assert link(changed)["status"] == "failed"
    # not part of the chain: the card's own verdict does not change
    assert changed["metadata"]["integrity_check"] == "Verified"


# ── B1: the CAR in clear of a generation-1 certificate ──────────────────────

@pytest.mark.parametrize("code, record, label", [
    ("C01-G2-C1", 0x186, "MSCA"), ("C01-G2-C1", 0xBF, "card"),
    ("C01-G1-C1", 0x6054, "MSCA"), ("C01-G1-C1", 0x5F8D, "card"),
])
def test_a_changed_car_in_clear_breaks_the_chain(code, record, label):
    clear = record + 5 + 186 + 2                    # a byte of the trailing CAR
    result = _parse(code, _flip(clear))
    assert integrity_verdict(result) != VERDICT_VERIFIED
    problems = " ".join(result.get("certificate_chain_problems") or [])
    assert f"the {label} certificate's CAR in clear" in problems, problems


def test_the_clear_car_rule():
    from core.crypto.chain_rules import g1_clear_car_problem
    content = b"\x01" + b"CAR-SGND" + bytes(155)
    assert g1_clear_car_problem(bytes(186) + b"CAR-SGND", content, "MSCA") is None
    assert "MSCA" in g1_clear_car_problem(bytes(186) + b"CAR-CLR!", content, "MSCA")
    assert g1_clear_car_problem(bytes(150), content, "MSCA") is None   # no clear CAR


# ── B2: the signature array's count ────────────────────────────────────────

@pytest.mark.parametrize("offset", [30491, 101101])
@pytest.mark.parametrize("count", [0x06, 0x40, 0x4E])   # noOfRecords 0x0601..0x4E01
def test_a_wrong_signature_count_is_a_structure_note(offset, count):
    def change(data):
        data[offset] = count
    result = _parse("C01-G2-V1", change)
    assert result["metadata"]["integrity_check"] == "Verified (VU Chain)"
    assert result["_vu_walk_complete"] is True
    notes = result["metadata"].get("vu_integrity") or []
    assert [n["status"] for n in notes] == ["signature_array_count"], notes
    assert notes[0]["present_records"] == 1 and notes[0]["missing_bytes"] == 0
    assert result == _same_as_original_except(result)


def _same_as_original_except(result):
    """The decoded data equal the untouched file's (only the note differs)."""
    original = _parse("C01-G2-V1")
    for key in ("activities", "events", "faults", "places", "vu_units",
                "signature_verification"):
        assert result.get(key) == original.get(key), key
    return result


def test_a_signature_array_cut_by_the_end_of_file_is_still_truncated():
    path = c01_path("C01-G2-V1")
    if path is None:
        pytest.skip("C01 samples not available")
    with open(path, "rb") as handle:
        data = handle.read()
    result = TachoParser.from_bytes(data[:-20], name="s.ddd",
                                    trust_dir=c01_trust_dir(path)).parse()
    statuses = {n["status"] for n in result["metadata"].get("vu_integrity") or []}
    assert "signature_array_count" not in statuses
    assert integrity_verdict(result) != VERDICT_VERIFIED
