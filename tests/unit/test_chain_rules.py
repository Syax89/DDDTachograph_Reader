"""Issuer reference, role and undated certificate dates at each link (F04).

* CAR of a certificate = CHR of the certificate that verifies it (CSM_138).
* CHA states the role the certificate is for (CSM_141, Appendix 1 2.43/2.67,
  Reg. (EU) 2016/799 as amended by 2018/502): the signing certificates the
  chains end in state 17/18 (driver/workshop card, sign), 3/4/5 (control,
  company, manufacturing card) or 19 (VU, sign) in generation 2, 1-5 or 6 in
  generation 1; an MSCA states 14 (generation 2) or 0 (generation 1).
* With no usable date in the file only a start of validity after today is
  judged.

A certificate of another role or issuer must break the chain even when its
signature verifies. Synthetic keys and certificates only.
"""
import datetime

import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from core.crypto import chain_rules
from core.crypto.chain_rules import (
    authority_problem, expected_roles, issuer_problem, judge_undated, role_problem,
    role_report, stated_role)
from core.crypto.signature import SignatureValidator
from core.crypto.vu_signature import cvc_temporal_status, parse_cvc, verify_vu_download
from tests.unit import card_crypto as C
from tests.unit import vu_crypto as V

G1_AID = bytes.fromhex("FF544143484F")
G2_AID = bytes.fromhex("FF534D524454")


def g2_cha(equipment):
    return G2_AID + bytes([equipment])


def g1_cha(equipment):
    return G1_AID + bytes([equipment])


# ── the rules ────────────────────────────────────────────────────────────────

def test_stated_role_reads_the_equipment_type_after_the_application_id():
    assert stated_role(g2_cha(6), 2) == 6
    assert stated_role(g2_cha(6).hex(), 2) == 6
    assert stated_role(g1_cha(1), 1) == 1
    # Another generation's application ID, a short value or none: no role.
    assert stated_role(g1_cha(6), 2) is None
    assert stated_role(G2_AID, 2) is None
    assert stated_role(None, 2) is None
    assert stated_role("zz", 2) is None


def test_the_bundled_erca_root_states_the_european_root_role():
    """Ground truth for the generation-2 constants: the real ERCA Gen2(1)."""
    import os
    root = os.path.join(os.path.dirname(__file__), "..", "..", "certs",
                        "ERCA Gen2 (1) Root Certificate.txt")
    with open(root, encoding="ascii") as handle:
        cert = bytes.fromhex(handle.read().split("\n")[0].replace(" ", ""))
    assert role_report(parse_cvc(cert)["cha"], 2) == "European root CA"


def test_role_and_issuer_problems_name_what_is_wrong():
    vu_sign = expected_roles("vu", 2)
    assert role_problem(g2_cha(19), 2, vu_sign, "VU") is None
    assert role_problem(None, 2, vu_sign, "VU") is None
    assert role_problem(g2_cha(17), 2, vu_sign, "VU") == \
        "the VU certificate is for a driver card (sign), not a vehicle unit (sign)"
    assert role_problem(g2_cha(19), 2, expected_roles("card", 2), "card") == (
        "the card certificate is for a vehicle unit (sign), not a driver card (sign) "
        "or workshop card (sign) or control card or company card or manufacturing card")
    assert issuer_problem(b"MSCA0001", b"MSCA0001", "VU", "MSCA") is None
    assert issuer_problem(b"", b"MSCA0001", "VU", "MSCA") is None
    assert issuer_problem(b"OTHER001", b"MSCA0001", "VU", "MSCA") == (
        "the VU certificate names issuer 4F54484552303031, not the MSCA "
        "certificate it was verified with (4D53434130303031)")


@pytest.mark.parametrize("entity, generation, purpose, accepted", [
    ("card", 2, "sign", {17, 18, 3, 4, 5}),
    ("card", 2, "ma", {1, 2, 3, 4, 5}),
    ("vu", 2, "sign", {19}),
    ("vu", 2, "ma", {6}),
    ("card", 1, "sign", {1, 2, 3, 4, 5}),
    ("vu", 1, "sign", {6}),
    ("msca", 2, "sign", {14}),
    ("msca", 1, "sign", {0}),
])
def test_each_certificate_accepts_exactly_its_roles(entity, generation, purpose, accepted):
    """Every equipment type 0..19 is accepted or refused as Note 2 of 2.67 says."""
    expected = expected_roles(entity, generation, purpose)
    cha = g2_cha if generation == 2 else g1_cha
    for equipment in range(20):
        problem = role_problem(cha(equipment), generation, expected, entity)
        assert (problem is None) == (equipment in accepted), (equipment, problem)


