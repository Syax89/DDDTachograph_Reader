"""Synthetic signer for vehicle-unit downloads (C01, path B).

Builds a test chain of trust and signs, or re-signs, a whole VU download with
it, exactly as the verifiers read it:

* **Generation 1** (Annex 1B Appendix 11): RSA-1024 ERCA → MSCA → VU, 194-byte
  certificates (ISO/IEC 9796-2); every TREP message carries a 128-byte
  RSASSA-PKCS1-v1_5 SHA-1 signature of its body. TREP 01 starts with the MSCA
  and VU certificates, which the signature does not cover; TREP 11h/14h and a
  card image relayed in the transfer (TREP 06) are not signed.
* **Generation 2 / 2.2** (Annex 1C Appendix 11): CVC ERCA → MSCA → VU on any
  curve the verifier accepts. Every section ends with one SignatureRecordArray
  (0x08) holding the raw ``r||s`` ECDSA signature of the section from the byte
  after ``0x76 TREP`` to the signature array's header, without the leading
  certificate arrays (0x04, 0x0F); the hash follows the VU key's curve.

The chain is synthetic and its root is not an ERCA key: a download signed here
reads "Verified" only when the parser is given the test root
(``TachoParser(..., trust_dir=...)``), and with the program's ``certs/`` it
reads as a chain with no trusted root. Never present a re-signed download as a
real, verified one.

Command line (writes the signed file and the folder holding the test root)::

    python -m tests.unit.vu_crypto IN.ddd OUT.ddd ROOTS_DIR [--curve P-256]

Synthetic identities only, no personal data.
"""
import argparse
import os
import sys

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils

from tests.unit.card_crypto import CPI, _rsa_g1_cert, tlv, write_g1_trust

#: Curves the generation-2 verifier accepts (core.crypto.vu_signature._CURVES),
#: with their OID and the hash that goes with them.
CURVES = {
    "P-256": (ec.SECP256R1, "2a8648ce3d030107", hashes.SHA256),
    "P-384": (ec.SECP384R1, "2b81040022", hashes.SHA384),
    "P-521": (ec.SECP521R1, "2b81040023", hashes.SHA512),
    "brainpoolP256r1": (ec.BrainpoolP256R1, "2b2403030208010107", hashes.SHA256),
    "brainpoolP384r1": (ec.BrainpoolP384R1, "2b240303020801010b", hashes.SHA384),
    "brainpoolP512r1": (ec.BrainpoolP512R1, "2b240303020801010d", hashes.SHA512),
}

#: Certificate validity (TimeReal): 13/09/2020 to 18/05/2033.
VALID_FROM, VALID_TO = 1600000000, 2000000000

#: CHA of each generation-2 role: tachograph application ID + EquipmentType.
CHA = {"erca": bytes.fromhex("FF534D524454") + b"\x0d",
       "msca": bytes.fromhex("FF534D524454") + b"\x0e",
       # The download is signed with the VU signing certificate: 19,
       # "Vehicle Unit (Sign)" (Appendix 1, 2.67); 6 is Mutual Authentication.
       "vu": bytes.fromhex("FF534D524454") + b"\x13"}

#: Generation-1 CHA of a vehicle unit (Annex 1B): ".TACHO" application ID + 6.
G1_VU_CHA = bytes.fromhex("FF544143484F") + b"\x06"

ROOT_CHR = b"TSTROOT1"
MSCA_CHR = b"TSTMSCA1"
VU_CHR = b"TSTVU001"

_CERT_ARRAYS = (0x04, 0x0F)
_SIGNATURE_ARRAY = 0x08


def _curve_name(key):
    for name, (curve, _oid, _hash) in CURVES.items():
        if isinstance(key.curve, curve):
            return name
    raise ValueError(f"curve {key.curve.name} is not accepted by the verifier")


