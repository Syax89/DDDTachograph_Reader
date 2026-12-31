"""The synthetic CVC certificates follow the certificate profile of Table 4.

Annex 1C Appendix 11 (Part B, Reg. (EU) 2016/799, unchanged by 2018/502,
2021/1228 and 2023/980): every generation-2 certificate follows the profile of
Table 4 (CSM_136), whose first element in the certificate body is the
Certificate Profile Identifier, tag ``5F 29``, one byte; version 1 is ``00``
(CSM_137). The test chains of the C01 samples and of the unit tests are built
by ``card_crypto.cvc`` and ``vu_crypto.cvc``; a strict reader rejects a
certificate without the field, so none of them may leave it out. Table 4 also
fixes the order of the body elements (CPI, CAR, CHA, PK, CHR, CEfD, CExD), as in
the real ERCA root; the synthetic ones follow it.

The reader itself looks fields up by tag, so it neither requires the field nor
reads it: real certificates (they all carry it) and these ones parse the same.
"""
import base64
import json
import pathlib
import re

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from core.crypto.vu_signature import _parse_tlvs, parse_cvc
from tests.unit import card_crypto, vu_crypto

ROOT = pathlib.Path(__file__).resolve().parents[2]
C01 = ROOT / "tests" / "c01"
CPI_ELEMENT = bytes.fromhex("5f290100")
#: Body elements in the order of Table 4: CPI, CAR, CHA, PK, CHR, CEfD, CExD.
TABLE_4_ORDER = [0x5F29, 0x42, 0x5F4C, 0x7F49, 0x5F20, 0x5F25, 0x5F24]


def _body_elements(cert):
    """The tags of the certificate body (0x7F4E) of a CVC, in order, with values."""
    outer = _parse_tlvs(bytes(cert))
    assert outer and outer[0]["tag"] == 0x7F21
    inner = _parse_tlvs(outer[0]["value"])
    body = next(e for e in inner if e["tag"] == 0x7F4E)
    return [(e["tag"], e["value"]) for e in _parse_tlvs(body["value"])]


def _cvcs_in(data):
    """Every complete CVC (0x7F21) whose tag sits in *data*, as its own bytes."""
    found = []
    for match in re.finditer(b"\x7f\x21", data):
        start = match.start()
        first = data[start + 2] if start + 2 < len(data) else 0
        size = (first & 0x7F) if first & 0x80 else 0
        header = 3 + size
        length = int.from_bytes(data[start + 3:start + 3 + size], "big") if size else first
        cert = data[start:start + header + length]
        elements = _parse_tlvs(cert)
        if not elements or len(cert) != header + length:
            continue
        inner = _parse_tlvs(elements[0]["value"])
        if inner and any(e["tag"] == 0x7F4E for e in inner):
            found.append(cert)
    return found


def _assert_cpi_first(cert):
    """The body starts with the CPI and follows Table 4 (CHA is optional)."""
    tags = _body_elements(cert)
    assert tags[0] == (0x5F29, b"\x00"), f"body starts with {tags[0]!r}, not the CPI"
    order = [t for t, _ in tags]
    assert order.count(0x5F29) == 1
    assert order == [t for t in TABLE_4_ORDER if t in order], \
        [hex(t) for t in order]
    assert set(order) >= set(TABLE_4_ORDER) - {0x5F4C}


def test_cvc_builders_put_the_cpi_first():
    key, signer = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
    for cert in (
        card_crypto.cvc(key, signer, b"TSTROOT1", b"TSTMSCA1"),
        card_crypto.cvc(key, signer, b"TSTROOT1", b"TSTMSCA1", card_crypto.G2_AID + b"\x0e"),
        vu_crypto.cvc(key, signer, b"TSTROOT1", b"TSTMSCA1"),
        vu_crypto.cvc(key, signer, b"TSTROOT1", b"TSTMSCA1", vu_crypto.CHA["msca"]),
    ):
        _assert_cpi_first(cert)
        assert CPI_ELEMENT in cert


@pytest.mark.parametrize("curve", sorted(vu_crypto.CURVES))
def test_every_vu_chain_certificate_carries_the_cpi(curve):
    identity = vu_crypto.g2_vu_identity(curve)
    for role in ("erca_cert", "msca_cert", "vu_cert"):
        _assert_cpi_first(identity[role])


def test_every_card_chain_certificate_carries_the_cpi():
    identity = card_crypto.card_resign_identity()["g2"]
    for role in ("erca_cert", "link_cert", "msca_cert", "sign_cert", "ma_cert"):
        _assert_cpi_first(identity[role])


def test_the_cpi_is_inside_the_signed_body():
    """The signature covers the body, so the CPI is signed with the rest."""
    key, signer = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
    parsed = parse_cvc(vu_crypto.cvc(key, signer, b"TSTROOT1", b"TSTMSCA1"))
    assert CPI_ELEMENT in parsed["body_tlv"]


def _g2_sample_roots():
    manifest = json.loads((C01 / "manifest.json").read_text())
    for sample in manifest["samples"]:
        if sample["generation"].startswith("G1"):
            continue
        yield sample["code"], sample


@pytest.mark.parametrize("code,sample", list(_g2_sample_roots()),
                         ids=[code for code, _ in _g2_sample_roots()])
def test_the_c01_sample_certificates_and_roots_carry_the_cpi(code, sample):
    """Every CVC inside a generation-2 sample, and its test root, has the CPI."""
    data = (C01 / sample["file"]).read_bytes()
    certs = _cvcs_in(data)
    assert certs, "the sample holds no CVC"
    for cert in certs:
        _assert_cpi_first(cert)
    roots = [(C01 / sample["roots"] / name) for name in sample["roots_files"]]
    cvc_roots = [p for p in roots if p.read_bytes()[:2] == b"\x7f\x21"]
    assert cvc_roots, "no generation-2 root among the test roots"
    for path in cvc_roots:
        _assert_cpi_first(path.read_bytes())


def test_the_real_erca_root_is_laid_out_the_same_way():
    """The shipped ERCA root (the real one) starts its body with ``5F 29 01 00``
    and lists its elements in the order of Table 4, as the synthetic ones do;
    the reader parses it."""
    pem = (ROOT / "certs" / "ERCA Gen2 (1) Root Certificate.pem").read_text()
    der = base64.b64decode(re.sub(r"-----[^-]+-----|\s", "", pem))
    _assert_cpi_first(der)
    parsed = parse_cvc(der)
    assert parsed is not None and parsed["car"] == parsed["chr"] != ""


def test_the_reader_does_not_depend_on_the_cpi():
    """Fields are read by tag: a body with the CPI cut out parses to the same
    reference, key and dates (what the reader needs), so no file is rejected
    for the field being there or not."""
    key, signer = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
    cert = vu_crypto.cvc(key, signer, b"TSTROOT1", b"TSTMSCA1", vu_crypto.CHA["msca"])
    parsed = parse_cvc(cert)
    outer = _parse_tlvs(cert)[0]["value"]
    inner = _parse_tlvs(outer)
    body = next(e for e in inner if e["tag"] == 0x7F4E)["value"]
    stripped_body = body.replace(CPI_ELEMENT, b"", 1)
    assert stripped_body != body
    stripped = vu_crypto.tlv(b"\x7f\x21", vu_crypto._long_tlv(b"\x7f\x4e", stripped_body)
                             + vu_crypto.tlv(b"\x5f\x37", parsed["signature"]))
    again = parse_cvc(stripped)
    for field in ("car", "chr", "cha", "curve_oid", "public_point",
                  "effective_date", "expiration_date"):
        assert again[field] == parsed[field]
