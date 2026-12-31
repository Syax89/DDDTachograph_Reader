"""The built-in list of revoked certificates and what a match does.

The JRC publishes the status of the ERCA's certificates on its web site only
(no CRL, no OCSP: ERCA Generation 2 Certificate Policy v1.0, 4.1.10 and 7.2),
and gives no date of revocation. The program carries a copy
(``certs/revoked_certificates.json``, renewed at every release) and compares the
certificates of a chain with it. A match:

* never makes the signatures "wrong": the EF/TREP signatures are still checked and
  reported, and the file is never *Signature mismatch* nor *corrupt*;
* never lets the file read as *verified*, because a file signed after the revocation
  cannot be told from one signed before it;
* is said in every place the verdict is said, with the day the list was read.

Synthetic keys and certificates only. The key identifiers used for G1 are the three
the JRC page lists (public identifiers of authorities, not personal data); the
certificates built with them are test certificates signed with test keys.
"""
import hashlib
import json
import re

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app import export
from app.engine import TachoParser
from app.gui_explorer_status import _integrity_message
from app.integrity_findings import (
    CATEGORY_UNCHECKED, CATEGORY_VERIFIED, KIND_REVOKED, SCOPE_NOTE,
    integrity_findings, signature_category)
from core.crypto import revocation
from core.crypto.revocation import RevocationList
from core.crypto.signature import SignatureValidator
from core.crypto.vu_signature import verify_vu_download
from core.utils.report_format import (
    VERDICT_UNVERIFIED, VERDICT_VERIFIED, integrity_verdict, summary_rows)
from tests.unit import card_crypto as C
from tests.unit import vu_crypto as V

#: The three Gen1 certificates the JRC page marked as revoked on 2026-12-31.
SLOVENIA = "2E534C4F00FFFF02"
NETHERLANDS_0 = "264E4C2000FFFF01"
NETHERLANDS_1 = "264E4C2001FFFF01"
#: A listed-as-expired (not revoked) key identifier of the same authority.
NETHERLANDS_EXPIRED = "264E4C2002FFFF01"


# ── the list shipped with the program ────────────────────────────────────────

def test_the_shipped_list_names_what_the_jrc_page_marked_revoked_on_2026_12_31():
    shipped = revocation.load()
    assert shipped.available
    assert shipped.read_on == "2026-12-31"
    assert {e["reference"] for e in shipped.entries["G1"]} == {
        SLOVENIA, NETHERLANDS_0, NETHERLANDS_1}
    # No generation-2 certificate was marked revoked that day.
    assert shipped.entries["G2"] == []
    assert "dtc.jrc.ec.europa.eu" in shipped.info()["pages"]["G1"]


def test_every_entry_of_the_shipped_list_is_well_formed():
    with open(revocation.DEFAULT_PATH, encoding="utf-8") as handle:
        raw = json.load(handle)
    assert raw["schema"] == 1
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw["source"]["read_on"])
    assert "not the date of revocation" in raw["source"]["end_of_validity"]
    for gen, entries in raw["generations"].items():
        for entry in entries:
            assert re.fullmatch(r"[0-9A-F]{16}", entry["reference"]), entry
            digest = {"G1": ("sha1", 40), "G2": ("sha256", 64)}[gen]
            assert re.fullmatch("[0-9A-F]{%d}" % digest[1], entry[digest[0]]), entry
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", entry["end_of_validity"])
            assert entry["country"]


def test_the_list_is_found_whatever_the_cwd_and_the_trust_folder(tmp_path):
    """A validator over other roots (tests, an embedding) keeps the program's list."""
    validator = SignatureValidator(certs_dir=str(tmp_path))
    assert validator.revocation_list.available
    assert len(validator.revocation_list.entries["G1"]) == 3


def test_the_trust_store_does_not_take_the_list_for_a_root():
    """The json sits next to the roots; loading them must not trip over it."""
    validator = SignatureValidator()
    assert not any("revoked" in str(key) for key in validator.root_certificates)


# ── the lookup ───────────────────────────────────────────────────────────────

