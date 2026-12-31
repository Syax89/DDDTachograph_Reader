"""Shared synthetic-crypto fixtures for driver-card integrity tests.

Builders here generate **real** RSA (G1 ISO 9796-2 / PKCS#1 v1.5) and ECDSA
(G2 CVC) certificate chains and EF signatures. Nothing in the shipped crypto or
parser is mocked: a test that uses these helpers exercises the actual chain
validator and signature verifier. Synthetic roots are written into a temporary
trust store and injected via ``SignatureValidator(certs_dir=...)``.

Generic identities only — no personal data, no real cards.
"""
import contextlib
import datetime
import hashlib
import os
import struct
import tempfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils
from cryptography.x509.oid import NameOID

P256_OID = "2a8648ce3d030107"

#: Certificate Profile Identifier of a generation-2 CVC (Annex 1C Appendix 11,
#: Table 4 and CSM_137): tag ``5F 29``, one byte, ``00`` for profile version 1.
#: It is the first element of the certificate body.
CPI = b"\x5f\x29\x01\x00"


def tlv(tag, value):
    """Build a definite-length BER-TLV element (short or one-byte long form)."""
    if len(value) < 128:
        length = bytes([len(value)])
    else:
        length = b"\x81" + bytes([len(value)])
    return bytes(tag) + length + value


def default_cha(chr_):
    """The generation-2 CHA a test certificate of holder reference *chr_* states,
    by the naming the tests use: a ROOT is the European root CA (13), an MSCA
    or MSSCA a Member State CA (14), a CARD a driver card signing key (17), a VU
    a vehicle unit signing key (19). ``None`` for any other reference."""
    chr_ = bytes(chr_)
    for marker, role in ((b"ROOT", 13), (b"MSCA", 14), (b"MSSCA", 14),
                         (b"CARD", 17), (b"VU", 19)):
        if marker in chr_:
            return bytes.fromhex("FF534D524454") + bytes([role])
    return None


def cvc(private_key, signer_key, car, chr_, cha=None):
    """Build a real CVC (0x7F21) certificate signed by ``signer_key``.

    *cha* is the Certificate Holder Authorisation (``None`` leaves it out).
    The body starts with the Certificate Profile Identifier (:data:`CPI`) and
    follows the element order of Table 4 (Annex 1C Appendix 11, CSM_136).
    """
    point = private_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    public_key = tlv(b"\x06", bytes.fromhex(P256_OID)) + tlv(b"\x86", point)
    # Table 4 order: CPI, CAR, CHA, PK, CHR, CEfD, CExD.
    body = CPI + tlv(b"\x42", car)
    if cha is not None:
        body += tlv(b"\x5f\x4c", cha)
    body += tlv(b"\x7f\x49", public_key)
    body += tlv(b"\x5f\x20", chr_)
    body += tlv(b"\x5f\x25", (1600000000).to_bytes(4, "big"))
    body += tlv(b"\x5f\x24", (2000000000).to_bytes(4, "big"))
    body_tlv = tlv(b"\x7f\x4e", body)
    der = signer_key.sign(body_tlv, ec.ECDSA(hashes.SHA256()))
    r, s = utils.decode_dss_signature(der)
    signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return tlv(b"\x7f\x21", body_tlv + tlv(b"\x5f\x37", signature))


def cvc_pad(private_key, signer_key, car, chr_, pad=5):
    """A real, validly signed CVC whose body carries one extra ignored primitive
    TLV, so the certificate is exactly 194 bytes (the generation-1 length).

    Deliberately off-profile: no CPI and not in Table 4 order. With the CPI
    (4 bytes) and no filler the certificate is 193 bytes; 194 would need a
    1-byte filler, which no TLV can be (two bytes at least), and a non-minimal
    length would break CSM_135. The tests that use it (size gate, CardMA
    shapes) need the exact length, not the profile."""
    point = private_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    public_key = tlv(b"\x06", bytes.fromhex(P256_OID)) + tlv(b"\x86", point)
    body = tlv(b"\x42", car) + tlv(b"\x5f\x20", chr_)
    body += tlv(b"\x5f\x25", (1600000000).to_bytes(4, "big"))
    body += tlv(b"\x5f\x24", (2000000000).to_bytes(4, "big"))
    body += tlv(b"\x7f\x49", public_key) + tlv(b"\x53", b"\x00" * (pad - 2))
    body_tlv = tlv(b"\x7f\x4e", body)
    der = signer_key.sign(body_tlv, ec.ECDSA(hashes.SHA256()))
    r, s = utils.decode_dss_signature(der)
    return tlv(b"\x7f\x21", body_tlv + tlv(b"\x5f\x37", r.to_bytes(32, "big") + s.to_bytes(32, "big")))


