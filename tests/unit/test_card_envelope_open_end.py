"""A VU-relayed card (``76 06``) cut short or with bytes after it takes the card route.

Audit 2026-12-07, M1. The C01 G1 card is itself relayed by a VU: cut at any
point, or followed by bytes, it must report what the same image without the
two header bytes reports (the cut record and its reason, the bytes outside
the signed EFs, the file partial), never the VU-stream verdict "Incomplete
Certificates" with the whole card as trailing bytes. Synthetic cuts of the
committed C01 samples only.
"""
import re

import pytest

from app.engine import TachoParser
from tests.unit.real_data import c01_path, c01_trust_dir


def _parse(data, roots):
    return TachoParser.from_bytes(data, name="card.ddd", trust_dir=roots).parse()


def _bare(code):
    path = c01_path(code)
    if path is None:
        pytest.skip("C01 samples not available")
    with open(path, "rb") as handle:
        raw = handle.read()
    return (raw[2:] if raw[:2] == b"\x76\x06" else raw), c01_trust_dir(path)


def _moved(text):
    if not isinstance(text, str):
        return text
    return re.sub(r"offset 0x([0-9A-F]{8})",
                  lambda m: f"offset 0x{int(m.group(1), 16) + 2:08X}", text)


def _summary(result):
    meta = result["metadata"]
    return {
        "integrity_check": meta["integrity_check"],
        "is_partial": result.get("is_partial"),
        "partial_reason": result.get("partial_reason"),
        "coverage_pct": meta.get("coverage_pct"),
        "days": len(result.get("activities") or []),
        "events": len(result.get("events") or []),
        "ef": (result.get("ef_signature_verification") or {}).get("summary"),
        "findings": [(f.get("code"), f.get("message")) for f in
                     result.get("integrity_findings") or []],
    }


def _moved_summary(result):
    out = _summary(result)
    out["integrity_check"] = _moved(out["integrity_check"])
    out["partial_reason"] = _moved(out["partial_reason"])
    out["findings"] = [(c, _moved(m)) for c, m in out["findings"]]
    return out


@pytest.mark.parametrize("code", ["C01-G1-C1", "C01-G2-C1"])
def test_every_cut_and_tail_reads_as_the_plain_card(code):
    card, roots = _bare(code)
    cases = [card[:n] for n in range(7, len(card), 1531)]
    cases += [card + bytes(5), card + b"\xab" * 50]
    for data in cases:
        plain, wrapped = _parse(data, roots), _parse(b"\x76\x06" + data, roots)
        assert wrapped["metadata"]["envelope"]["bytes"] == 2, len(data)
        assert "vu_integrity" not in wrapped["metadata"], len(data)
        assert _summary(wrapped) == _moved_summary(plain), len(data)


def test_the_audit_case_is_partial_with_the_reason():
    """C01-G1-C1 as stored (with 76 06), cut at 5000 bytes."""
    card, roots = _bare("C01-G1-C1")
    result = _parse((b"\x76\x06" + card)[:5000], roots)
    assert result["is_partial"] is True
    cut = result["metadata"]["truncated_record"]
    assert cut["tag"] == "0x0504"
    assert result["partial_reason"].startswith("The download is cut short inside record 0x0504")
    assert f"at offset {cut['offset']}" in result["partial_reason"]
    assert "download cut short in record 0x0504" in result["metadata"]["integrity_check"]
    assert "Verified" not in result["metadata"]["integrity_check"]
    assert result["metadata"]["coverage_pct"] < 100    # not the VU walk's 100 %


def test_bytes_after_a_relayed_card_are_outside_the_signed_efs():
    card, roots = _bare("C01-G1-C1")
    plain = _parse(card + b"\xab" * 50, roots)
    wrapped = _parse(b"\x76\x06" + card + b"\xab" * 50, roots)
    assert "outside signed EFs" in plain["metadata"]["integrity_check"]
    assert wrapped["metadata"]["integrity_check"] == plain["metadata"]["integrity_check"]
    assert wrapped["metadata"]["envelope"]["bytes"] == 2


def test_the_origin_note_of_an_open_card_does_not_say_valid():
    card, roots = _bare("C01-G1-C1")
    for data in ((b"\x76\x06" + card)[:5000], b"\x76\x06" + card + b"\xab" * 50):
        note = _parse(data, roots)["metadata"]["origin_note"]
        assert "valid" not in note, note
        assert "cut short or followed by other bytes" in note
    whole = _parse(b"\x76\x06" + card, roots)["metadata"]["origin_note"]
    assert whole.endswith("valid selective download")
