"""Mandatory CVC fields (B2) and what a root of the trust store must be (B4).

Annex 1C Appendix 11 lists the body of a generation-2 certificate (CSM_136,
Table 4): CPI, CAR, CHA, public key, CHR, CEfD, CExD; CSM_137 gives the CPI the
value '00'. The chain rules checked the issuer and the role of what was there
and let a certificate without a field pass ("not stated"). A certificate of the
chain that lacks one is now a broken link.

A root of the trust store states the European root CA (CSM_58), is signed by its
own key (CSM_54), and was valid when the download was signed (CSM_234) - judged
at the download's own date, never at the machine's clock: with no date in the
file the expiry is not judged. Keys without a certificate (raw points,
SubjectPublicKeyInfo) have none of this and keep anchoring as before.

Synthetic keys and certificates only.
"""
import datetime
import logging
import os

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils

from core.crypto.chain_rules import profile_problem, root_problem
from core.crypto.signature import SignatureValidator
from core.crypto.vu_signature import (
    TrustedKey, anchor_msca, parse_cvc, verify_vu_download)
from tests.unit import vu_crypto as V
from tests.unit.card_crypto import tlv

AID = bytes.fromhex("FF534D524454")
UTC = datetime.timezone.utc
FROM, TO = 1600000000, 2000000000            # 2020-09-13 .. 2033-05-18
AT = datetime.datetime(2025, 6, 1, tzinfo=UTC)


def cha(role):
    return AID + bytes([role])


def cert(subject, signer, car, chr_, *, cpi=b"\x00", cha_=None, effective=FROM,
         expiration=TO):
    """A CVC in the order of Table 4; ``None`` leaves an element out."""
    point = subject.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    key = tlv(b"\x7f\x49", tlv(b"\x06", bytes.fromhex("2a8648ce3d030107"))
              + tlv(b"\x86", point))
    body = b""
    if cpi is not None:
        body += tlv(b"\x5f\x29", cpi)
    if car is not None:
        body += tlv(b"\x42", car)
    if cha_ is not None:
        body += tlv(b"\x5f\x4c", cha_)
    body += key
    if chr_ is not None:
        body += tlv(b"\x5f\x20", chr_)
    if effective is not None:
        body += tlv(b"\x5f\x25", effective.to_bytes(4, "big"))
    if expiration is not None:
        body += tlv(b"\x5f\x24", expiration.to_bytes(4, "big"))
    body_tlv = tlv(b"\x7f\x4e", body)
    r, s = utils.decode_dss_signature(signer.sign(body_tlv, ec.ECDSA(hashes.SHA256())))
    return tlv(b"\x7f\x21", body_tlv + tlv(b"\x5f\x37", r.to_bytes(32, "big")
                                           + s.to_bytes(32, "big")))


def key():
    return ec.generate_private_key(ec.SECP256R1())


def chain(*, root=None, msca=None, leaf=None, leaf_role=19):
    """A root, an MSCA and a leaf (VU or card), each with its own overrides."""
    erca, ms, lf = key(), key(), key()
    root_kw = {"cha_": cha(13)} | (root or {})
    msca_kw = {"cha_": cha(14)} | (msca or {})
    leaf_kw = {"cha_": cha(leaf_role)} | (leaf or {})
    return {
        "erca": erca, "msca_key": ms, "leaf_key": lf,
        "erca_cert": cert(erca, erca, b"ROOT0001", b"ROOT0001", **root_kw),
        "msca_cert": cert(ms, erca, b"ROOT0001", b"MSCA0001", **msca_kw),
        "leaf_cert": cert(lf, ms, b"MSCA0001", b"LEAF0001", **leaf_kw),
    }


def roots_dir(tmp_path, *certs):
    path = tmp_path / "roots"
    path.mkdir(exist_ok=True)
    for index, raw in enumerate(certs):
        (path / f"root{index}.bin").write_bytes(raw)
    return str(path)


def vu_report(c, tmp_path, *, verification_time=AT, with_root=True):
    identity = {"generation": 2, "erca_key": c["erca"], "msca_key": c["msca_key"],
                "vu_key": c["leaf_key"], "erca_cert": c["erca_cert"],
                "msca_cert": c["msca_cert"], "vu_cert": c["leaf_cert"]}
    data = V.g2_vu_download(identity)
    validator = SignatureValidator(
        certs_dir=roots_dir(tmp_path, *([c["erca_cert"]] if with_root else [])))
    return verify_vu_download(
        data, erca_keys=validator._g2_erca_keys() or None,
        verification_time=verification_time)