def test_an_authority_must_state_a_member_state_role():
    assert authority_problem(g2_cha(14), 2) is None
    assert authority_problem(None, 2) is None
    assert authority_problem(g2_cha(19), 2) == \
        "the MSCA certificate is for a vehicle unit (sign), not a Member State CA"
    assert authority_problem(g1_cha(0), 1) is None
    assert authority_problem(b"\x00" * 7, 1) is None  # no application ID: not stated
    for other in range(1, 20):
        assert authority_problem(g1_cha(other), 1).endswith("not a Member State")


# ── generation-2 vehicle unit ────────────────────────────────────────────────

def _g2_vu(**certs):
    identity = V.g2_vu_identity()
    if "vu" in certs:
        car, cha = certs["vu"]
        identity["vu_cert"] = V.cvc(identity["vu_key"], identity["msca_key"],
                                    car, V.VU_CHR, cha)
    if "msca" in certs:
        identity["msca_cert"] = V.cvc(identity["msca_key"], identity["erca_key"],
                                      V.ROOT_CHR, V.MSCA_CHR, certs["msca"])
    data = V.g2_vu_download(identity, sections=[])
    return identity, data


def _vu_report(identity, data, tmp_path):
    trust_dir = V.write_test_roots(identity, str(tmp_path / "roots"))
    keys = SignatureValidator(certs_dir=trust_dir)._g2_erca_keys()
    return verify_vu_download(data, erca_keys=keys), trust_dir


def test_a_correct_g2_vu_chain_reports_its_roles(tmp_path):
    identity, data = _g2_vu()
    report, _ = _vu_report(identity, data, tmp_path)
    assert report["msca_to_vu"] is True
    assert report["certificate_roles"] == {"msca": "Member State CA",
                                           "vu": "vehicle unit (sign)"}
    assert "chain_problems" not in report


@pytest.mark.parametrize("certs, reason", [
    ({"vu": (b"OTHERMS1", V.CHA["vu"])}, "the VU certificate names issuer"),
    ({"vu": (V.MSCA_CHR, g2_cha(17))}, "the VU certificate is for a driver card (sign)"),
    # The Mutual Authentication certificate does not sign downloads.
    ({"vu": (V.MSCA_CHR, g2_cha(6))}, "the VU certificate is for a vehicle unit, not"),
    ({"msca": g2_cha(19)}, "the MSCA certificate is for a vehicle unit (sign)"),
], ids=["car", "vu-card-sign-role", "vu-ma-role", "msca-role"])
def test_a_g2_vu_link_of_another_issuer_or_role_breaks(tmp_path, certs, reason):
    identity, data = _g2_vu(**certs)
    report, trust_dir = _vu_report(identity, data, tmp_path)
    assert report["msca_to_vu"] is False
    assert any(p.startswith(reason) for p in report["chain_problems"])
    assert reason in report["summary"]
    from app.engine import TachoParser
    from core.utils.report_format import VERDICT_VERIFIED, integrity_verdict
    result = TachoParser.from_bytes(data, name="x.ddd", trust_dir=trust_dir).parse()
    assert not str(result["metadata"]["integrity_check"]).startswith("Verified")
    assert integrity_verdict(result) != VERDICT_VERIFIED


# ── card chains ──────────────────────────────────────────────────────────────

def _g2_card(card_car=b"MSSCA001", card_cha=None, msca_cha=None):
    # Each certificate states its role (Table 4: the CHA is mandatory): a
    # Driver Card (Sign) at the end of the chain, issued by a Member State CA.
    card_cha = g2_cha(17) if card_cha is None else card_cha
    msca_cha = g2_cha(14) if msca_cha is None else msca_cha
    erca = ec.generate_private_key(ec.SECP256R1())
    msca = ec.generate_private_key(ec.SECP256R1())
    card = ec.generate_private_key(ec.SECP256R1())
    erca_cert = C.cvc(erca, erca, b"EUROOT01", b"EUROOT01", g2_cha(13))
    msca_cert = C.cvc(msca, erca, b"EUROOT01", b"MSSCA001", msca_cha)
    card_cert = C.cvc(card, msca, card_car, b"EUOCARD1", card_cha)
    return erca_cert, msca_cert, card_cert