def der_certificate(private_key, signer_key, common_name=b"DER-ENTITY"):
    """A real DER-encoded X.509 certificate signed by ``signer_key``.

    Its first byte is 0x30, the other unconstrained generation-2 encoding form
    (a CardMA certificate can be carried this way alongside the CVC form).
    """
    now = datetime.datetime(2024, 1, 1)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name.decode())])
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DER-ISSUER")])
    builder = (x509.CertificateBuilder()
               .subject_name(subject).issuer_name(issuer)
               .public_key(private_key.public_key())
               .serial_number(x509.random_serial_number())
               .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=3650)))
    return builder.sign(signer_key, hashes.SHA256()).public_bytes(serialization.Encoding.DER)


def ef_signature(card_key, data):
    """Raw r‖s ECDSA EF signature (what a G2 card stores)."""
    der = card_key.sign(data, ec.ECDSA(hashes.SHA256()))
    r, s = utils.decode_dss_signature(der)
    return r.to_bytes(32, "big") + s.to_bytes(32, "big")


def stap(tag, dtype, data):
    """A tachograph STAP record: tag(2) + dtype(1) + length(2) + payload."""
    return struct.pack(">HBH", tag, dtype, len(data)) + data


def new_cvc_identity(msca_signer, *, root_chr=b"EUROOT01"):
    """Return a Card←MSCA←``msca_signer`` CVC identity.

    ``msca_signer`` is the ERCA key that signs the MSCA (``None`` for a
    self-signed attacker MSCA). Certificate references are linked the correct
    way round: the CA's ``car`` is the root's ``chr`` and the CardSign's ``car``
    is the CA's ``chr``, with distinct holder identities.
    """
    card_key = ec.generate_private_key(ec.SECP256R1())
    msca_key = ec.generate_private_key(ec.SECP256R1())
    signer = msca_key if msca_signer is None else msca_signer
    msca_chr = b"MSSCA001"
    msca_car = msca_chr if msca_signer is None else root_chr
    # Every certificate states its role (CHA): the chain a real file has.
    msca_cert = cvc(msca_key, signer, msca_car, msca_chr, G2_AID + b"\x0e")
    card_cert = cvc(card_key, msca_key, msca_chr, b"EUOCARD1", G2_AID + b"\x11")
    return {
        "card_key": card_key,
        "msca_key": msca_key,
        "msca_cert": msca_cert,
        "card_cert": card_cert,
    }


def trusted_root_and_msca():
    """Real ERCA→MSCA→Card CVC chain rooted at a synthetic-but-genuine ERCA key."""
    erca_key = ec.generate_private_key(ec.SECP256R1())
    erca_cert = cvc(erca_key, erca_key, b"EUROOT01", b"EUROOT01", G2_AID + b"\x0d")
    identity = new_cvc_identity(erca_key)
    return erca_cert, identity


def _rsa_g1_cert(child, signer, car, chr_, eov=2000000000, cha=b"\x00" * 7):
    """A 194-byte G1 certificate: ISO 9796-2 recovered block + clear remainder.

    ``eov`` is the certificate's End Of Validity (TimeReal), the only date a
    generation-1 certificate states.
    """
    pub = child.public_key().public_numbers()
    assert len(cha) == 7
    content = b"\x01" + car + cha + struct.pack(">I", eov) + chr_
    content += pub.n.to_bytes(128, "big") + pub.e.to_bytes(8, "big")
    assert len(content) == 164
    block = b"\x6a" + content[:106] + hashlib.sha1(content).digest() + b"\xbc"
    private = signer.private_numbers()
    sn = pow(int.from_bytes(block, "big"), private.d, private.public_numbers.n)
    return sn.to_bytes(128, "big") + content[106:] + car


def g1_identity(eov=2000000000):
    """A real ERCA→MSCA→Card G1 RSA chain (ISO 9796-2, Annex 1B Appendix 11)."""
    erca = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    msca = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    msca_cert = _rsa_g1_cert(msca, erca, b"ROOT0001", b"MSCA0001", eov)
    while True:
        card_key = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        card_cert = _rsa_g1_cert(card_key, msca, b"MSCA0001", b"CARD0001", eov)
        # Avoid the unrelated encoding-marker G1/G2 ambiguity in the chain.
        if card_cert[0] not in (0x30, 0x7F):
            break
    return {"card_key": card_key, "card_cert": card_cert,
            "msca_cert": msca_cert, "erca_key": erca}