def card_status(c, tmp_path, *, verification_time=AT):
    validator = SignatureValidator(certs_dir=roots_dir(tmp_path, c["erca_cert"]))
    status, _ = validator.validate_tacho_chain(
        c["leaf_cert"], c["msca_cert"], verification_time=verification_time)
    return status, validator


# ── B2: the fields of Table 4 ────────────────────────────────────────────────

def test_a_conformant_chain_verifies_for_a_vu_and_for_a_card(tmp_path):
    report = vu_report(chain(), tmp_path)
    assert report["msca_to_vu"] is True and report["root_anchored"] is True
    assert "chain_problems" not in report
    status, validator = card_status(chain(leaf_role=17), tmp_path)
    assert status is True and validator.last_chain_problems == []


@pytest.mark.parametrize("override, words", [
    ({"cpi": None}, "CPI"),
    ({"cha_": None}, "CHA"),
    ({"effective": None}, "effective date"),
    ({"expiration": None}, "expiration date"),
    ({"cpi": b"\x01"}, "profile identifier 01"),
], ids=["cpi", "cha", "effective", "expiration", "cpi-01"])
@pytest.mark.parametrize("where", ["msca", "leaf"])
def test_a_vu_chain_with_a_missing_or_wrong_field_is_broken(tmp_path, where, override, words):
    report = vu_report(chain(**{where: override}), tmp_path)
    assert report["msca_to_vu"] is False
    assert any(words in problem for problem in report["chain_problems"]), report


@pytest.mark.parametrize("override, words", [
    ({"cpi": None}, "CPI"),
    ({"cha_": None}, "CHA"),
    ({"effective": None}, "effective date"),
    ({"expiration": None}, "expiration date"),
    ({"cpi": b"\x01"}, "profile identifier 01"),
], ids=["cpi", "cha", "effective", "expiration", "cpi-01"])
@pytest.mark.parametrize("where", ["msca", "leaf"])
def test_a_card_chain_with_a_missing_or_wrong_field_is_broken(tmp_path, where, override, words):
    status, validator = card_status(chain(leaf_role=17, **{where: override}), tmp_path)
    assert str(status).startswith("Invalid Certificate Chain (")
    assert any(words in problem for problem in validator.last_chain_problems)


def test_profile_problem_names_every_missing_field():
    parsed = {"cpi": None, "car": "", "cha": "", "chr": "", "effective_date": "",
              "expiration_date": ""}
    assert profile_problem(parsed, "VU") == (
        "the VU certificate has no CPI, CAR, CHA, CHR, effective date, expiration date")
    ok = {"cpi": "00", "car": "aa", "cha": (AID + b"\x13").hex(), "chr": "cc",
          "effective_date": "dd", "expiration_date": "ee"}
    assert profile_problem(ok, "VU") is None
    assert profile_problem(dict(ok, cpi="02"), "VU") == (
        "the VU certificate states profile identifier 02, not 00")
    assert profile_problem(dict(ok, car=""), "VU") == "the VU certificate has no CAR"
    assert profile_problem(dict(ok, cha="00"), "VU") == (
        "the VU certificate has a CHA that is not the tachograph application ID "
        "and an equipment type")
    assert profile_problem(dict(ok, cha=("FF544143484F" + "13")), "VU") is not None  # G1 AID


def test_parse_cvc_tells_a_missing_cpi_from_one_that_is_there():
    k = key()
    assert parse_cvc(cert(k, k, b"A", b"A", cpi=None))["cpi"] is None
    assert parse_cvc(cert(k, k, b"A", b"A"))["cpi"] == "00"


# ── B4: what a root must be ──────────────────────────────────────────────────

def test_a_root_that_is_not_signed_by_its_own_key_is_not_trusted(tmp_path, caplog):
    c = chain()
    other = key()
    forged = cert(c["erca"], other, b"ROOT0001", b"ROOT0001", cha_=cha(13))
    with caplog.at_level(logging.WARNING):
        validator = SignatureValidator(certs_dir=roots_dir(tmp_path, forged))
        assert validator._g2_erca_keys() == {}
    assert "not signed by its own key" in caplog.text
    report = vu_report(chain(), tmp_path, with_root=False)
    assert report["root_anchored"] is False


