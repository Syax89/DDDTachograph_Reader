"""B2 and B4: the profile of a generation-2 certificate and what a root is.

B2 (Annex 1C Appendix 11, CSM_136/137): a card or vehicle-unit certificate
carries the Certificate Profile Identifier ('00'), the issuer reference (CAR),
the holder authorisation (CHA), the holder reference (CHR) and both dates. One
that lacks any is reported and never read as verified, and never as corrupt:
the signatures are not shown to be wrong.

B4: a CVC root or link certificate in the trust store must state the European
root CA role, a root must verify under its own key, and its validity must cover
the time the file was signed (never the machine's clock). A raw EC point or a
SubjectPublicKeyInfo carries none of these fields and registers as before. The
certificate the program ships is a real root and still registers.

Real ECDSA keys throughout; nothing is mocked.
"""
import datetime
import os

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from app.engine import TachoParser
from core.crypto import chain_rules
from core.crypto.chain_rules import cvc_profile_problems, root_problems
from core.crypto.signature import SignatureValidator
from core.crypto.vu_signature import parse_cvc, verify_vu_download
from core.utils.report_format import (
    VERDICT_CORRUPT, VERDICT_UNVERIFIED, VERDICT_VERIFIED, integrity_verdict)
from tests.unit import card_crypto as C
from tests.unit import vu_crypto as V
from tests.unit.card_crypto import (
    G2_AID, g2_cert_records, g2_core_payloads, parse_bytes, signed_pairs, tlv, trust_store)

ROOT, MSCA, CARD = b"EUROOT01", b"MSSCA001", b"EUOCARD1"
EXTENT = (1600000000, 2000000000)

#: Every element a profile makes mandatory, by the name the builder knows.
ELEMENTS = ("cpi", "car", "cha", "chr", "cefd", "cexd")


def _key():
    return ec.generate_private_key(ec.SECP256R1())


def cert(subject, signer, car, chr_, role=None, *, omit=(), cpi=b"\x00",
         extent=EXTENT):
    """A real CVC. *role* is the equipment type of the CHA; *omit* leaves out
    the named elements, *cpi* sets the profile identifier."""
    point = subject.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    public_key = tlv(b"\x7f\x49", tlv(b"\x06", bytes.fromhex(C.P256_OID)) + tlv(b"\x86", point))
    body = b""
    if "cpi" not in omit:
        body += tlv(b"\x5f\x29", cpi)
    if "car" not in omit:
        body += tlv(b"\x42", car)
    if "cha" not in omit and role is not None:
        body += tlv(b"\x5f\x4c", G2_AID + bytes([role]))
    body += public_key
    if "chr" not in omit:
        body += tlv(b"\x5f\x20", chr_)
    if "cefd" not in omit:
        body += tlv(b"\x5f\x25", extent[0].to_bytes(4, "big"))
    if "cexd" not in omit:
        body += tlv(b"\x5f\x24", extent[1].to_bytes(4, "big"))
    body_tlv = tlv(b"\x7f\x4e", body)
    return tlv(b"\x7f\x21", body_tlv + tlv(b"\x5f\x37", V.ecdsa_rs(signer, body_tlv)))


def chain(*, card_omit=(), msca_omit=(), card_cpi=b"\x00", msca_cpi=b"\x00"):
    root_key, msca_key, card_key = _key(), _key(), _key()
    return {
        "card_key": card_key, "msca_key": msca_key, "erca_key": root_key,
        "erca_cert": cert(root_key, root_key, ROOT, ROOT, 13),
        "msca_cert": cert(msca_key, root_key, ROOT, MSCA, 14, omit=msca_omit, cpi=msca_cpi),
        "card_cert": cert(card_key, msca_key, MSCA, CARD, 17, omit=card_omit, cpi=card_cpi),
    }


def parse_card(ids, root=None):
    data = (g2_cert_records(ids["card_cert"], ids["msca_cert"])
            + signed_pairs(g2_core_payloads(), ids["card_key"], 2))
    with trust_store(g2_erca_cert=root or ids["erca_cert"]) as certs_dir:
        return parse_bytes(data, certs_dir)


# ── B2: the profile of a card chain ──────────────────────────────────────────

def test_a_conforming_chain_is_still_verified():
    _parser, result = parse_card(chain())
    assert result["metadata"]["integrity_check"] == "Verified"
    assert integrity_verdict(result) == VERDICT_VERIFIED
    assert "certificate_profile_problems" not in result