def g1_identity_with_ca_marker(marker, *, attempts=6000):
    """A real G1 chain whose MSCA (CA) certificate's leading byte is ``marker``.

    A generation-1 CA is an ISO 9796-2 RSA block, so its leading byte is
    unconstrained: roughly 2/256 of genuine CAs start with the 0x30/0x7F
    generation-2 encoding markers. The ERCA key is fixed and only the CA key is
    redrawn, so each attempt costs one RSA key generation. Raises rather than
    returning nothing, so a caller cannot silently skip the case.
    """
    erca = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    for _ in range(attempts):
        msca = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        msca_cert = _rsa_g1_cert(msca, erca, b"ROOT0001", b"MSCA0001")
        if msca_cert[0] != marker:
            continue
        while True:
            card_key = rsa.generate_private_key(public_exponent=65537, key_size=1024)
            card_cert = _rsa_g1_cert(card_key, msca, b"MSCA0001", b"CARD0001")
            if card_cert[0] not in (0x30, 0x7F):
                break
        return {"card_key": card_key, "card_cert": card_cert,
                "msca_cert": msca_cert, "erca_key": erca}
    raise AssertionError(f"no genuine G1 CA starting with 0x{marker:02X} in {attempts} draws")


def g1_identity_with_card_marker(marker, *, attempts=8000):
    """A real G1 chain whose *card* certificate's leading byte is ``marker``.

    The card certificate on the wire is ``sn(128) || remainder(58) || CAR(8)``,
    whose first byte is the first byte of the unconstrained RSA signature, so a
    genuine G1 card certificate can begin with the 0x30/0x7F generation-2
    encoding marker. The CA key is fixed and only the card key is redrawn.
    Raises rather than returning nothing, so a caller cannot silently skip it.
    """
    erca = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    msca = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    msca_cert = _rsa_g1_cert(msca, erca, b"ROOT0001", b"MSCA0001")
    for _ in range(attempts):
        card_key = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        card_cert = _rsa_g1_cert(card_key, msca, b"MSCA0001", b"CARD0001")
        if card_cert[0] == marker:
            return {"card_key": card_key, "card_cert": card_cert,
                    "msca_cert": msca_cert, "erca_key": erca}
    raise AssertionError(
        f"no genuine G1 card certificate starting with 0x{marker:02X} in {attempts} draws")


def write_g1_trust(certs_dir, erca_key):
    """Write the raw RSA ERCA modulus+exponent trust material (n(128)+e(8))."""
    public = erca_key.public_key().public_numbers()
    with open(os.path.join(certs_dir, "root.bin"), "wb") as handle:
        handle.write(public.n.to_bytes(128, "big") + public.e.to_bytes(8, "big"))


@contextlib.contextmanager
def trust_store(g2_erca_cert=None, g1_erca_key=None):
    """A temporary ERCA trust store holding a G2 CVC root and/or a G1 RSA root."""
    with tempfile.TemporaryDirectory() as certs_dir:
        if g2_erca_cert is not None:
            with open(os.path.join(certs_dir, "erca_root.bin"), "wb") as handle:
                handle.write(g2_erca_cert)
        if g1_erca_key is not None:
            write_g1_trust(certs_dir, g1_erca_key)
        yield certs_dir


def signed_pairs(payloads, key, gen):
    """Signed EF data+signature records for one generation (real crypto)."""
    data_dtype, sig_dtype = (0x00, 0x01) if gen == 1 else (0x02, 0x03)
    out = []
    for tag, payload in payloads.items():
        if gen == 1:
            signature = key.sign(payload, padding.PKCS1v15(), hashes.SHA1())
        else:
            signature = ef_signature(key, payload)
        out.append(stap(tag, data_dtype, payload))
        out.append(stap(tag, sig_dtype, signature))
    return b"".join(out)


def parse_bytes(data, certs_dir=None, validator=None):
    """Parse ``data`` as a file with an injected trust store."""
    from app.engine import TachoParser
    from core.crypto.signature import SignatureValidator

    tmp = tempfile.NamedTemporaryFile(suffix=".ddd", delete=False)
    try:
        tmp.write(data)
        tmp.close()
        parser = TachoParser(tmp.name)
        if validator is not None:
            parser.validator = validator
        else:
            parser.validator = SignatureValidator(certs_dir=certs_dir)
        return parser, parser.parse()
    finally:
        os.unlink(tmp.name)