@pytest.mark.parametrize("role", [17, 14, 19])
def test_a_root_that_states_another_role_is_not_trusted(tmp_path, role):
    k = key()
    root = cert(k, k, b"ROOT0001", b"ROOT0001", cha_=cha(role))
    assert SignatureValidator(certs_dir=roots_dir(tmp_path, root))._g2_erca_keys() == {}


@pytest.mark.parametrize("override", [{"cha_": None}, {"cpi": None}, {"effective": None},
                                      {"expiration": None}])
def test_a_root_without_a_mandatory_field_is_not_trusted(tmp_path, override):
    k = key()
    root = cert(k, k, b"ROOT0001", b"ROOT0001", **({"cha_": cha(13)} | override))
    assert SignatureValidator(certs_dir=roots_dir(tmp_path, root))._g2_erca_keys() == {}


def test_root_problem_names_the_role_and_the_missing_fields():
    k = key()
    parsed = parse_cvc(cert(k, k, b"A", b"A", cha_=cha(17)))
    assert root_problem(parsed) == (
        "the ERCA certificate does not state the European root CA as its role")
    assert root_problem(parse_cvc(cert(k, k, b"A", b"A", cha_=cha(13)))) is None
    assert "has no CHA" in root_problem(parse_cvc(cert(k, k, b"A", b"A")))


def test_a_trusted_root_unpacks_as_a_pair_and_remembers_its_certificate(tmp_path):
    c = chain()
    keys = SignatureValidator(certs_dir=roots_dir(tmp_path, c["erca_cert"]))._g2_erca_keys()
    entry = keys[parse_cvc(c["erca_cert"])["car"]]
    public, hash_algo = entry
    assert isinstance(entry, TrustedKey) and public is not None and hash_algo is not None
    assert entry.cvc["chr"] == parse_cvc(c["erca_cert"])["chr"]


def test_a_root_that_had_expired_when_the_download_was_signed_does_not_anchor(tmp_path):
    expired = chain(root={"effective": 1500000000, "expiration": 1550000000})   # 2017..2019
    report = vu_report(expired, tmp_path)
    assert report["root_anchored"] is False
    assert "had expired when the download was signed" in report["anchor_warning"]
    status, validator = card_status(chain(root={"effective": 1500000000,
                                                "expiration": 1550000000}, leaf_role=17),
                                    tmp_path)
    assert status != True  # noqa: E712 - the status is True or a text
    assert "ERCA anchor FAILED" in str(status)


def test_a_root_not_yet_valid_when_the_download_was_signed_does_not_anchor(tmp_path):
    early = chain(root={"effective": 1900000000, "expiration": 2000000000})     # 2030..2033
    report = vu_report(early, tmp_path)
    assert report["root_anchored"] is False
    assert "not yet valid" in report["anchor_warning"]


def test_the_root_is_judged_at_the_download_date_not_at_the_machine_clock(tmp_path):
    """A root that expires after the download anchors it, today or in ten years."""
    c = chain(root={"effective": 1500000000, "expiration": 1700000000})        # ..2023-11
    before = vu_report(c, tmp_path, verification_time=datetime.datetime(2022, 1, 1, tzinfo=UTC))
    assert before["root_anchored"] is True
    after = vu_report(c, tmp_path, verification_time=datetime.datetime(2024, 1, 1, tzinfo=UTC))
    assert after["root_anchored"] is False


def test_with_no_date_in_the_file_a_root_that_has_since_expired_still_anchors(tmp_path):
    c = chain(root={"effective": 1500000000, "expiration": 1550000000})        # long expired
    report = vu_report(c, tmp_path, verification_time=None)
    assert report["root_anchored"] is True
    status, _ = card_status(chain(root={"effective": 1500000000, "expiration": 1550000000},
                                  leaf_role=17), tmp_path, verification_time=None)
    assert status is True


def test_with_no_date_a_root_that_starts_in_the_future_does_not_anchor(tmp_path):
    far = int(datetime.datetime(2090, 1, 1, tzinfo=UTC).timestamp())
    report = vu_report(chain(root={"effective": far, "expiration": far + 10**8}), tmp_path,
                       verification_time=None)
    assert report["root_anchored"] is False