@pytest.mark.parametrize("equipment, name", [
    (17, "driver card (sign)"), (18, "workshop card (sign)"), (3, "control card"),
    (4, "company card"), (5, "manufacturing card")])
def test_a_g2_cardsign_chain_with_a_signing_role_verifies(equipment, name):
    erca_cert, msca_cert, card_cert = _g2_card(card_cha=g2_cha(equipment),
                                               msca_cha=g2_cha(14))
    with C.trust_store(g2_erca_cert=erca_cert) as certs_dir:
        validator = SignatureValidator(certs_dir=certs_dir)
        status, key = validator.validate_tacho_chain(card_cert, msca_cert)
    assert status is True and key is not None
    assert validator.last_chain_roles == {"msca": "Member State CA", "card": name}
    assert validator.last_chain_problems == []


@pytest.mark.parametrize("kwargs, reason", [
    ({"card_car": b"OTHERMS1"}, "the card certificate names issuer"),
    ({"card_cha": g2_cha(19)}, "the card certificate is for a vehicle unit (sign)"),
    ({"card_cha": g2_cha(6)}, "the card certificate is for a vehicle unit, not"),
    # Mutual Authentication roles of a driver or workshop card do not sign.
    ({"card_cha": g2_cha(1)}, "the card certificate is for a driver card, not"),
    ({"card_cha": g2_cha(2)}, "the card certificate is for a workshop card, not"),
    ({"msca_cha": g2_cha(18)}, "the MSCA certificate is for a workshop card (sign)"),
], ids=["car", "card-vu-sign-role", "card-vu-ma-role", "card-driver-ma",
        "card-workshop-ma", "msca-role"])
def test_a_g2_card_link_of_another_issuer_or_role_breaks(kwargs, reason):
    erca_cert, msca_cert, card_cert = _g2_card(**kwargs)
    with C.trust_store(g2_erca_cert=erca_cert) as certs_dir:
        validator = SignatureValidator(certs_dir=certs_dir)
        status, key = validator.validate_tacho_chain(card_cert, msca_cert)
    assert str(status).startswith("Invalid Certificate Chain (" + reason)
    assert key is None


def _g1_chain(card_car=b"MSCA0001", card_cha=b"\x00" * 7, msca_cha=b"\x00" * 7):
    erca = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    msca = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    msca_cert = C._rsa_g1_cert(msca, erca, b"ROOT0001", b"MSCA0001", cha=msca_cha)
    while True:
        card = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        card_cert = C._rsa_g1_cert(card, msca, card_car, b"CARD0001", cha=card_cha)
        if card_cert[0] not in (0x30, 0x7F):
            return erca, msca_cert, card_cert


def _g1_status(erca, msca_cert, card_cert, holder="card"):
    with C.trust_store(g1_erca_key=erca) as certs_dir:
        validator = SignatureValidator(certs_dir=certs_dir)
        status, _key = validator.validate_tacho_chain(card_cert, msca_cert, holder=holder)
    return status, validator


def test_a_g1_chain_checks_the_role_against_what_it_certifies():
    chain = _g1_chain(card_cha=g1_cha(6))
    status, validator = _g1_status(*chain, holder="vu")
    assert status is True
    assert validator.last_chain_roles["vu"] == "vehicle unit"
    status, _ = _g1_status(*chain, holder="card")
    assert status == ("Invalid Certificate Chain (the card certificate is for a "
                      "vehicle unit, not a driver card or workshop card or control "
                      "card or company card or manufacturing card)")


def test_a_g1_chain_without_a_stated_role_keeps_verifying():
    status, validator = _g1_status(*_g1_chain())
    assert status is True
    assert validator.last_chain_roles == {"msca": "not stated", "card": "not stated"}


def test_a_g1_chain_with_a_member_state_msca_verifies():
    status, validator = _g1_status(*_g1_chain(card_cha=g1_cha(1), msca_cha=g1_cha(0)))
    assert status is True
    assert validator.last_chain_roles == {"msca": "Member State", "card": "driver card"}