def _list(**entries):
    return RevocationList(entries, {"name": "test"}, "2030-01-01")


def test_a_reference_is_matched_in_any_case_and_only_in_its_generation():
    shipped = revocation.load()
    hit = shipped.find("G1", references=[("MSCA certificate", bytes.fromhex(SLOVENIA))])
    assert [h["reference"] for h in hit] == [SLOVENIA]
    assert hit[0]["matched_by"] == "reference" and hit[0]["country"] == "Slovenia"
    assert hit[0]["list_read_on"] == "2026-12-31"
    assert shipped.find("G1", references=[("x", SLOVENIA.lower())])
    assert shipped.find("G2", references=[("x", bytes.fromhex(SLOVENIA))]) == []
    # The expired (not revoked) neighbour and nothing at all are not matched.
    assert shipped.find("G1", references=[("x", bytes.fromhex(NETHERLANDS_EXPIRED))]) == []
    assert shipped.find("G1", references=[("x", b""), ("y", None)]) == []


def test_a_certificate_is_matched_by_its_hash_without_its_reference():
    certificate = b"synthetic certificate bytes"
    lst = _list(G1=[{"reference": "0000000000000000",
                     "sha1": hashlib.sha1(certificate).hexdigest().upper()}],
                G2=[{"reference": "1111111111111111",
                     "sha256": hashlib.sha256(certificate).hexdigest().upper()}])
    g1 = lst.find("G1", certificates=[("MSCA certificate", certificate)])
    g2 = lst.find("G2", certificates=[("MSCA certificate", certificate)])
    assert [(m["matched_by"], m["reference"]) for m in g1] == [("sha1", "0000000000000000")]
    assert [(m["matched_by"], m["reference"]) for m in g2] == [("sha256", "1111111111111111")]
    assert lst.find("G1", certificates=[("x", certificate + b"!")]) == []


def test_a_certificate_matched_twice_is_reported_once():
    certificate = b"another synthetic certificate"
    lst = _list(G1=[{"reference": SLOVENIA,
                     "sha1": hashlib.sha1(certificate).hexdigest()}])
    hits = lst.find("G1", references=[("issuer", SLOVENIA)],
                    certificates=[("MSCA certificate", certificate)])
    assert len(hits) == 1


def test_a_shared_reference_is_decided_by_the_hash_of_the_certificate():
    """The JRC tables reuse a few key identifiers with different hashes (found on the
    live pages: one generation-2 identifier on two certificates). A revoked entry whose
    identifier is shared flags the certificate with its hash, not its twin."""
    revoked, twin = b"the revoked certificate", b"its twin, same identifier"
    lst = _list(G2=[{"reference": "1747522002FFFF01", "country": "Testland",
                     "sha256": hashlib.sha256(revoked).hexdigest().upper(),
                     "reference_shared": True}])
    ref = bytes.fromhex("1747522002FFFF01")
    assert [m["matched_by"] for m in lst.find(
        "G2", references=[("MSCA certificate", ref, revoked)])] == ["reference"]
    assert lst.find("G2", references=[("MSCA certificate", ref, twin)]) == []
    assert lst.find("G2", references=[("MSCA certificate", ref, twin)],
                    certificates=[("MSCA certificate", twin)]) == []
    # With no certificate bytes the identifier is all there is: it matches.
    assert lst.find("G2", references=[("issuer of the MSCA certificate", ref)])
    assert lst.find("G2", references=[("x", ref, None)])
    # The hash alone still finds the revoked one under another identifier.
    assert lst.find("G2", certificates=[("MSCA certificate", revoked)])


def test_an_unshared_reference_matches_whatever_the_certificate_bytes():
    """The three entries of today are unique on their pages: the identifier is enough,
    so a re-encoded copy of the same certificate is still found."""
    shipped = revocation.load()
    assert not any(e.get("reference_shared") for e in shipped.entries["G1"])
    assert shipped.find("G1", references=[("x", SLOVENIA, b"re-encoded bytes")])


