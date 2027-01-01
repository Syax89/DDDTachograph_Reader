"""ERCA anchoring follows the MSCA's CAR.

The CAR of a certificate is the CHR of the key that signed it (Annex IC
Appendix 11, CSM_138). Anchoring an MSCA therefore works like this:

* the trust-store key registered under the MSCA's CAR (a root, or a link
  certificate's CHR) decides alone. If it does not verify the MSCA, the anchor
  fails and a warning says the trust store may hold a wrong key;
* only when no key carries that CAR are the keys without a real CAR (raw
  points, SPKI/X.509 keys, registered under a synthetic reference) tried;
* a key under a different real CAR is never tried.

The same rule holds for card chains (``SignatureValidator._validate_g2_cvc_chain``)
and VU downloads (``verify_vu_download``). Real ECDSA keys throughout; nothing
is mocked.
"""
import logging
import os
import tempfile

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from core.crypto.signature import SignatureValidator
from core.crypto.vu_signature import (
    anchor_msca, is_synthetic_car, parse_cvc, verify_vu_download)
from tests.unit.card_crypto import cvc, default_cha
from tests.unit.test_batch15_root_message import _raw_sig, _record
from tests.unit.test_erca_curves_and_links import _cvc, _key as _curve_key

ANCHOR_FAILED = "Partial — MSCA→Card verified (ERCA anchor FAILED)"
WRONG_KEY = "the trust store may hold a wrong key"
ROOT_A = b"EUROOT01"
ROOT_B = b"EUROOT09"


def _key():
    return ec.generate_private_key(ec.SECP256R1())


def _root(key, chr_):
    """A self-signed root CVC (CAR == CHR)."""
    return cvc(key, key, chr_, chr_, default_cha(b"ROOT"))


def _point(key):
    return key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _spki_der(key):
    return key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def _msca(root_key, car):
    """An MSCA key and certificate naming ``car``, signed by ``root_key``."""
    msca_key = _key()
    return msca_key, cvc(msca_key, root_key, car, b"MSCA0001", default_cha(b"MSCA"))


def _trust_store(files):
    """Load a SignatureValidator over a temporary trust store."""
    tmp = tempfile.TemporaryDirectory()
    for name, raw in files.items():
        with open(os.path.join(tmp.name, name), "wb") as handle:
            handle.write(raw)
    return tmp, SignatureValidator(certs_dir=tmp.name)


def _card_status(files, root_key, car):
    msca_key, msca = _msca(root_key, car)
    card = cvc(_key(), msca_key, b"MSCA0001", b"CARD0001", default_cha(b"CARD"))
    tmp, validator = _trust_store(files)
    with tmp:
        return validator._validate_g2_cvc_chain(card, msca)[0]


def _vu_report(files, root_key, car):
    msca_key, msca = _msca(root_key, car)
    vu_key = _key()
    vu = cvc(vu_key, msca_key, b"MSCA0001", b"VU000001", default_cha(b"VU"))
    data_record = _record(0x02, b"DOWNLOAD-DATA-RECORD-0123456789")
    data = (b"\x76\x21" + _record(0x04, msca) + _record(0x0F, vu) + data_record
            + _record(0x08, _raw_sig(vu_key, data_record)))
    tmp, validator = _trust_store(files)
    with tmp:
        keys = validator._g2_erca_keys()
    return verify_vu_download(data, erca_keys=keys)


# ── 1. the key under the MSCA's CAR verifies it ───────────────────────────

def test_card_chain_anchors_under_the_matching_car():
    root = _key()
    assert _card_status({"root.bin": _root(root, ROOT_A)}, root, ROOT_A) is True


def test_vu_download_anchors_under_the_matching_car():
    root = _key()
    report = _vu_report({"root.bin": _root(root, ROOT_A)}, root, ROOT_A)
    assert report["root_anchored"] is True
    assert "anchor_warning" not in report
    assert "root-anchored" in report["summary"]


def test_msca_under_a_link_certificate_anchors_under_the_link_chr():
    old, new = _curve_key("bp256"), _curve_key("bp384")
    root = _cvc(old, "bp256", old, "bp256", ROOT_A, ROOT_A)
    link = _cvc(new, "bp384", old, "bp256", ROOT_A, ROOT_B)
    msca_key = _curve_key("bp256")
    msca = _cvc(msca_key, "bp256", new, "bp384", ROOT_B, b"MSCA0001")
    card = _cvc(_curve_key("bp256"), "bp256", msca_key, "bp256", b"MSCA0001", b"CARD0001")
    tmp, validator = _trust_store({"root.bin": root, "link.bin": link})
    with tmp:
        assert validator._validate_g2_cvc_chain(card, msca)[0] is True


# ── 2. the key under the MSCA's CAR does not verify it ────────────────────