@pytest.mark.parametrize("kwargs, reason", [
    ({"card_car": b"OTHER001"}, "the card certificate names issuer"),
    ({"msca_cha": g1_cha(1)}, "the MSCA certificate is for a driver card"),
    ({"msca_cha": g1_cha(14)}, "the MSCA certificate is for a Member State CA, not"),
    ({"card_cha": g1_cha(17)}, "the card certificate is for a driver card (sign)"),
], ids=["car", "msca-role", "msca-g2-role", "card-g2-role"])
def test_a_g1_link_of_another_issuer_or_role_breaks(kwargs, reason):
    status, _ = _g1_status(*_g1_chain(**kwargs))
    assert str(status).startswith("Invalid Certificate Chain (" + reason)


# ── certificate dates with no usable date in the file ────────────────────────

NOW = datetime.datetime(2026, 12, 6, 12, 0, tzinfo=datetime.timezone.utc)


@pytest.fixture
def fixed_now(monkeypatch):
    monkeypatch.setattr(chain_rules, "_now", lambda: NOW)


def _entry():
    return {"status": "not_checked", "valid_from": "", "valid_to": ""}


def test_an_undated_check_judges_only_a_start_after_today(fixed_now):
    past = NOW - datetime.timedelta(days=3650)
    assert judge_undated(_entry(), past) == dict(
        _entry(), reference=chain_rules.UNDATED_REFERENCE)
    # Within the day of clock skew: still not judged.
    assert judge_undated(_entry(), NOW + datetime.timedelta(hours=23))["status"] == \
        "not_checked"
    assert judge_undated(_entry(), NOW + datetime.timedelta(days=2))["status"] == \
        "not_yet_valid"
    # A dated result is left alone.
    dated = {"status": "valid", "valid_from": "", "valid_to": ""}
    assert judge_undated(dated, NOW + datetime.timedelta(days=2)) is dated


def _cvc_dates(valid_from, valid_to):
    def time_real(when):
        return int(when.timestamp()).to_bytes(4, "big").hex()
    return {"effective_date": time_real(valid_from),
            "expiration_date": time_real(valid_to)}


def test_an_undated_cvc_starting_after_today_is_not_yet_valid(fixed_now):
    future = _cvc_dates(NOW + datetime.timedelta(days=30),
                        NOW + datetime.timedelta(days=3000))
    assert cvc_temporal_status(future)["status"] == "not_yet_valid"
    expired = _cvc_dates(NOW - datetime.timedelta(days=3000),
                         NOW - datetime.timedelta(days=30))
    result = cvc_temporal_status(expired)
    # An expiry since then is no evidence against a historic download.
    assert result["status"] == "not_checked"
    assert result["reference"] == chain_rules.UNDATED_REFERENCE
    # With a reference instant from the file nothing changes.
    assert cvc_temporal_status(future, NOW)["status"] == "not_yet_valid"
    assert "reference" not in cvc_temporal_status(future, NOW)


def test_an_undated_g2_vu_with_a_future_certificate_has_invalid_dates(tmp_path, monkeypatch):
    """Verified with no reference instant: the certificates start after today,
    so the report lists them as invalid dates (the engine then never reads
    "Verified", see app/engine.py, certificate_dates_invalid)."""
    monkeypatch.setattr(chain_rules, "_now",
                        lambda: datetime.datetime.fromtimestamp(
                            V.VALID_FROM, datetime.timezone.utc)
                        - datetime.timedelta(days=30))
    identity, data = _g2_vu()
    report, trust_dir = _vu_report(identity, data, tmp_path)
    statuses = {k: v["status"] for k, v in report["certificate_temporal_validity"].items()}
    assert statuses == {"vu": "not_yet_valid", "msca": "not_yet_valid"}
    assert sorted(report["certificate_dates_invalid"]) == ["msca", "vu"]


def test_a_g2_vu_with_current_certificates_still_verifies(tmp_path):
    identity, data = _g2_vu()
    _report, trust_dir = _vu_report(identity, data, tmp_path)
    from app.engine import TachoParser
    result = TachoParser.from_bytes(data, name="x.ddd", trust_dir=trust_dir).parse()
    assert str(result["metadata"]["integrity_check"]).startswith("Verified")


# ── one place for the roles: the top-level keys of a VU ──────────────────────