# ── Minimal-but-conforming EF payloads for the mandatory download sets ───────

def _gnss_place_auth(ts):
    coord = lambda v: int(v).to_bytes(3, "big", signed=True)
    return struct.pack(">I", ts) + bytes([7]) + coord(45041) + coord(9125) + bytes([1])


_TS = 1700000000


def application_identification(gen, card_type=0x01, v2=False):
    """A signed Application_Identification payload with an explicit card type.

    ``gen`` is 1 or 2. The first byte is ``typeOfTachographCardId`` (1 = driver,
    2 = workshop, 3 = control, 4 = company).
    """
    if gen == 1:
        return bytes([card_type]) + b"\x01\x00" + bytes(7)  # 10 bytes
    version = b"\x01\x01" if v2 else b"\x01\x00"
    return bytes([card_type]) + version + bytes(14)  # 17 bytes


def non_driver_envelope(gen, card_type):
    """The DDP_035 universal minimum for a non-driver card: 0501 + 0520."""
    return {
        0x0501: application_identification(gen, card_type),
        0x0520: bytes(143),  # Identification
    }


def g1_core_payloads(card_type=0x01):
    """The nine mandatory G1 driver-card EFs (DDP_035), each ≥ its min length."""
    return {
        0x0501: application_identification(1, card_type),
        0x0502: bytes(48),   # Events_Data
        0x0503: bytes(24),   # Faults_Data
        0x0504: bytes(range(20)),  # Driver_Activity_Data
        0x0505: bytes(31),   # Vehicles_Used
        0x0506: bytes(10),   # Places
        0x0508: bytes(46),   # Control_Activity_Data
        0x0520: bytes(143),  # Identification
        0x0522: bytes(10),   # Specific_Conditions
    }


def g2_core_payloads(card_type=0x01, v2=False):
    """The G2 mandatory set: the G1 core plus VehicleUnits_Used / GNSS_Places."""
    payloads = dict(g1_core_payloads(card_type))
    payloads[0x0501] = application_identification(2, card_type, v2=v2)
    payloads[0x0523] = bytes(12)  # VehicleUnits_Used
    payloads[0x0524] = bytes(20)  # GNSS_Places
    return payloads


def v2_payloads():
    """The V2-only generation-2 EFs (0525-0530)."""
    return {
        0x0525: struct.pack(">HHHHH", 8, 1, 1, 1, 0),  # Application_Identification_V2
        0x0526: b"\x00\x00" + struct.pack(">IB", _TS, 1),
        0x0527: b"\x00\x00" + struct.pack(">IB", _TS, 1),
        0x0528: b"\x00\x00" + bytes([0x1A, 0x0D]) + _gnss_place_auth(_TS) + (100).to_bytes(3, "big"),
        0x0529: b"\x00\x00" + struct.pack(">IB", _TS, 1) + _gnss_place_auth(_TS) + (100).to_bytes(3, "big"),
        0x0530: b"\x00\x00" + struct.pack(">IB", _TS, 1),
    }


def g1_cert_records(card_cert, msca_cert):
    return stap(0xC100, 0x00, card_cert) + stap(0xC108, 0x00, msca_cert)


def g2_cert_records(card_cert, msca_cert):
    return stap(0xC101, 0x02, card_cert) + stap(0xC108, 0x02, msca_cert)


# ── Re-signing a whole card file (C01 samples) ──────────────────────────────

#: CHA = tachograph application ID + EquipmentType (Appendix 1, 2.43/2.67).
G1_AID = bytes.fromhex("FF544143484F")
G2_AID = bytes.fromhex("FF534D524454")
#: Equipment type of a generation-2 CardSign certificate, by card type: the
#: driver and workshop cards have a signing role of their own (17, 18), the
#: other cards one certificate (CSM_141).
G2_SIGN_ROLE = {0x01: 17, 0x02: 18}


def _card_records(body):
    """``[(offset, tag, dtype, length)]`` of the card's STAP stream, and its end."""
    from core.parser.card_envelope import card_image_extent
    end, _count = card_image_extent(body)
    records, pos = [], 0
    while pos < end:
        tag, dtype, length = struct.unpack(">HBH", body[pos:pos + 5])
        records.append((pos, tag, dtype, length))
        pos += 5 + length
    return records, end