@pytest.mark.parametrize("element", ["cpi", "cha", "chr", "cefd", "cexd"])
@pytest.mark.parametrize("which", ["card", "msca"])
def test_a_certificate_missing_a_mandatory_element_is_not_verified(which, element):
    omit = {f"{which}_omit": (element,)}
    ids = chain(**omit)
    _parser, result = parse_card(ids)

    assert result["metadata"]["integrity_check"].startswith("Unverified (certificate profile")
    assert result["certificate_profile_problems"]
    assert which.upper() in result["certificate_profile_problems"][0].upper()
    verdict = integrity_verdict(result)
    assert verdict == VERDICT_UNVERIFIED
    assert verdict != VERDICT_CORRUPT
    # The signatures are what they are: none is called wrong.
    assert result["ef_signature_verification"]["failed"] == 0


@pytest.mark.parametrize("which", ["card", "msca"])
@pytest.mark.parametrize("cpi", [b"\x01", b"\xff", b"\x00\x00"])
def test_another_profile_identifier_is_not_the_profile(which, cpi):
    ids = chain(**{f"{which}_cpi": cpi})
    _parser, result = parse_card(ids)
    assert result["metadata"]["integrity_check"].startswith("Unverified (certificate profile")
    assert "profile identifier" in " ".join(result["certificate_profile_problems"])
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


def test_a_card_certificate_without_its_issuer_reference_is_not_verified():
    """Without its CAR the card certificate names no issuer, and the issuer
    check has nothing to compare: it is the profile that catches it."""
    ids = chain(card_omit=("car",))
    _parser, result = parse_card(ids)
    assert not result["metadata"]["integrity_check"].startswith("Verified")
    assert any("issuer reference" in p for p in result["certificate_profile_problems"])
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


def test_the_validator_reports_the_profile_problems_without_changing_its_result():
    ids = chain(card_omit=("cpi",))
    with trust_store(g2_erca_cert=ids["erca_cert"]) as certs_dir:
        validator = SignatureValidator(certs_dir=certs_dir)
        status, key = validator.validate_tacho_chain(ids["card_cert"], ids["msca_cert"])
        assert status is True and key is not None
        assert validator.last_chain_profile_problems == [
            "the card certificate has no profile identifier (CPI)"]
        # The next chain starts clean.
        other = chain()
        status, _key_ = validator.validate_tacho_chain(other["card_cert"], other["msca_cert"])
        assert validator.last_chain_profile_problems == []


def test_the_profile_helper_names_each_lack():
    full = parse_cvc(cert(_key(), _key(), ROOT, CARD, 17))
    assert cvc_profile_problems(full, "card") == []
    for element, text in (("cpi", "profile identifier"), ("car", "issuer reference"),
                          ("cha", "holder authorisation"), ("chr", "holder reference"),
                          ("cefd", "effective date"), ("cexd", "expiry date")):
        parsed = parse_cvc(cert(_key(), _key(), ROOT, CARD, 17, omit=(element,)))
        problems = cvc_profile_problems(parsed, "card")
        assert len(problems) == 1 and text in problems[0], (element, problems)
    assert cvc_profile_problems(None, "x")  # nothing to read is nothing conforming


# ── B2: a vehicle-unit download ──────────────────────────────────────────────

def vu_download(*, vu_omit=(), msca_omit=()):
    identity = V.g2_vu_identity()
    erca, msca, vu = identity["erca_key"], identity["msca_key"], identity["vu_key"]
    identity["msca_cert"] = cert(msca, erca, V.ROOT_CHR, V.MSCA_CHR, 14, omit=msca_omit)
    identity["vu_cert"] = cert(vu, msca, V.MSCA_CHR, V.VU_CHR, 19, omit=vu_omit)
    return identity, V.g2_vu_download(identity)


def parse_vu(identity, data, tmp_path):
    trust_dir = V.write_test_roots(identity, str(tmp_path / "roots"))
    return TachoParser.from_bytes(data, name="x.ddd", trust_dir=trust_dir).parse()


def test_a_conforming_vu_download_is_still_verified(tmp_path):
    identity, data = vu_download()
    result = parse_vu(identity, data, tmp_path)
    assert integrity_verdict(result) == VERDICT_VERIFIED
    assert "certificate_profile_problems" not in result["signature_verification"]


@pytest.mark.parametrize("element", ["cpi", "cha", "chr", "cefd", "cexd"])
@pytest.mark.parametrize("which", ["vu", "msca"])
def test_a_vu_certificate_missing_a_mandatory_element_is_not_verified(
        tmp_path, which, element):
    identity, data = vu_download(**{f"{which}_omit": (element,)})
    result = parse_vu(identity, data, tmp_path)
    sv = result["signature_verification"]

    assert sv["certificate_profile_problems"]
    assert integrity_verdict(result) == VERDICT_UNVERIFIED
    assert result["metadata"]["integrity_check"].startswith("Unverified (certificate profile")
    # The signature results are untouched.
    assert sv["msca_to_vu"] is True and sv["all_treps_valid"] is True
    assert result["certificate_profile_problems"] == sv["certificate_profile_problems"]


