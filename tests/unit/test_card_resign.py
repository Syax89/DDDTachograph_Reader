"""card_crypto.resign_card: re-sign a whole synthetic card download (C01).

A dual-generation card signed with one set of keys is re-signed with test
chains: only certificate and signature records change, and the result reads
Verified with the new roots and never with ``certs/``. Synthetic data only.
"""
import struct

from app.engine import TachoParser
from core.utils.report_format import VERDICT_VERIFIED, integrity_verdict
from tests.unit import card_crypto as C


def _records(data):
    pos, out = 0, []
    while pos + 5 <= len(data):
        tag, dtype, length = struct.unpack(">HBH", data[pos:pos + 5])
        out.append((tag, dtype, data[pos + 5:pos + 5 + length]))
        pos += 5 + length
    return out


def _card():
    erca_cert, identity = C.trusted_root_and_msca()
    g1 = C.g1_identity()
    payloads = C.g2_core_payloads(v2=True)
    payloads.update(C.v2_payloads())
    return (C.g1_cert_records(g1["card_cert"], g1["msca_cert"])
            + C.g2_cert_records(identity["card_cert"], identity["msca_cert"])
            + C.signed_pairs(C.g1_core_payloads(), g1["card_key"], 1)
            + C.signed_pairs(payloads, identity["card_key"], 2))


def test_only_certificates_and_signatures_change():
    original = _card()
    signed, _identity = C.resign_card(original)
    before, after = _records(original), _records(signed)
    assert [(t, d) for t, d, _ in before] == [(t, d) for t, d, _ in after]
    for (tag, dtype, old), (_t, _d, new) in zip(before, after, strict=True):
        if tag in (0xC100, 0xC101, 0xC108, 0xC109) or dtype in (0x01, 0x03):
            continue
        assert old == new, hex(tag)


def test_a_re_signed_card_verifies_only_with_its_test_roots(tmp_path):
    for prefix in (b"", b"\x76\x06"):
        signed, identity = C.resign_card(prefix + _card())
        assert signed.startswith(prefix)
        roots = C.write_card_test_roots(identity, str(tmp_path / f"roots{len(prefix)}"))
        result = TachoParser.from_bytes(signed, name="c.ddd", trust_dir=roots).parse()
        assert result["metadata"]["integrity_check"] == "Verified"
        assert integrity_verdict(result) == VERDICT_VERIFIED
        public = TachoParser.from_bytes(signed, name="c.ddd").parse()
        assert integrity_verdict(public) != VERDICT_VERIFIED