def ecdsa_rs(key, message):
    """Raw ``r||s`` ECDSA signature by *key*, hashed as its curve requires."""
    _curve, _oid, hash_cls = CURVES[_curve_name(key)]
    r, s = utils.decode_dss_signature(key.sign(message, ec.ECDSA(hash_cls())))
    size = (key.curve.key_size + 7) // 8
    return r.to_bytes(size, "big") + s.to_bytes(size, "big")


def cvc(subject_key, signer_key, car, chr_, cha=None):
    """A CVC certificate (0x7F21) of *subject_key*, signed by *signer_key*.

    *cha* is the Certificate Holder Authorisation (tachograph application ID
    and equipment type, see :data:`CHA`); ``None`` leaves it out.

    The body starts with the Certificate Profile Identifier (``5F 29``, one
    byte, ``00`` for profile version 1), which Annex 1C Appendix 11 requires
    in every certificate (CSM_136, Table 4; CSM_137). The other elements
    follow in the order of Table 4 as well.
    """
    _curve, oid, _hash = CURVES[_curve_name(subject_key)]
    point = subject_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    public_key = tlv(b"\x7f\x49", tlv(b"\x06", bytes.fromhex(oid)) + tlv(b"\x86", point))
    # Table 4 order: CPI, CAR, CHA, PK, CHR, CEfD, CExD.
    body = (CPI + tlv(b"\x42", car) + (tlv(b"\x5f\x4c", cha) if cha is not None else b"")
            + public_key + tlv(b"\x5f\x20", chr_)
            + tlv(b"\x5f\x25", VALID_FROM.to_bytes(4, "big"))
            + tlv(b"\x5f\x24", VALID_TO.to_bytes(4, "big")))
    body_tlv = _long_tlv(b"\x7f\x4e", body)
    return _long_tlv(b"\x7f\x21", body_tlv + tlv(b"\x5f\x37", ecdsa_rs(signer_key, body_tlv)))


def _long_tlv(tag, value):
    """A BER-TLV with a one- or two-byte long-form length when needed."""
    if len(value) < 128:
        return tlv(tag, value)
    if len(value) < 256:
        return bytes(tag) + b"\x81" + bytes([len(value)]) + value
    return bytes(tag) + b"\x82" + len(value).to_bytes(2, "big") + value


# ── identities ───────────────────────────────────────────────────────────────

def g2_vu_identity(curve="P-256"):
    """A generation-2 test chain: ERCA (self-signed) → MSCA → VU on *curve*."""
    curve_cls = CURVES[curve][0]
    erca = ec.generate_private_key(curve_cls())
    msca = ec.generate_private_key(curve_cls())
    vu = ec.generate_private_key(curve_cls())
    return {
        "generation": 2,
        "erca_key": erca, "msca_key": msca, "vu_key": vu,
        "erca_cert": cvc(erca, erca, ROOT_CHR, ROOT_CHR, CHA["erca"]),
        "msca_cert": cvc(msca, erca, ROOT_CHR, MSCA_CHR, CHA["msca"]),
        "vu_cert": cvc(vu, msca, MSCA_CHR, VU_CHR, CHA["vu"]),
    }


def g1_vu_identity():
    """A generation-1 test chain: RSA-1024 ERCA → MSCA → VU, 194-byte certificates."""
    erca = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    msca = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    while True:
        vu = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        vu_cert = _rsa_g1_cert(vu, msca, b"MSCA0001", b"VU000001", cha=G1_VU_CHA)
        # A leading 0x30/0x7F would read as a generation-2 encoding marker.
        if vu_cert[0] not in (0x30, 0x7F):
            break
    return {
        "generation": 1,
        "erca_key": erca, "msca_key": msca, "vu_key": vu,
        "msca_cert": _rsa_g1_cert(msca, erca, b"ROOT0001", b"MSCA0001"),
        "vu_cert": vu_cert,
    }