def test_a_card_with_a_twin_of_a_shared_identifier_is_not_flagged(clean_identity):
    lst = _list(G1=[{"reference": "4D53434130303031", "country": "Testland",  # b"MSCA0001"
                     "sha1": "00" * 20, "reference_shared": True}])
    result = _parse_card(clean_identity, lst)
    assert "certificate_revoked" not in result
    assert result["metadata"]["integrity_check"] == "Verified"
    flagged = _list(G1=[{"reference": "4D53434130303031", "country": "Testland",
                         "sha1": hashlib.sha1(clean_identity["msca_cert"]).hexdigest().upper(),
                         "reference_shared": True}])
    assert integrity_verdict(_parse_card(clean_identity, flagged)) == VERDICT_UNVERIFIED


@pytest.mark.parametrize("content", ["", "not json", '{"generations": 3}',
                                     '{"generations": {"G1": [{"country": "X"}]}}'])
def test_a_list_that_cannot_be_read_is_unavailable_not_an_error(tmp_path, content):
    path = tmp_path / "revoked.json"
    path.write_text(content, encoding="utf-8")
    broken = revocation.load(str(path))
    assert not broken.available and broken.error
    assert broken.find("G1", references=[("x", SLOVENIA)]) == []
    assert not revocation.load(str(tmp_path / "missing.json")).available


# ── a generation-1 chain through the validator ───────────────────────────────

def _g1_identity(msca_chr):
    """A real ERCA→MSCA→card G1 chain whose MSCA key identifier is *msca_chr*."""
    erca = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    msca = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    msca_cert = C._rsa_g1_cert(msca, erca, b"ROOT0001", msca_chr)
    while True:
        card_key = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        card_cert = C._rsa_g1_cert(card_key, msca, msca_chr, b"CARD0001")
        if card_cert[0] not in (0x30, 0x7F):
            return {"card_key": card_key, "card_cert": card_cert,
                    "msca_cert": msca_cert, "erca_key": erca}


@pytest.fixture(scope="module")
def revoked_identity():
    return _g1_identity(bytes.fromhex(NETHERLANDS_0))


@pytest.fixture(scope="module")
def clean_identity():
    return _g1_identity(b"MSCA0001")


def _card_file(identity):
    return (C.g1_cert_records(identity["card_cert"], identity["msca_cert"])
            + C.signed_pairs(C.g1_core_payloads(), identity["card_key"], 1))


def _parse_card(identity, validator_list=None):
    with C.trust_store(g1_erca_key=identity["erca_key"]) as certs_dir:
        validator = SignatureValidator(certs_dir=certs_dir, revocation_list=validator_list)
        return C.parse_bytes(_card_file(identity), validator=validator)[1]


def test_the_chain_check_names_the_revoked_certificate_and_keeps_its_own_result(
        revoked_identity):
    with C.trust_store(g1_erca_key=revoked_identity["erca_key"]) as certs_dir:
        validator = SignatureValidator(certs_dir=certs_dir)
        status, key = validator.validate_tacho_chain(
            revoked_identity["card_cert"], revoked_identity["msca_cert"])
    # The signatures of the chain are sound: that result is not touched.
    assert status is True and key is not None
    assert [(m["reference"], m["matched_by"]) for m in validator.last_chain_revoked] == [
        (NETHERLANDS_0, "reference")]
    assert validator.last_chain_revoked[0]["generation"] == "G1"
    assert validator.last_chain_revoked[0]["where"] == "issuer of the card certificate"


def test_a_chain_that_is_not_listed_has_no_revoked_certificate(clean_identity):
    with C.trust_store(g1_erca_key=clean_identity["erca_key"]) as certs_dir:
        validator = SignatureValidator(certs_dir=certs_dir)
        status, _key = validator.validate_tacho_chain(
            clean_identity["card_cert"], clean_identity["msca_cert"])
    assert status is True and validator.last_chain_revoked == []