def _parse_vu(identity, data, tmp_path):
    from app.engine import TachoParser
    trust_dir = V.write_test_roots(identity, str(tmp_path / "roots"))
    return TachoParser.from_bytes(data, name="x.ddd", trust_dir=trust_dir).parse()


def test_a_g2_vu_reports_its_roles_at_the_top_level_too(tmp_path):
    identity, data = _g2_vu()
    result = _parse_vu(identity, data, tmp_path)
    sv_roles = result["signature_verification"]["certificate_roles"]
    assert result["certificate_roles"] == sv_roles == {
        "msca": "Member State CA", "vu": "vehicle unit (sign)"}
    assert "certificate_chain_problems" not in result
    assert result["metadata"]["integrity_check"] == "Verified (VU Chain)"


def test_a_broken_g2_vu_link_reports_its_problems_at_the_top_level_too(tmp_path):
    identity, data = _g2_vu(msca=g2_cha(19))
    result = _parse_vu(identity, data, tmp_path)
    assert result["certificate_roles"]["msca"] == "vehicle unit (sign)"
    assert result["certificate_chain_problems"] == \
        result["signature_verification"]["chain_problems"]
    assert result["certificate_chain_problems"][0].startswith(
        "the MSCA certificate is for a vehicle unit (sign)")


def test_a_g1_vu_keeps_the_roles_of_its_own_chain(tmp_path):
    identity = V.g1_vu_identity()
    data = V.g1_vu_download(identity)
    result = _parse_vu(identity, data, tmp_path)
    assert result["certificate_roles"] == {"msca": "not stated", "vu": "vehicle unit"}


# ── a G2 card checks two chains: both keep their roles ──────────────────────

def _dual_card(g2_card_role=17, g1_msca_role=0):
    erca2 = ec.generate_private_key(ec.SECP256R1())
    msca2 = ec.generate_private_key(ec.SECP256R1())
    sign2 = ec.generate_private_key(ec.SECP256R1())
    erca_cert = C.cvc(erca2, erca2, b"EUROOT01", b"EUROOT01", g2_cha(13))
    msca_cert = C.cvc(msca2, erca2, b"EUROOT01", b"MSSCA001", g2_cha(14))
    sign_cert = C.cvc(sign2, msca2, b"MSSCA001", b"EUOCARD1", g2_cha(g2_card_role))
    # The G1 chain, with the card key that signs the G1 EFs.
    erca1 = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    msca1 = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    g1_msca = C._rsa_g1_cert(msca1, erca1, b"ROOT0001", b"MSCA0001",
                             cha=g1_cha(g1_msca_role))
    while True:
        g1_key = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        g1_card = C._rsa_g1_cert(g1_key, msca1, b"MSCA0001", b"CARD0001", cha=g1_cha(1))
        if g1_card[0] not in (0x30, 0x7F):
            break
    payloads = C.g2_core_payloads(v2=True)
    payloads.update(C.v2_payloads())
    data = (C.stap(0xC100, 0x00, g1_card) + C.stap(0xC108, 0x00, g1_msca)
            + C.stap(0xC101, 0x02, sign_cert) + C.stap(0xC108, 0x02, msca_cert)
            + C.signed_pairs(C.g1_core_payloads(), g1_key, 1)
            + C.signed_pairs(payloads, sign2, 2))
    with C.trust_store(g2_erca_cert=erca_cert, g1_erca_key=erca1) as certs_dir:
        return C.parse_bytes(data, certs_dir)[1]


def test_a_g2_card_reports_the_roles_of_both_its_chains():
    result = _dual_card()
    assert result["certificate_roles"] == {
        "msca": "Member State CA", "card": "driver card (sign)",
        "msca_g1": "Member State", "card_g1": "driver card"}
    assert "certificate_chain_problems" not in result
    assert result["metadata"]["integrity_check"] == "Verified"


def test_a_broken_g1_link_of_a_g2_card_is_reported_as_the_g1_chain():
    result = _dual_card(g1_msca_role=1)
    assert result["certificate_roles"]["card"] == "driver card (sign)"
    assert result["certificate_roles"]["msca_g1"] == "driver card"
    assert result["certificate_chain_problems"] == [
        "G1 chain: the MSCA certificate is for a driver card, not a Member State"]