def write_test_roots(identity, roots_dir):
    """Write the identity's root into *roots_dir*, a trust store for ``trust_dir``."""
    os.makedirs(roots_dir, exist_ok=True)
    if identity["generation"] == 1:
        write_g1_trust(roots_dir, identity["erca_key"])
    else:
        with open(os.path.join(roots_dir, "test_erca_root.bin"), "wb") as handle:
            handle.write(identity["erca_cert"])
    return roots_dir


# ── generation 2 / 2.2 ───────────────────────────────────────────────────────

def _record_array(record_type, record_size, records):
    return (bytes([record_type]) + record_size.to_bytes(2, "big")
            + len(records).to_bytes(2, "big") + b"".join(records))


def sign_g2_vu(data, identity, *, replace_certificates=True):
    """Sign (or re-sign) every section of a generation-2 VU download.

    The MSCA and VU certificate arrays are replaced with the identity's
    certificates (their record size follows the new certificate), and every
    section's SignatureRecordArray gets a new signature; a section without one
    gets it appended. Bytes outside the sections (a TREP 00 interface version,
    a relayed card image) are copied unchanged.
    """
    from core.parser.vu_dispatcher import iter_vu_sections
    data = bytes(data)
    sections = [sec for sec in iter_vu_sections(data) if sec["records"]]
    certificates = {0x04: identity["msca_cert"], 0x0F: identity["vu_cert"]}
    out = bytearray()
    cursor = 0
    for index, sec in enumerate(sections):
        marker = sec["marker"]
        region_end = (sections[index + 1]["marker"] if index + 1 < len(sections)
                      else len(data))
        out += data[cursor:marker]
        body = bytearray(data[marker:marker + 2])
        previous = marker + 2
        signature_at = None
        signed_from = None
        leading_certificates = True
        for (pos, record_type, _size, _count, end) in sec["records"]:
            body += data[previous:pos]
            previous = end
            if record_type == _SIGNATURE_ARRAY:
                signature_at = len(body)
                continue
            if leading_certificates and record_type not in _CERT_ARRAYS:
                leading_certificates = False
                signed_from = len(body)
            if replace_certificates and record_type in certificates:
                cert = certificates[record_type]
                body += _record_array(record_type, len(cert), [cert])
            else:
                body += data[pos:end]
        if signed_from is None:
            signed_from = len(body)
        tail = bytes(data[previous:region_end])
        if signature_at is None:
            signature_at = len(body)
        signed = bytes(body[signed_from:signature_at])
        signature = ecdsa_rs(identity["vu_key"], signed)
        out += (body[:signature_at] + _record_array(_SIGNATURE_ARRAY, len(signature), [signature])
                + body[signature_at:] + tail)
        cursor = region_end
    out += data[cursor:]
    return bytes(out)


def g2_vu_download(identity, trep_overview=0x21, sections=()):
    """A small signed generation-2 download: an Overview with the certificates
    and the given further sections (``(trep, [record arrays])``)."""
    from tests.unit import vu_synthetic as S
    import struct
    overview = S.section(
        trep_overview,
        _record_array(0x04, len(identity["msca_cert"]), [identity["msca_cert"]]),
        _record_array(0x0F, len(identity["vu_cert"]), [identity["vu_cert"]]),
        S.record_array(0x0A, 17, [S.VIN.encode("ascii")]),
        S.record_array(0x24, 15, [bytes([0x1A]) + S.coded_string(S.PLATE, code_page=1, length=14)]),
        S.record_array(0x03, 4, [struct.pack(">I", S.BASE_TIME)]),
        S.record_array(0x13, 8, [struct.pack(">II", S.BASE_TIME - 86400, S.BASE_TIME)]),
        S.record_array(0x02, 1, [bytes([S.SLOTS_DRIVER_AND_COMPANY])]),
        S.record_array(0x14, 4, [struct.pack(">I", S.BASE_TIME)]),
        S.record_array(0x10, 0, []),
        S.record_array(0x11, 0, []),
        S.signature_record(),
    )
    rest = b"".join(S.section(trep, *arrays, S.signature_record()) for trep, arrays in sections)
    return sign_g2_vu(overview + rest, identity)