def test_the_neighbouring_expired_identifier_is_not_revoked():
    identity = _g1_identity(bytes.fromhex(NETHERLANDS_EXPIRED))
    result = _parse_card(identity)
    assert "certificate_revoked" not in result
    assert result["metadata"]["integrity_check"] == "Verified"


def test_a_missing_list_checks_nothing_and_changes_nothing(revoked_identity, tmp_path):
    unavailable = revocation.load(str(tmp_path / "missing.json"))
    result = _parse_card(revoked_identity, unavailable)
    assert "certificate_revoked" not in result
    assert result["metadata"]["integrity_check"] == "Verified"


# ── a whole G1 card ──────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def revoked_card(revoked_identity):
    return _parse_card(revoked_identity)


def test_a_card_under_a_revoked_certificate_is_unverified_not_verified(revoked_card):
    assert revoked_card["metadata"]["integrity_check"].startswith(
        "Unverified (certificate on the list of revoked certificates: ")
    assert NETHERLANDS_0 in revoked_card["metadata"]["integrity_check"]
    assert integrity_verdict(revoked_card) == VERDICT_UNVERIFIED
    assert integrity_verdict(revoked_card) != VERDICT_VERIFIED


def test_a_card_under_a_revoked_certificate_keeps_its_signature_results(revoked_card):
    """Revoked does not mean the data is wrong: every EF signature still verifies."""
    efv = revoked_card["ef_signature_verification"]
    assert efv["failed"] == 0 and efv["verified"] == len(C.g1_core_payloads())
    assert efv["untrusted_generations"] == ["G1"]
    [match] = revoked_card["certificate_revoked"]
    assert match["reference"] == NETHERLANDS_0 and match["country"] == "Netherlands"
    assert match["list_read_on"] == "2026-12-31"
    assert match["end_of_validity"] == "2011-12-17"


def test_the_unrevoked_twin_of_that_card_is_verified(clean_identity):
    """Same builder, another key identifier: the only difference is the list."""
    result = _parse_card(clean_identity)
    assert result["metadata"]["integrity_check"] == "Verified"
    assert integrity_verdict(result) == VERDICT_VERIFIED
    assert "certificate_revoked" not in result


def test_the_window_says_so_in_its_own_words_and_never_says_altered(revoked_card):
    kinds, warnings, _notices = integrity_findings(revoked_card)
    # The category is the existing "Not all signatures checked": no fifth label.
    assert signature_category(revoked_card) == CATEGORY_UNCHECKED
    assert KIND_REVOKED in kinds and "mismatch" not in kinds
    bullet = next(w for w in warnings if "Certificate revocation" in w)
    assert "Netherlands" in bullet and NETHERLANDS_0 in bullet
    assert "read 2026-12-31" in bullet
    assert "no date of revocation" in bullet and "not shown to be wrong" in bullet
    message = _integrity_message("", kinds, warnings)
    assert "is on the list of revoked certificates built into this program" in message
    assert "does not by itself mean that the data is false" in message
    assert "may have been altered" not in message
    assert "checked only against the list built into this version" in message
    assert "Certificate revocation is not checked" not in message


def test_the_scope_note_no_longer_says_revocation_is_not_checked():
    assert "not checked" not in SCOPE_NOTE
    assert "built into this version" in SCOPE_NOTE
    assert SCOPE_NOTE.startswith("Technical check, not an official verification;")


def test_the_reports_carry_the_revocation_too(revoked_card, clean_identity):
    rows = dict(summary_rows(revoked_card))
    assert "list of revoked certificates" in rows["Revoked certificate"]
    assert "does not by itself show the data to be false" in rows["Revoked certificate"]
    exported = dict(export._verdict_summary_rows(revoked_card))
    assert exported["Integrity"] == "Not all signatures checked"
    assert "Revoked certificate" in exported
    clean = _parse_card(clean_identity)
    assert "Revoked certificate" not in dict(summary_rows(clean))
    assert signature_category(clean) == CATEGORY_VERIFIED


def test_the_pdf_cover_carries_the_revoked_certificate_row():
    assert "Revoked certificate" in export._PDF_COVER_STATE_LABELS


