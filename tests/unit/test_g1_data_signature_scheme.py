"""Generation-1 data signatures: PKCS#1 v1.5 with SHA-1 only (CSM_034, CSM_035).

Annex 1B Appendix 11 part A: "Data signature generation by the equipment
shall follow the signature scheme with appendix defined in reference [PKCS1]
with the SHA-1 hash function", and verification follows the same scheme.
ISO/IEC 9796-2 with message recovery is the scheme of the certificates
(CSM_018), not of the data. A card EF or a VU TREP signed in the 9796-2
layout, even with a consistent block made with the right key, must therefore
not read as verified. Synthetic keys and data only.
"""
import hashlib

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.engine import TachoParser
from core.crypto.signature import SignatureValidator
from core.utils.report_format import VERDICT_VERIFIED, integrity_verdict
from tests.unit import card_crypto as C
from tests.unit import vu_crypto


def iso9796_2_signature(key, data, header=0x6A):
    """A consistent ISO 9796-2 scheme-1 block over ``data``, signed with ``key``.

    ``header || M1(106) || SHA-1(data) || 0xBC``: M1 is the first 106 bytes of
    a long message, or a short one right-aligned (the layout the verifier
    accepted before this change).
    """
    m1 = data[:106] if len(data) >= 106 else bytes(106 - len(data)) + data
    block = bytes([header]) + m1 + hashlib.sha1(data).digest() + b"\xbc"
    private = key.private_numbers()
    n = private.public_numbers.n
    return pow(int.from_bytes(block, "big"), private.d, n).to_bytes(128, "big")


@pytest.fixture(scope="module")
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=1024)


# ── the verifier ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("size", [10, 105, 106, 300])
def test_pkcs1_v1_5_with_sha1_verifies(key, size):
    data = bytes(range(256)) * 2
    data = data[:size]
    signature = key.sign(data, padding.PKCS1v15(), hashes.SHA1())
    assert SignatureValidator().verify_g1_data_signature(key.public_key(), signature, data)


@pytest.mark.parametrize("header", [0x6A, 0x4A])
@pytest.mark.parametrize("size", [10, 105, 106, 300])
def test_a_consistent_iso_9796_2_data_signature_is_refused(key, header, size):
    data = (bytes(range(256)) * 2)[:size]
    signature = iso9796_2_signature(key, data, header)
    # The block really is consistent: the public operation gives it back.
    pub = key.public_key().public_numbers()
    recovered = pow(int.from_bytes(signature, "big"), pub.e, pub.n).to_bytes(128, "big")
    assert recovered[0] == header and recovered[-1] == 0xBC
    assert recovered[107:127] == hashlib.sha1(data).digest()
    assert not SignatureValidator().verify_g1_data_signature(key.public_key(), signature, data)


def test_pkcs1_v1_5_with_another_hash_is_refused(key):
    data = b"x" * 200
    signature = key.sign(data, padding.PKCS1v15(), hashes.SHA256())
    assert not SignatureValidator().verify_g1_data_signature(key.public_key(), signature, data)


# ── a generation-1 card ─────────────────────────────────────────────────────

def _g1_card(iso):
    """A generation-1 card whose EF signatures are PKCS#1 or ISO 9796-2."""
    g1 = C.g1_identity()
    records = [C.g1_cert_records(g1["card_cert"], g1["msca_cert"])]
    for tag, payload in C.g1_core_payloads().items():
        if iso:
            signature = iso9796_2_signature(g1["card_key"], payload)
        else:
            signature = g1["card_key"].sign(payload, padding.PKCS1v15(), hashes.SHA1())
        records += [C.stap(tag, 0x00, payload), C.stap(tag, 0x01, signature)]
    return b"".join(records), g1


@pytest.mark.parametrize("prefix", [b"", b"\x76\x06"], ids=["card", "76 06"])
def test_a_card_with_iso_9796_2_ef_signatures_is_not_verified(tmp_path, prefix):
    for iso in (False, True):
        data, g1 = _g1_card(iso)
        roots = tmp_path / f"roots-{iso}"
        roots.mkdir()
        C.write_g1_trust(str(roots), g1["erca_key"])
        result = TachoParser.from_bytes(prefix + data, name="c.ddd",
                                        trust_dir=str(roots)).parse()
        if not iso:
            assert integrity_verdict(result) == VERDICT_VERIFIED, \
                result["metadata"]["integrity_check"]
            continue
        assert integrity_verdict(result) != VERDICT_VERIFIED
        assert result["metadata"]["integrity_check"] == "Unverified (EF Signature Mismatch)"
        efs = result["ef_signature_verification"]["ef_results"]
        assert efs and all(e["gen"] == "G1" and e["status"] == "failed" for e in efs), efs


# ── a generation-1 VU ───────────────────────────────────────────────────────

def _iso_sign_g1_vu(data, identity):
    from core.parser.g1_walker import iter_g1_vu_messages
    out = bytearray(data)
    for message in iter_g1_vu_messages(bytes(data)):
        if message["trep"] in (0x11, 0x14) or message.get("card_region"):
            continue
        if message["sig_len"] != 128:
            continue
        start, end = message["body_start"], message["body_end"]
        if message["trep"] == 0x01:
            start += 2 * 194
        out[end:end + 128] = iso9796_2_signature(identity["vu_key"], bytes(out[start:end]))
    return bytes(out)


def test_a_vu_download_with_iso_9796_2_trep_signatures_is_not_verified(tmp_path):
    identity = vu_crypto.g1_vu_identity()
    data = vu_crypto.g1_vu_download(identity)
    trust_dir = vu_crypto.write_test_roots(identity, str(tmp_path / "roots"))
    good = TachoParser.from_bytes(data, name="v.ddd", trust_dir=trust_dir).parse()
    assert integrity_verdict(good) == VERDICT_VERIFIED

    iso = _iso_sign_g1_vu(data, identity)
    assert len(iso) == len(data) and iso != data
    result = TachoParser.from_bytes(iso, name="v.ddd", trust_dir=trust_dir).parse()
    treps = result["signature_verification"]["treps"]
    assert treps and [t["signature_valid"] for t in treps] == [False] * len(treps)
    assert result["metadata"]["integrity_check"] == "Invalid G1 VU TREP Signature"
    assert integrity_verdict(result) != VERDICT_VERIFIED


def test_the_c01_samples_are_pkcs1():
    """No signature of the C01 generation-1 samples relies on 9796-2."""
    from tests.unit.real_data import c01_files, c01_trust_dir
    seen = 0
    for path in c01_files():
        if "-G1-" not in path:
            continue
        with open(path, "rb") as handle:
            result = TachoParser.from_bytes(handle.read(), name="s.ddd",
                                            trust_dir=c01_trust_dir(path)).parse()
        assert integrity_verdict(result) == VERDICT_VERIFIED, path
        seen += 1
    if not seen:
        pytest.skip("C01 samples not available")