# ── generation 1 ─────────────────────────────────────────────────────────────

_G1_CERTIFICATES = 194 + 194


def sign_g1_vu(data, identity, *, replace_certificates=True):
    """Sign (or re-sign) every TREP message of a generation-1 VU download.

    Each signed message must already end with its 128-byte signature block (a
    placeholder is enough); a message without one is left unsigned, as the
    verifier would report it. TREP 01's MSCA and VU certificates are replaced
    with the identity's first.
    """
    from core.parser.g1_walker import iter_g1_vu_messages
    out = bytearray(data)
    for message in iter_g1_vu_messages(bytes(data)):
        if message["trep"] in (0x11, 0x14) or message.get("card_region"):
            continue
        start, body_end = message["body_start"], message["body_end"]
        if message["trep"] == 0x01:
            if replace_certificates:
                out[start:start + _G1_CERTIFICATES] = (identity["msca_cert"]
                                                       + identity["vu_cert"])
            start += _G1_CERTIFICATES
        if message["sig_len"] != 128:
            continue
        signature = identity["vu_key"].sign(bytes(out[start:body_end]),
                                            padding.PKCS1v15(), hashes.SHA1())
        out[body_end:body_end + 128] = signature
    return bytes(out)


def g1_overview_body(identity):
    """A TREP 01 Overview body (493 bytes): certificates, VIN, plate, times,
    no company locks and no controls."""
    import struct
    from tests.unit import vu_synthetic as S
    body = (identity["msca_cert"] + identity["vu_cert"]
            + S.VIN.encode("ascii")
            + bytes([0x1A]) + bytes([0x01]) + S.PLATE.encode("ascii").ljust(13, b" ")
            + struct.pack(">I", S.BASE_TIME)
            + struct.pack(">II", S.BASE_TIME - 86400, S.BASE_TIME)
            + bytes([S.SLOTS_DRIVER_AND_COMPANY])
            + bytes(58)
            + b"\x00\x00")
    assert len(body) == 493, len(body)
    return body


def g1_vu_download(identity, speed_blocks=2):
    """A small signed generation-1 download: Overview and Detailed Speed."""
    import struct
    from tests.unit import vu_synthetic as S
    speed = struct.pack(">H", speed_blocks) + b"".join(
        struct.pack(">I", S.BASE_TIME - 3600 + 60 * i) + bytes([50] * 60)
        for i in range(speed_blocks))
    data = (b"\x76\x01" + g1_overview_body(identity) + bytes(128)
            + b"\x76\x04" + speed + bytes(128))
    return sign_g1_vu(data, identity)


# ── command line ─────────────────────────────────────────────────────────────

def resign(data, *, curve="P-256"):
    """Re-sign a whole VU download with a new test chain: ``(data, identity)``."""
    if data[:1] != b"\x76":
        raise ValueError("not a vehicle-unit download (no 0x76 at offset 0)")
    if data[1:2] in (b"\x21", b"\x22", b"\x23", b"\x24", b"\x25",
                     b"\x31", b"\x32", b"\x33", b"\x35", b"\x00"):
        identity = g2_vu_identity(curve)
        return sign_g2_vu(data, identity), identity
    identity = g1_vu_identity()
    return sign_g1_vu(data, identity), identity


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("source")
    parser.add_argument("target")
    parser.add_argument("roots_dir")
    parser.add_argument("--curve", default="P-256", choices=sorted(CURVES))
    args = parser.parse_args(argv)
    with open(args.source, "rb") as handle:
        signed, identity = resign(handle.read(), curve=args.curve)
    with open(args.target, "wb") as handle:
        handle.write(signed)
    write_test_roots(identity, args.roots_dir)
    print(f"signed: {args.target} ({len(signed)} bytes), generation "
          f"{identity['generation']}; test root in {args.roots_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