def test_the_json_export_has_the_matches(revoked_card):
    again = json.loads(json.dumps(revoked_card, default=str))
    assert again["certificate_revoked"][0]["reference"] == NETHERLANDS_0


# ── a hash match alone, through the whole parse ──────────────────────────────

def test_a_card_is_flagged_by_the_hash_of_its_msca_certificate_alone(clean_identity):
    only_hash = _list(G1=[{
        "reference": "0000000000000000", "country": "Testland",
        "sha1": hashlib.sha1(clean_identity["msca_cert"]).hexdigest().upper()}])
    result = _parse_card(clean_identity, only_hash)
    [match] = result["certificate_revoked"]
    assert match["matched_by"] == "sha1" and match["where"] == "MSCA certificate"
    assert integrity_verdict(result) == VERDICT_UNVERIFIED


# ── generation 1 vehicle unit ────────────────────────────────────────────────

def _g1_vu(msca_chr):
    identity = V.g1_vu_identity()
    msca = identity["msca_key"]
    identity["msca_cert"] = C._rsa_g1_cert(msca, identity["erca_key"], b"ROOT0001", msca_chr)
    while True:
        vu = rsa.generate_private_key(public_exponent=65537, key_size=1024)
        cert = C._rsa_g1_cert(vu, msca, msca_chr, b"VU000001", cha=V.G1_VU_CHA)
        if cert[0] not in (0x30, 0x7F):
            identity["vu_key"], identity["vu_cert"] = vu, cert
            return identity


def _parse_vu(identity, data, tmp_path, validator_list=None):
    trust_dir = V.write_test_roots(identity, str(tmp_path / "roots"))
    parser = TachoParser.from_bytes(data, name="x.ddd", trust_dir=trust_dir)
    if validator_list is not None:
        parser.validator.revocation_list = validator_list
    return parser.parse()


def test_a_g1_vu_under_a_revoked_certificate_is_unverified(tmp_path):
    identity = _g1_vu(bytes.fromhex(SLOVENIA))
    result = _parse_vu(identity, V.g1_vu_download(identity), tmp_path)
    assert [m["reference"] for m in result["certificate_revoked"]] == [SLOVENIA]
    assert result["signature_verification"]["all_treps_valid"] is True
    assert result["metadata"]["integrity_check"].startswith(
        "Unverified (certificate on the list of revoked certificates: ")
    assert integrity_verdict(result) == VERDICT_UNVERIFIED
    assert signature_category(result) == CATEGORY_UNCHECKED


def test_the_same_g1_vu_with_another_identifier_still_verifies(tmp_path):
    identity = _g1_vu(b"MSCA0001")
    result = _parse_vu(identity, V.g1_vu_download(identity), tmp_path)
    assert "certificate_revoked" not in result
    assert integrity_verdict(result) == VERDICT_VERIFIED


# ── generation 2: no certificate is revoked today, the mechanism is tested ───

def _g2_list(reference):
    return _list(G2=[{"reference": reference.hex().upper(), "country": "Testland",
                      "equipment": "MSCA_VU", "end_of_validity": "2030-01-01"}])


def test_a_g2_vu_chain_naming_a_listed_msca_is_unverified(tmp_path):
    identity = V.g2_vu_identity()
    data = V.g2_vu_download(identity, sections=[])
    result = _parse_vu(identity, data, tmp_path, _g2_list(V.MSCA_CHR))
    [match] = result["certificate_revoked"]
    assert match["generation"] == "G2" and match["where"] == "MSCA certificate"
    sv = result["signature_verification"]
    assert sv["msca_to_vu"] is True and sv["root_anchored"] is True
    assert result["metadata"]["integrity_check"].startswith(
        "Unverified (certificate on the list of revoked certificates: ")
    assert integrity_verdict(result) == VERDICT_UNVERIFIED
    assert "list of revoked certificates" in sv["summary"]