# ── B4: what a root is ───────────────────────────────────────────────────────

def validator_with(*files, tmp_path):
    folder = tmp_path / "roots"
    folder.mkdir(exist_ok=True)
    for index, raw in enumerate(files):
        name = f"root_{index}.bin"
        if isinstance(raw, tuple):  # (file name, content)
            name, raw = raw
        (folder / name).write_bytes(raw)
    return SignatureValidator(certs_dir=str(folder))


def test_a_conforming_root_registers(tmp_path):
    key = _key()
    validator = validator_with(cert(key, key, ROOT, ROOT, 13), tmp_path=tmp_path)
    assert ROOT.hex() in validator._g2_erca_keys()
    assert validator.root_problems == {}


def test_a_root_not_signed_by_its_own_key_is_not_trusted(tmp_path):
    key, other = _key(), _key()
    validator = validator_with(cert(key, other, ROOT, ROOT, 13), tmp_path=tmp_path)
    assert ROOT.hex() not in validator._g2_erca_keys()
    assert "own key" in validator.root_problems[ROOT.hex()]


@pytest.mark.parametrize("role", [14, 17, 6, 0])
def test_a_root_stating_another_role_is_not_trusted(tmp_path, role):
    key = _key()
    validator = validator_with(cert(key, key, ROOT, ROOT, role), tmp_path=tmp_path)
    assert ROOT.hex() not in validator._g2_erca_keys()
    assert "not the European root CA" in validator.root_problems[ROOT.hex()]


@pytest.mark.parametrize("omit", [("cha",), ("cpi",), ("cefd",), ("cexd",)])
def test_a_root_without_a_mandatory_element_is_not_trusted(tmp_path, omit):
    key = _key()
    validator = validator_with(cert(key, key, ROOT, ROOT, 13, omit=omit), tmp_path=tmp_path)
    assert ROOT.hex() not in validator._g2_erca_keys()
    assert ROOT.hex() in validator.root_problems


def test_the_trust_store_problems_are_reported_by_the_parser(tmp_path):
    identity, data = vu_download()
    other = _key()
    identity["erca_cert"] = cert(identity["erca_key"], other, V.ROOT_CHR, V.ROOT_CHR, 13)
    result = parse_vu(identity, data, tmp_path)
    assert V.ROOT_CHR.hex() in result["trust_store_problems"]
    assert integrity_verdict(result) != VERDICT_VERIFIED


def at(year, month=1, day=1):
    return datetime.datetime(year, month, day, tzinfo=datetime.timezone.utc)


def stamp(moment):
    return int(moment.timestamp())


def test_a_root_is_judged_at_the_time_of_the_file_not_today(tmp_path):
    """Expired by the machine's clock, valid when the file was signed: trusted."""
    key = _key()
    old = (stamp(at(2010)), stamp(at(2012)))
    validator = validator_with(cert(key, key, ROOT, ROOT, 13, extent=old), tmp_path=tmp_path)

    assert ROOT.hex() in validator._g2_erca_keys(at(2011))
    assert ROOT.hex() not in validator._g2_erca_keys(at(2013))
    assert "past its expiry date" in validator.root_problems[ROOT.hex()]
    assert ROOT.hex() not in validator._g2_erca_keys(at(2009))
    assert "not yet valid" in validator.root_problems[ROOT.hex()]


def test_a_file_without_a_date_never_loses_a_root_to_expiry(tmp_path):
    """No date in the file: only a root that starts in the future is refused."""
    key = _key()
    old = (stamp(at(2010)), stamp(at(2012)))
    validator = validator_with(cert(key, key, ROOT, ROOT, 13, extent=old), tmp_path=tmp_path)
    assert ROOT.hex() in validator._g2_erca_keys()
    assert ROOT.hex() in validator._g2_erca_keys(None)

    future = (stamp(at(2100)), stamp(at(2105)))
    other = _key()
    validator = validator_with(cert(other, other, ROOT, ROOT, 13, extent=future),
                               tmp_path=tmp_path)
    assert ROOT.hex() not in validator._g2_erca_keys()


def test_a_chain_still_anchors_at_a_time_inside_its_roots_validity(tmp_path):
    root_key, msca_key, card_key = _key(), _key(), _key()
    root_extent = (stamp(at(2010)), stamp(at(2012)))
    wide = (stamp(at(2000)), stamp(at(2030)))
    root = cert(root_key, root_key, ROOT, ROOT, 13, extent=root_extent)
    msca = cert(msca_key, root_key, ROOT, MSCA, 14, extent=wide)
    card = cert(card_key, msca_key, MSCA, CARD, 17, extent=wide)
    validator = validator_with(root, tmp_path=tmp_path)

    status, key = validator._validate_g2_cvc_chain(card, msca, at(2011))
    assert status is True and key is not None
    status, key = validator._validate_g2_cvc_chain(card, msca, at(2020))
    assert status is not True and key is None