def test_a_key_without_a_certificate_has_no_dates_to_judge(tmp_path):
    c = chain()
    point = c["erca"].public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    validator = SignatureValidator(certs_dir=roots_dir(tmp_path, point))
    keys = validator._g2_erca_keys()
    assert keys and all(getattr(k, "cvc", None) is None for k in keys.values())
    anchored, warning = anchor_msca(parse_cvc(c["msca_cert"]), keys,
                                    datetime.datetime(2090, 1, 1, tzinfo=UTC))
    assert (anchored, warning) == (True, None)


def test_a_plain_pair_in_the_trust_store_still_anchors(tmp_path):
    """Callers and tests may hand ``anchor_msca`` a dict of plain ``(key, hash)`` pairs."""
    c = chain()
    pair = (c["erca"].public_key(), hashes.SHA256)
    msca = parse_cvc(c["msca_cert"])
    anchored, _ = anchor_msca(msca, {msca["car"]: pair}, AT)
    assert anchored is True


def test_a_link_certificate_states_the_root_role_and_has_a_trusted_issuer(tmp_path):
    root_key, next_key = key(), key()
    root = cert(root_key, root_key, b"ROOT0001", b"ROOT0001", cha_=cha(13))
    link = cert(next_key, root_key, b"ROOT0001", b"ROOT0002", cha_=cha(13))
    no_cpi = cert(next_key, root_key, b"ROOT0001", b"ROOT0003", cha_=cha(13), cpi=None)
    other = key()
    unchained = cert(next_key, other, b"OTHER001", b"ROOT0004", cha_=cha(13))
    validator = SignatureValidator(certs_dir=roots_dir(tmp_path, root, link, no_cpi, unchained))
    assert sorted(validator._g2_erca_keys()) == sorted(
        [parse_cvc(root)["chr"], parse_cvc(link)["chr"]])


def test_an_msca_certificate_placed_in_certs_is_not_taken_for_a_link(tmp_path):
    """There is no separate equipment type for a link (CSM_141): an MSCA is not one."""
    c = chain()
    validator = SignatureValidator(
        certs_dir=roots_dir(tmp_path, c["erca_cert"], c["msca_cert"]))
    assert sorted(validator._g2_erca_keys()) == [parse_cvc(c["erca_cert"])["chr"]]


@pytest.mark.parametrize("bad_cha", [b"\x00", bytes.fromhex("FF544143484F") + b"\x0e",
                                     AID[:5] + b"\x0e"],
                         ids=["one-byte", "g1-application-id", "short-id"])
@pytest.mark.parametrize("where", ["msca", "leaf"])
def test_a_cha_that_is_not_the_application_id_and_a_role_breaks_the_chain(
        tmp_path, where, bad_cha):
    report = vu_report(chain(**{where: {"cha_": bad_cha}}), tmp_path)
    assert report["msca_to_vu"] is False
    assert any("CHA" in problem for problem in report["chain_problems"])
    status, validator = card_status(chain(leaf_role=17, **{where: {"cha_": bad_cha}}), tmp_path)
    assert str(status).startswith("Invalid Certificate Chain (")


def test_the_official_root_in_certs_is_still_trusted():
    certs = os.path.join(os.path.dirname(__file__), "..", "..", "certs")
    keys = SignatureValidator(certs_dir=certs)._g2_erca_keys()
    assert "fd45432001ffff01" in keys
    assert keys["fd45432001ffff01"].cvc["cpi"] == "00"


def test_the_real_certificates_in_the_repository_are_not_refused():
    """The real MSCA certificates of the fixtures carry every field and state role 14;
    the real ERCA root passes as a root. (Real downloads are not in the repository.)"""
    here = os.path.dirname(__file__)
    folder = os.path.join(here, "..", "fixtures", "msca")
    names = sorted(n for n in os.listdir(folder) if n.endswith(".cvc"))
    assert names
    for name in names:
        with open(os.path.join(folder, name), "rb") as handle:
            parsed = parse_cvc(handle.read())
        assert parsed is not None, name
        assert profile_problem(parsed, "MSCA") is None, name
        assert parsed["cha"] == (AID + b"\x0e").hex(), name
    keys = SignatureValidator(certs_dir=os.path.join(here, "..", "..", "certs"))._g2_erca_keys()
    assert root_problem(next(k.cvc for k in keys.values() if getattr(k, "cvc", None))) is None