def _card_type(body, records, data_dtype):
    for pos, tag, dtype, length in records:
        if tag == 0x0501 and dtype == data_dtype and length:
            return body[pos + 5]
    return 0x01


def card_resign_identity(card_type_g1=0x01, card_type_g2=0x01):
    """Test chains for both generations of a card, with the roles they state."""
    while True:
        erca1 = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        msca1 = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        card1 = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        g1_card_cert = _rsa_g1_cert(card1, msca1, b"TSTMSCA1", b"TSTCARD1",
                                    cha=G1_AID + bytes([card_type_g1]))
        g1_msca_cert = _rsa_g1_cert(msca1, erca1, b"TSTROOT1", b"TSTMSCA1",
                                    cha=G1_AID + b"\x00")
        # A leading 0x30/0x7F would read as a generation-2 encoding marker.
        if g1_card_cert[0] not in (0x30, 0x7F) and g1_msca_cert[0] not in (0x30, 0x7F):
            break
    erca2, erca2_next = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
    msca2, sign2, ma2 = (ec.generate_private_key(ec.SECP256R1()) for _ in range(3))
    root, msca_chr = b"TSTROOT2", b"TSTMSCA2"
    return {
        "g1": {"erca_key": erca1, "card_key": card1,
               "card_cert": g1_card_cert, "msca_cert": g1_msca_cert},
        "g2": {
            "erca_cert": cvc(erca2, erca2, root, root, G2_AID + b"\x0d"),
            "link_cert": cvc(erca2_next, erca2, root, b"TSTROOT3", G2_AID + b"\x0d"),
            "msca_cert": cvc(msca2, erca2, root, msca_chr, G2_AID + b"\x0e"),
            "sign_cert": cvc(sign2, msca2, msca_chr, b"TSTSIGN1",
                             G2_AID + bytes([G2_SIGN_ROLE.get(card_type_g2, card_type_g2)])),
            "ma_cert": cvc(ma2, msca2, msca_chr, b"TSTMA001",
                           G2_AID + bytes([card_type_g2])),
            "card_key": sign2,
        },
    }


def resign_card(data):
    """Re-sign a whole driver-card download with test chains: ``(data, identity)``.

    The file may be a bare card image or the ``76 06`` envelope a VU writes
    around one (a trailer after the image is kept). Every certificate record
    is replaced by the test chain of its generation (G1: C100 card, C108
    MSCA; G2: C100 MA, C101 CardSign, C108 MSCA, C109 link) and every EF
    signature record (dtype 1 / 3) is recomputed over the data record before
    it. Nothing else changes.
    """
    data = bytes(data)
    prefix = data[:2] if data[:2] == b"\x76\x06" else b""
    body = data[len(prefix):]
    records, end = _card_records(body)
    if not records:
        raise ValueError("not a card STAP stream")
    identity = card_resign_identity(_card_type(body, records, 0x00),
                                    _card_type(body, records, 0x02))
    g1, g2 = identity["g1"], identity["g2"]
    certs = {(0xC100, 0x00): g1["card_cert"], (0xC108, 0x00): g1["msca_cert"],
             (0xC100, 0x02): g2["ma_cert"], (0xC101, 0x02): g2["sign_cert"],
             (0xC108, 0x02): g2["msca_cert"], (0xC109, 0x02): g2["link_cert"]}
    out = []
    previous = None  # (tag, dtype, payload) of the last data record
    for pos, tag, dtype, length in records:
        payload = body[pos + 5:pos + 5 + length]
        if (tag, dtype) in certs:
            payload = certs[(tag, dtype)]
        elif dtype in (0x01, 0x03) and previous and previous[:2] == (tag, dtype - 1):
            if dtype == 0x01:
                payload = g1["card_key"].sign(previous[2], padding.PKCS1v15(), hashes.SHA1())
            else:
                payload = ef_signature(g2["card_key"], previous[2])
        out.append(stap(tag, dtype, payload))
        previous = (tag, dtype, payload) if dtype in (0x00, 0x02) else None
    return prefix + b"".join(out) + body[end:], identity


def write_card_test_roots(identity, roots_dir):
    """Write the card's test roots (G1 RSA ERCA key, G2 ERCA CVC) to *roots_dir*."""
    os.makedirs(roots_dir, exist_ok=True)
    write_g1_trust(roots_dir, identity["g1"]["erca_key"])
    with open(os.path.join(roots_dir, "erca_root.bin"), "wb") as handle:
        handle.write(identity["g2"]["erca_cert"])
    return roots_dir