def test_a_g2_vu_chain_with_nothing_listed_verifies_as_before(tmp_path):
    identity = V.g2_vu_identity()
    data = V.g2_vu_download(identity, sections=[])
    result = _parse_vu(identity, data, tmp_path)
    assert "certificate_revoked" not in result
    assert result["metadata"]["integrity_check"] == "Verified (VU Chain)"


def test_the_g2_vu_verifier_reports_a_match_without_changing_the_chain(tmp_path):
    identity = V.g2_vu_identity()
    data = V.g2_vu_download(identity, sections=[])
    trust_dir = V.write_test_roots(identity, str(tmp_path / "roots"))
    keys = SignatureValidator(certs_dir=trust_dir)._g2_erca_keys()
    plain = verify_vu_download(data, erca_keys=keys, revocation_list=_list())
    listed = verify_vu_download(data, erca_keys=keys,
                                revocation_list=_g2_list(V.MSCA_CHR))
    assert "certificate_revoked" not in plain
    for key in ("msca_to_vu", "root_anchored", "all_treps_valid"):
        assert listed[key] == plain[key]
    assert listed["certificate_revoked"][0]["reference"] == V.MSCA_CHR.hex().upper()


def test_a_g2_card_chain_naming_a_listed_msca_is_reported(tmp_path):
    from cryptography.hazmat.primitives.asymmetric import ec
    erca = ec.generate_private_key(ec.SECP256R1())
    msca = ec.generate_private_key(ec.SECP256R1())
    card = ec.generate_private_key(ec.SECP256R1())
    cha = bytes.fromhex("FF534D524454")
    erca_cert = C.cvc(erca, erca, b"EUROOT01", b"EUROOT01", cha + bytes([13]))
    msca_cert = C.cvc(msca, erca, b"EUROOT01", b"MSSCA001", cha + bytes([14]))
    card_cert = C.cvc(card, msca, b"MSSCA001", b"EUOCARD1", cha + bytes([17]))
    with C.trust_store(g2_erca_cert=erca_cert) as certs_dir:
        validator = SignatureValidator(certs_dir=certs_dir,
                                       revocation_list=_g2_list(b"MSSCA001"))
        status, key = validator.validate_tacho_chain(card_cert, msca_cert)
    assert status is True and key is not None
    # The card certificate's issuer and the MSCA certificate name the same key:
    # one revoked certificate, reported once, under the MSCA certificate.
    [match] = validator.last_chain_revoked
    assert match["reference"] == b"MSSCA001".hex().upper() and match["generation"] == "G2"
    assert match["where"] == "MSCA certificate"


# ── the script that renews the list at each release ──────────────────────────

def _page(rows, revoked=()):
    html = ["<table><tbody>"]
    for i, ref in enumerate(rows):
        cls = ' class="certificateRevoked"' if ref in revoked else ""
        html.append(
            f'<tr{cls}><td class="tableCell"><img src="x.gif"></td>'
            f'<td class="tableCell">Testland</td><td class="tableCell">0{1 + i % 9}/04/2015</td>'
            f'<td class="tableCell"><a href="d">{ref}</a></td>'
            f'<td class="tableCell">TC.C</td><td class="tableCell">{i:040X}</td></tr>')
    html.append("</tbody></table>")
    return "\n".join(html)


def _page_g2(rows, revoked=()):
    html = ["<table><tbody>"]
    for i, ref in enumerate(rows):
        icon = '<img src="images/revoked.png" alt="Revoked">' if ref in revoked else ""
        html.append(
            f'<tr><td class="tableCell">{icon}</td><td class="tableCell">Testland</td>'
            f'<td class="tableCell">01/03/2026</td><td class="tableCell">02/04/2033</td>'
            f'<td class="tableCell"><a href="d">{ref}</a></td>'
            f'<td class="tableCell">MSCA_Card</td><td class="tableCell">{i:064X}</td></tr>')
    html.append("</tbody></table>")
    return "\n".join(html)


