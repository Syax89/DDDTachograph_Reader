"""A TREP signature that cannot be checked says why.

``verify_vu_download`` reported a TREP whose signature could not be checked at
all (no usable VU public key, or a signature that is empty or of odd length)
exactly like a signature that was checked and did not match:
``signature_valid: False`` with no ``reason``. Consumers could not tell
"not checked" from "does not match". The entry now carries a ``reason``; the
verdict is unchanged (``signature_valid`` and ``all_treps_valid`` stay False).

Real ECDSA keys and CVCs (tests.unit.card_crypto); synthetic data only.
"""
import struct

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils

from core.crypto.vu_signature import (
    SIGNATURE_NOT_USABLE, VU_KEY_UNAVAILABLE, verify_vu_download)
from tests.unit.card_crypto import P256_OID, cvc, tlv


def _record(record_type, payload):
    return struct.pack(">BHH", record_type, len(payload), 1) + payload


def _raw_sig(private_key, message):
    r, s = utils.decode_dss_signature(private_key.sign(message, ec.ECDSA(hashes.SHA256())))
    return r.to_bytes(32, "big") + s.to_bytes(32, "big")


def _cvc_with_point(point, signer_key, car, chr_):
    """A CVC signed by ``signer_key`` whose public point is ``point`` as given."""
    public_key = tlv(b"\x06", bytes.fromhex(P256_OID)) + tlv(b"\x86", point)
    body = tlv(b"\x42", car) + tlv(b"\x5f\x20", chr_)
    body += tlv(b"\x5f\x25", (1600000000).to_bytes(4, "big"))
    body += tlv(b"\x5f\x24", (2000000000).to_bytes(4, "big"))
    body += tlv(b"\x7f\x49", public_key)
    body_tlv = tlv(b"\x7f\x4e", body)
    return tlv(b"\x7f\x21", body_tlv + tlv(b"\x5f\x37", _raw_sig(signer_key, body_tlv)))


def _download(vu_cert, signature):
    msca = _KEYS["msca"]
    msca_cvc = cvc(msca, msca, b"\x11" * 8, b"\x01" * 8)
    data_record = _record(0x02, b"DOWNLOAD-DATA-RECORD-0123456789")
    return (b"\x76\x21" + _record(0x04, msca_cvc) + _record(0x0F, vu_cert)
            + data_record + _record(0x08, signature(data_record)))


_KEYS = {"msca": ec.generate_private_key(ec.SECP256R1()),
         "vu": ec.generate_private_key(ec.SECP256R1())}


def _vu_cert():
    return cvc(_KEYS["vu"], _KEYS["msca"], b"\x01" * 8, b"\x02" * 8)


def _trep(report):
    assert len(report["treps"]) == 1, report["treps"]
    return report["treps"][0]


def test_checked_valid_signature_has_no_reason():
    report = verify_vu_download(_download(_vu_cert(), lambda m: _raw_sig(_KEYS["vu"], m)))
    assert _trep(report) == {"trep": "0x21", "section": "Overview", "signature_valid": True}
    assert report["all_treps_valid"] is True


def test_checked_mismatching_signature_has_no_reason():
    other = ec.generate_private_key(ec.SECP256R1())
    report = verify_vu_download(_download(_vu_cert(), lambda m: _raw_sig(other, m)))
    assert _trep(report) == {"trep": "0x21", "section": "Overview", "signature_valid": False}
    assert report["all_treps_valid"] is False


def test_unreadable_vu_key_is_reported_not_checked():
    # A point that is not on the curve: the VU certificate parses, but no
    # public key can be built from it.
    bad_point = b"\x04" + b"\x01" * 64
    vu_cert = _cvc_with_point(bad_point, _KEYS["msca"], b"\x01" * 8, b"\x02" * 8)
    report = verify_vu_download(_download(vu_cert, lambda m: _raw_sig(_KEYS["vu"], m)))

    assert report["available"] is True
    assert _trep(report) == {"trep": "0x21", "section": "Overview",
                             "signature_valid": False, "reason": VU_KEY_UNAVAILABLE}
    assert report["all_treps_valid"] is False
    assert VU_KEY_UNAVAILABLE == "VU public key not available"


@pytest.mark.parametrize("length", [63, 1, 65])
def test_odd_length_signature_is_reported_not_checked(length):
    signature = (_raw_sig(_KEYS["vu"], b"x") * 2)[:length]
    report = verify_vu_download(_download(_vu_cert(), lambda _m: signature))

    entry = _trep(report)
    assert entry["signature_valid"] is False
    assert entry["reason"] == SIGNATURE_NOT_USABLE
    assert report["all_treps_valid"] is False


def test_empty_signature_record_also_carries_a_reason():
    # A zero-size SignatureRecord is already reported upstream as missing;
    # either way the entry is never a bare False.
    report = verify_vu_download(_download(_vu_cert(), lambda _m: b""))

    entry = _trep(report)
    assert entry["signature_valid"] is False
    assert entry.get("reason") in ("signature record missing", SIGNATURE_NOT_USABLE)
    assert report["all_treps_valid"] is False


def test_valid_point_still_builds_a_key():
    # Control for the unreadable-key case: the same builder with a real point.
    point = _KEYS["vu"].public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    vu_cert = _cvc_with_point(point, _KEYS["msca"], b"\x01" * 8, b"\x02" * 8)
    report = verify_vu_download(_download(vu_cert, lambda m: _raw_sig(_KEYS["vu"], m)))
    assert _trep(report)["signature_valid"] is True