def test_a_link_certificate_must_state_the_root_role_too(tmp_path):
    first, second = _key(), _key()
    root = cert(first, first, ROOT, ROOT, 13)
    good = cert(second, first, ROOT, b"EUROOT02", 13)
    validator = validator_with(root, good, tmp_path=tmp_path)
    assert b"EUROOT02".hex() in validator._g2_erca_keys()

    bad = cert(second, first, ROOT, b"EUROOT02", 14)
    validator = validator_with(root, bad, tmp_path=tmp_path)
    assert b"EUROOT02".hex() not in validator._g2_erca_keys()
    assert "not the European root CA" in validator.root_problems[b"EUROOT02".hex()]


def test_raw_points_and_spki_keys_register_as_before(tmp_path):
    raw_key, spki_key = _key(), _key()
    raw = raw_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    spki = spki_key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    validator = validator_with(raw, ("spki.der", spki), tmp_path=tmp_path)
    keys = validator._g2_erca_keys(at(2011))
    assert len(keys) == 2 and all(chain_rules.ERCA_ROLE and ":" in car for car in keys)
    assert validator.root_problems == {}


def test_the_root_the_program_ships_is_a_root_and_still_registers():
    certs = os.path.join(os.path.dirname(__file__), "..", "..", "certs")
    validator = SignatureValidator(certs_dir=certs)
    keys = validator._g2_erca_keys(at(2022))
    assert any(not car.count(":") for car in keys), keys
    assert validator.root_problems == {}
    shipped = [v for v in validator.root_certificates.values()
               if isinstance(v, (bytes, bytearray)) and v[:2] == b"\x7f\x21"]
    for raw in shipped:
        assert root_problems(parse_cvc(raw)) == []


def test_the_helper_for_a_root_names_a_role_that_is_not_the_root():
    parsed = parse_cvc(cert(_key(), _key(), ROOT, ROOT, 14))
    assert root_problems(parsed) == [
        "the root certificate is for Member State CA, not the European root CA"]


# ── what stays as it was ─────────────────────────────────────────────────────

def test_the_download_report_is_unchanged_for_a_conforming_chain(tmp_path):
    identity, data = vu_download()
    trust_dir = V.write_test_roots(identity, str(tmp_path / "roots"))
    keys = SignatureValidator(certs_dir=trust_dir)._g2_erca_keys()
    report = verify_vu_download(data, erca_keys=keys)
    assert report["msca_to_vu"] and report["root_anchored"] and report["all_treps_valid"]
    assert "certificate_profile_problems" not in report


# ── B4: what the program says about the roots it left out ────────────────────

def test_a_card_file_reports_the_roots_left_out(tmp_path):
    ids = chain()
    other = _key()
    bad_root = cert(ids["erca_key"], other, ROOT, ROOT, 13)
    _parser, result = parse_card(ids, root=bad_root)
    assert ROOT.hex() in result["trust_store_problems"]
    assert not result["metadata"]["integrity_check"].startswith("Verified")


def test_a_root_without_its_issuer_reference_is_listed(tmp_path):
    key = _key()
    validator = validator_with(cert(key, key, ROOT, ROOT, 13, omit=("car",)), tmp_path=tmp_path)
    assert validator._g2_erca_keys() == {}
    assert "issuer reference" in validator.root_problems[ROOT.hex()]


def test_a_link_that_does_not_verify_or_has_no_issuer_is_listed(tmp_path):
    first, second, stranger = _key(), _key(), _key()
    root = cert(first, first, ROOT, ROOT, 13)
    forged = cert(second, stranger, ROOT, b"EUROOT02", 13)
    orphan = cert(second, stranger, b"NOSUCHCA", b"EUROOT03", 13)
    validator = validator_with(root, forged, orphan, tmp_path=tmp_path)
    keys = validator._g2_erca_keys()
    assert ROOT.hex() in keys and b"EUROOT02".hex() not in keys
    assert "not signed by the root it names" in validator.root_problems[b"EUROOT02".hex()]
    assert "no trusted issuer" in validator.root_problems[b"EUROOT03".hex()]


def test_a_profile_finding_does_not_hide_a_broken_chain_in_the_reason():
    from app.integrity_findings import technical_reason
    ids = chain(card_omit=("cpi",))
    _parser, result = parse_card(ids)
    assert technical_reason(result).startswith("a certificate of the chain lacks")
    result["metadata"]["integrity_check"] = "Invalid Certificate Chain (the card certificate ...)"
    assert technical_reason(result) == "Certificate chain invalid"