def _script():
    import importlib.util
    import os
    path = os.path.join(os.path.dirname(__file__), "..", "..", "scripts",
                        "update_revoked_certificates.py")
    spec = importlib.util.spec_from_file_location("update_revoked_certificates", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_release_script_reads_the_revoked_rows_of_both_pages():
    script = _script()
    refs = [f"{n:016X}" for n in range(1, 31)]
    document = script.build(_page(refs, revoked={refs[3]}),
                            _page_g2(refs, revoked={refs[7], refs[8]}), "2031-02-03")
    assert document["source"]["read_on"] == "2031-02-03"
    assert [e["reference"] for e in document["generations"]["G1"]] == [refs[3]]
    g1 = document["generations"]["G1"][0]
    assert g1["sha1"] == f"{3:040X}" and g1["end_of_validity"] == "2015-04-04"
    g2 = document["generations"]["G2"]
    assert [e["reference"] for e in g2] == [refs[7], refs[8]]
    assert g2[0]["sha256"] == f"{7:064X}" and g2[0]["effective_date"] == "2026-03-01"
    # What the script writes is what the program reads.
    assert RevocationList(document["generations"], document["source"]).find(
        "G2", references=[("x", refs[7])])


def test_the_release_script_marks_an_identifier_two_certificates_share():
    script = _script()
    refs = [f"{n:016X}" for n in range(1, 31)]
    # A second certificate, not revoked, with the same identifier as refs[3].
    page = _page(refs + ["TWIN"], revoked={refs[3], refs[5]}).replace("TWIN", refs[3])
    entries = script.revoked_rows(page, "G1")
    assert [(e["reference"], e.get("reference_shared", False)) for e in entries] == [
        (refs[3], True), (refs[5], False)]


def test_the_release_script_refuses_a_page_that_is_not_the_table(tmp_path):
    script = _script()
    with pytest.raises(SystemExit, match="not the table"):
        script.revoked_rows("<html><body>maintenance</body></html>", "G1")
    # A table whose revoked rows are all gone is fine; one with no rows is not.
    refs = [f"{n:016X}" for n in range(1, 31)]
    assert script.revoked_rows(_page(refs), "G1") == []


def test_the_release_script_reproduces_the_shipped_file_from_its_own_data(tmp_path):
    """Regenerating from a page that lists the shipped entries gives them back."""
    script = _script()
    shipped = revocation.load().entries["G1"]
    refs = [f"{n:016X}" for n in range(1, 31)]
    rows = []
    for i, ref in enumerate(refs):
        entry = shipped[i] if i < len(shipped) else None
        cls = ' class="certificateRevoked"' if entry else ""
        year, month, day = (entry["end_of_validity"].split("-") if entry
                            else ("2015", "04", "01"))
        rows.append(
            f'<tr{cls}><td class="tableCell"></td>'
            f'<td class="tableCell">{entry["country"] if entry else "Testland"}</td>'
            f'<td class="tableCell">{day}/{month}/{year}</td>'
            f'<td class="tableCell">{entry["reference"] if entry else ref}</td>'
            f'<td class="tableCell">TC.C</td>'
            f'<td class="tableCell">{entry["sha1"] if entry else "0" * 40}</td></tr>')
    regenerated = script.revoked_rows("<table>" + "".join(rows) + "</table>", "G1")
    assert regenerated == shipped


# ── the command line ─────────────────────────────────────────────────────────

def test_the_cli_summary_names_the_revoked_certificate(revoked_card, clean_identity):
    import io
    from app.cli import print_summary
    out = io.StringIO()
    print_summary(revoked_card, file=out)
    text = out.getvalue()
    assert "Integrity: Unverified (certificate on the list of revoked certificates:" in text
    line = next(row for row in text.splitlines() if row.startswith("Revoked certificate:"))
    assert "Netherlands" in line and NETHERLANDS_0 in line and "read 2026-12-31" in line
    clean = io.StringIO()
    print_summary(_parse_card(clean_identity), file=clean)
    assert "Revoked certificate" not in clean.getvalue()


# ── the translations ─────────────────────────────────────────────────────────

NEW_MSGIDS = (
    "A certificate in the signature chain is on the list of revoked certificates built "
    "into this program. A revoked certificate does not by itself mean that the data is "
    "false, and the program does not know the date of the revocation, so it cannot tell "
    "whether the file was signed before or after it.",
    "Revoked certificate",
    "  Revoked certificate",
    "Revoked Certificates (built-in list)",
    SCOPE_NOTE,
    "This is a technical check made by this program, not an official or legal "
    "verification. Certificate revocation is checked only against the list built into "
    "this version of the program, which may be out of date.",
)


@pytest.mark.parametrize("code", sorted(
    p.name for p in (__import__("pathlib").Path(__file__).resolve().parents[2]
                     / "locale").iterdir() if p.is_dir()))
def test_every_catalog_translates_the_revocation_sentences(code):
    """None of the sentences that tell the truth about revocation is left in English
    (and none still says revocation is "not checked")."""
    import pathlib
    po = (pathlib.Path(__file__).resolve().parents[2] / "locale" / code
          / "LC_MESSAGES" / "tacho.po").read_text(encoding="utf-8")
    for msgid in NEW_MSGIDS:
        marker = f'msgid "{msgid}"\nmsgstr "'
        assert marker in po, (code, msgid[:40])
        msgstr = po.split(marker, 1)[1].split('"\n', 1)[0]
        assert msgstr and msgstr != msgid, (code, msgid[:40])
    assert 'msgid "Certificate revocation is not checked' not in po
    assert "revocation not checked." not in po


# ── the window ───────────────────────────────────────────────────────────────

@pytest.fixture
def explorer(monkeypatch):
    import os
    if not os.environ.get("DISPLAY"):
        pytest.skip("needs a display")
    from tests.unit.test_gui_summary_default import close, new_explorer
    app = new_explorer(monkeypatch)
    try:
        yield app
    finally:
        close(app)


def test_the_window_shows_the_revoked_certificate_in_file_info_overview_and_tree(
        explorer, revoked_card, clean_identity):
    import app.i18n as i18n
    from tests.unit.test_gui_accessibility import _find_node
    from tests.unit.test_gui_summary_default import open_file, summary_rows

    open_file(explorer, revoked_card, path="/data/revoked.ddd")
    info = explorer._build_file_info(revoked_card)
    assert info[i18n._("Integrity")] == "Not all signatures checked"
    assert "list of revoked certificates" in info[i18n._("Revoked certificate")]
    rows = {row[0]: row[1] for row in summary_rows(explorer)}
    assert rows[i18n._("  Revoked certificate")] == f"Netherlands {NETHERLANDS_0}"
    node = _find_node(explorer, i18n._("Revoked Certificates (built-in list)"))
    assert node is not None
    explorer.tree.selection_set(node)
    explorer.update()
    assert explorer.table.note_lbl.cget("text") == SCOPE_NOTE
    shown = [list(explorer.table.tv.item(iid, "values"))
             for iid in explorer.table.tv.get_children()]
    assert any(NETHERLANDS_0 in " ".join(map(str, row)) for row in shown)

    clean = _parse_card(clean_identity)
    open_file(explorer, clean, path="/data/clean.ddd")
    assert i18n._("Revoked certificate") not in explorer._build_file_info(clean)
    assert i18n._("  Revoked certificate") not in [r[0] for r in summary_rows(explorer)]
    assert _find_node(explorer, i18n._("Revoked Certificates (built-in list)")) is None


def test_the_window_label_is_translated(explorer, revoked_card):
    import app.i18n as i18n
    try:
        assert i18n.install("it") == "it"
        explorer.current_file = "/data/revoked.ddd"
        info = explorer._build_file_info(revoked_card)
        # The sentence is the exports' English one (a technical detail); the label is Italian.
        assert "list of revoked certificates" in info["Certificato revocato"]
        assert i18n._(SCOPE_NOTE) == (
            "Controllo tecnico, non verifica ufficiale; revoca dei certificati "
            "controllata solo in base all'elenco incorporato in questa versione.")
    finally:
        i18n.install(i18n.DEFAULT_LANGUAGE)