def test_card_chain_with_a_wrong_key_under_the_car_fails_with_a_warning(caplog):
    wrong, real = _key(), _key()
    files = {"wrong.bin": _root(wrong, ROOT_A),
             # The real signer is also trusted, as a raw point and under another
             # real CAR: neither may stand in for the key the MSCA names.
             "real_point.bin": _point(real),
             "real_root.bin": _root(real, ROOT_B)}
    with caplog.at_level(logging.WARNING):
        status = _card_status(files, real, ROOT_A)
    assert status == ANCHOR_FAILED
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(WRONG_KEY in text and ROOT_A.hex() in text for text in warnings), warnings


def test_vu_download_with_a_wrong_key_under_the_car_fails_with_a_warning(caplog):
    wrong, real = _key(), _key()
    files = {"wrong.bin": _root(wrong, ROOT_A), "real_point.bin": _point(real)}
    with caplog.at_level(logging.WARNING):
        report = _vu_report(files, real, ROOT_A)
    assert report["root_anchored"] is False
    assert WRONG_KEY in report["anchor_warning"]
    assert ROOT_A.hex() in report["anchor_warning"]
    assert "ERCA-2 anchor failed" in report["summary"]
    assert WRONG_KEY in report["summary"]
    assert any(WRONG_KEY in r.getMessage() for r in caplog.records)


# ── 3. no key carries the CAR: keys without a real CAR are searched ───────

@pytest.mark.parametrize("name, material", [
    ("root.bin", _point),        # raw uncompressed point
    ("root.der", _spki_der),     # DER SubjectPublicKeyInfo
])
def test_a_key_without_a_real_car_is_found_by_the_search(name, material):
    root = _key()
    other = _key()
    files = {"other.bin": _point(other), name: material(root)}
    assert _card_status(files, root, ROOT_A) is True
    assert _vu_report(files, root, ROOT_A)["root_anchored"] is True


def test_keys_without_a_real_car_carry_a_synthetic_reference():
    root = _key()
    tmp, validator = _trust_store({"point.bin": _point(root), "spki.der": _spki_der(_key()),
                                   "root.bin": _root(_key(), ROOT_A)})
    with tmp:
        keys = validator._g2_erca_keys()
    assert {ref for ref in keys if not is_synthetic_car(ref)} == {ROOT_A.hex()}
    assert sum(is_synthetic_car(ref) for ref in keys) >= 2


# ── 4. no trusted key signs the MSCA ──────────────────────────────────────

def test_no_trusted_key_signs_the_msca(caplog):
    signer = _key()
    files = {"point.bin": _point(_key()), "root.bin": _root(_key(), ROOT_B)}
    with caplog.at_level(logging.WARNING):
        assert _card_status(files, signer, ROOT_A) == ANCHOR_FAILED
        report = _vu_report(files, signer, ROOT_A)
    assert report["root_anchored"] is False
    assert "anchor_warning" not in report
    assert "(ERCA-2 anchor failed)" in report["summary"]
    assert not any(WRONG_KEY in r.getMessage() for r in caplog.records)


# ── 5. the signing root's CHR differs from the MSCA's CAR (CSM_138) ───────

def test_a_root_under_another_chr_is_never_tried():
    """The real signer is trusted, but under ROOT_B, while the MSCA names
    ROOT_A, which nothing in the trust store carries."""
    root = _key()
    files = {"root.bin": _root(root, ROOT_B)}
    assert _card_status(files, root, ROOT_A) == ANCHOR_FAILED
    report = _vu_report(files, root, ROOT_A)
    assert report["root_anchored"] is False
    assert "anchor_warning" not in report


# ── the decision function itself ───────────────────────────────────────────

def test_anchor_msca_tries_only_the_matching_car_or_synthetic_keys():
    root = _key()
    msca = parse_cvc(_msca(root, ROOT_A)[1])
    pub = (root.public_key(), hashes.SHA256)
    wrong = (_key().public_key(), hashes.SHA256)

    assert anchor_msca(msca, {ROOT_A.hex(): pub}) == (True, None)
    assert anchor_msca(msca, {"0123456789abcdef:secp256r1": pub}) == (True, None)
    assert anchor_msca(msca, {ROOT_B.hex(): pub}) == (False, None)
    anchored, warning = anchor_msca(
        msca, {ROOT_A.hex(): wrong, "0123456789abcdef:secp256r1": pub})
    assert anchored is False and WRONG_KEY in warning
    assert anchor_msca(msca, {}) == (False, None)


def test_is_synthetic_car():
    assert is_synthetic_car("0123456789abcdef:brainpoolP256r1")
    assert not is_synthetic_car(ROOT_A.hex())
    assert not is_synthetic_car(None)
    assert not is_synthetic_car(b"\x11" * 8)
