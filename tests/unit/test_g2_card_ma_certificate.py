"""The CardMA certificate of a generation-2 card (issue #140).

FID C100h is the 194-byte RSA card certificate in the generation-1 DF (type
byte 00) and the CardMA certificate, a CVC of variable length, in the
generation-2 DF (type byte 02). The second one used to be checked against the
194-byte size, dropped, and counted as bytes outside the signed EFs. It is
accounted for only when the card's trusted CA issued it.
"""
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from core.crypto.ef_signature import card_signature_coverage
from core.registry.registry import DecoderRegistry
from tests.unit.card_crypto import (
    cvc,
    cvc_pad,
    der_certificate,
    g2_cert_records,
    g2_core_payloads,
    parse_bytes,
    signed_pairs,
    stap,
    trust_store,
    trusted_root_and_msca,
    v2_payloads,
)

AID = bytes.fromhex("FF534D524454")
MSCA_CHR = b"MSSCA001"


@pytest.fixture(scope="module")
def card():
    return trusted_root_and_msca()


def _key():
    return ec.generate_private_key(ec.SECP256R1())


def _ma(identity):
    """A genuine CardMA of 205 bytes, the length reported in issue #140."""
    cert = cvc_pad(_key(), identity["msca_key"], MSCA_CHR, b"CARDMA01", pad=15)
    assert len(cert) == 205
    return cert


def _parse(card, records, root=None):
    erca_cert, identity = card
    payloads = g2_core_payloads(v2=True)
    payloads.update(v2_payloads())
    data = (records + g2_cert_records(identity["card_cert"], identity["msca_cert"])
            + signed_pairs(payloads, identity["card_key"], 2))
    with trust_store(g2_erca_cert=root or erca_cert) as certs_dir:
        return parse_bytes(data, certs_dir)


def test_genuine_card_ma_is_decoded_and_the_card_verifies(card):
    ma = _ma(card[1])
    parser, result = _parse(card, stap(0xC100, 0x02, ma))

    assert not result["metadata"].get("decoder_validation_warnings")
    assert [c.get("format") for c in result["certificates"]] == ["CVC"] * 3
    assert result["raw_tags"]["C100_G2_CardMACertificate"][0]["generation"] == "G2"
    efv = result["ef_signature_verification"]
    assert efv["card_ma_certificate_check"]["status"] == "verified"
    assert "unsigned_bytes" not in efv
    assert result["metadata"]["integrity_check"] == "Verified"
    assert parser.card_cert_raw == card[1]["card_cert"]


def _forged(identity, case):
    if case == "other_signer":
        return cvc(_key(), _key(), MSCA_CHR, b"CARDMA01")
    if case == "other_issuer":
        return cvc(_key(), identity["msca_key"], b"MSSCA999", b"CARDMA01")
    if case == "signing_role":
        return cvc(_key(), identity["msca_key"], MSCA_CHR, b"CARDMA01", AID + b"\x11")
    if case == "der":
        return der_certificate(_key(), identity["msca_key"])
    return b"\x5a" * 205


@pytest.mark.parametrize("case, status", [
    ("other_signer", "failed"), ("other_issuer", "failed"),
    ("signing_role", "failed"), ("der", "not_decoded"), ("junk", "not_decoded"),
])
def test_card_ma_not_issued_by_the_card_ca_is_unsigned_data(card, case, status):
    _parser, result = _parse(card, stap(0xC100, 0x02, _forged(card[1], case)))

    check = result["ef_signature_verification"]["card_ma_certificate_check"]
    assert check["status"] == status
    assert result["metadata"]["integrity_check"] == "Unverified (Unsigned Data: 0xC100)"


def test_card_ma_stating_its_own_role_verifies(card):
    ma = cvc(_key(), card[1]["msca_key"], MSCA_CHR, b"CARDMA01", AID + b"\x01")
    _parser, result = _parse(card, stap(0xC100, 0x02, ma))
    assert result["metadata"]["integrity_check"] == "Verified"


def test_card_ma_under_an_untrusted_ca_is_not_verified(card):
    other_root, _identity = trusted_root_and_msca()
    _parser, result = _parse(card, stap(0xC100, 0x02, _ma(card[1])), root=other_root)

    check = result["ef_signature_verification"]["card_ma_certificate_check"]
    assert check["status"] == "issuer_not_trusted"
    assert not result["metadata"]["integrity_check"].startswith("Verified")


def test_a_second_card_ma_record_is_unsigned_data(card):
    record = stap(0xC100, 0x02, _ma(card[1]))
    _parser, result = _parse(card, record + record)
    assert result["metadata"]["integrity_check"] == "Unverified (Unsigned Data: 0xC100)"


def test_only_the_verified_bytes_are_accounted_for():
    record = {"tag": 0xC100, "dtype": 0x02, "offset": 0, "length": 205,
              "decoded": True, "digest": "a"}

    def unsigned(digest):
        return card_signature_coverage(
            [record], [], [], [], verified_card_ma_digest=digest)["unsigned_records"]

    assert unsigned("a") == []
    assert len(unsigned("b")) == len(unsigned(None)) == 1


def test_generation_1_keeps_its_name_and_size():
    decoder = DecoderRegistry.instance().get_decoder(0xC100, is_vu=False, dtype=0x00)
    assert (decoder.name, decoder.record_size) == ("G1_CardCertificate", 194)
