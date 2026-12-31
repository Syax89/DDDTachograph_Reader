"""GUI-INTEGRITY-PLAIN: the integrity warning starts with plain sentences.

The warning used to be a list of English diagnostics (TREP, EF, MSCA→VU,
ERCA) inside an otherwise translated window. Now it opens with one plain,
translated sentence per kind of problem, then the scope note (a technical
check by this program, not an official one, revocation checked against the
list built into the version), and only
then the technical list. The signature sentences and the note were agreed
with the compliance review; in particular a certificate chain that does not
validate reads "could not be checked", never "altered".
"""
import pytest

import app.i18n as i18n
from app.gui_explorer_status import (
    StatusMixin,
    _KIND_INCOMPLETE,
    _KIND_MISMATCH,
    _KIND_UNCHECKED,
    _integrity_message,
)

INCOMPLETE = "Part of the file could not be read or is missing."
MISMATCH = "Some data does not match its digital signature"
UNCHECKED = "Some digital signatures could not be checked"
NOTE = ("This is a technical check made by this program, not an official or "
        "legal verification. Certificate revocation is checked only against "
        "the list built into this version of the program, which may be out of date.")


class _Banner:
    def config(self, **_kwargs):
        pass

    configure = config


class _Probe(StatusMixin):
    """Just enough of the window for ``_check_integrity`` to run headless."""

    def __init__(self):
        self.integrity_banner = _Banner()
        self.shown = []

    def _warn_when_idle(self, title, message, kind="showwarning"):
        self.shown.append((kind, title, message))

    def _release_banner_focus(self):
        pass


def _kinds_and_message(data, monkeypatch):
    import app.gui_explorer_status as status
    monkeypatch.setattr(status, "_icon", lambda *_a, **_k: None)
    probe = _Probe()
    probe._check_integrity(data, "/x/file.ddd")
    assert probe.shown, "a warning was expected"
    return probe._integrity_kinds, probe.shown[-1][2]


def test_failed_card_signature_is_a_mismatch(monkeypatch):
    data = {"metadata": {"is_vu": False, "integrity_check": "EF Signature Verification Failed"},
            "ef_signature_verification": {
                "failed": 1, "total": 9,
                "ef_results": [{"tag": "0x0501", "status": "failed"}]}}
    kinds, message = _kinds_and_message(data, monkeypatch)
    assert _KIND_MISMATCH in kinds
    assert MISMATCH in message


def test_invalid_chain_is_unchecked_not_altered(monkeypatch):
    """Compliance: an invalid chain does not prove the data was altered."""
    data = {"metadata": {"is_vu": False, "integrity_check": "Invalid Certificate Chain"},
            "ef_signature_verification": {"failed": 0, "skipped": 0, "total": 9,
                                          "ef_results": [{"status": "verified"}]}}
    kinds, message = _kinds_and_message(data, monkeypatch)
    assert kinds == {_KIND_UNCHECKED}
    assert UNCHECKED in message
    assert MISMATCH not in message


def test_failed_vu_section_is_a_mismatch(monkeypatch):
    data = {"metadata": {"is_vu": True},
            "signature_verification": {"available": True, "msca_to_vu": True,
                                       "root_anchored": True, "all_treps_valid": False,
                                       "treps": [{"signature_valid": False}]}}
    kinds, _message = _kinds_and_message(data, monkeypatch)
    assert _KIND_MISMATCH in kinds


def test_unanchored_vu_chain_is_unchecked(monkeypatch):
    data = {"metadata": {"is_vu": True},
            "signature_verification": {"available": True, "msca_to_vu": False,
                                       "root_anchored": False, "all_treps_valid": True,
                                       "treps": [{"signature_valid": True}]}}
    kinds, _message = _kinds_and_message(data, monkeypatch)
    assert kinds == {_KIND_UNCHECKED}


def test_missing_data_is_incomplete(monkeypatch):
    data = {"metadata": {"is_vu": True, "decoder_failure_count": 2},
            "coverage": {"classifications": {"Unknown": 120}},
            "signature_verification": {"available": True, "msca_to_vu": True,
                                       "root_anchored": True, "all_treps_valid": True,
                                       "treps": [{"signature_valid": True}]}}
    kinds, message = _kinds_and_message(data, monkeypatch)
    assert kinds == {_KIND_INCOMPLETE}
    assert INCOMPLETE in message


def test_message_order_plain_then_note_then_details():
    message = _integrity_message(
        "HEADER\n\n", {_KIND_UNCHECKED, _KIND_INCOMPLETE, _KIND_MISMATCH},
        ["• EF data signatures: 1 failed verification"])
    positions = [message.index(text) for text in
                 (INCOMPLETE, MISMATCH, UNCHECKED, NOTE, "Technical details:",
                  "• EF data signatures")]
    assert message.startswith("HEADER\n\n")
    assert positions == sorted(positions)


def test_note_is_always_present_even_without_a_known_kind():
    message = _integrity_message("", set(), ["• x"])
    assert NOTE in message and message.endswith("Technical details:\n• x")


@pytest.mark.parametrize("code", ["it", "de", "fr"])
def test_plain_layer_is_translated(code):
    assert i18n.install(code) == code
    message = _integrity_message("", {_KIND_INCOMPLETE, _KIND_MISMATCH,
                                      _KIND_UNCHECKED}, ["• x"])
    for english in (INCOMPLETE, MISMATCH, UNCHECKED, NOTE, "Technical details:"):
        assert english not in message, (code, english)


# ── structural signature problems are "could not be checked" (review #60) ──

@pytest.mark.parametrize("reason", [
    "signature missing",                 # G1 VU (app/engine.py)
    "signature record missing",          # G2 VU (core/crypto/vu_signature.py)
    "multiple signature records",
    "signature record is not final",
])
def test_structural_trep_problem_is_unchecked_not_mismatch(monkeypatch, reason):
    data = {"metadata": {"is_vu": True},
            "signature_verification": {
                "available": True, "msca_to_vu": True, "root_anchored": True,
                "all_treps_valid": False,
                "treps": [{"trep": "0x02", "signature_valid": True},
                          {"trep": "0x03", "signature_valid": False, "reason": reason}]}}
    kinds, message = _kinds_and_message(data, monkeypatch)
    assert _KIND_MISMATCH not in kinds
    assert _KIND_UNCHECKED in kinds
    assert MISMATCH not in message
    assert reason in message, "the technical line names the structural reason"


def test_real_and_structural_trep_failures_are_both_reported(monkeypatch):
    data = {"metadata": {"is_vu": True},
            "signature_verification": {
                "available": True, "msca_to_vu": True, "root_anchored": True,
                "all_treps_valid": False,
                "treps": [{"trep": "0x02", "signature_valid": False},
                          {"trep": "0x03", "signature_valid": False,
                           "reason": "signature record missing"}]}}
    kinds, message = _kinds_and_message(data, monkeypatch)
    assert {_KIND_MISMATCH, _KIND_UNCHECKED} <= kinds
    assert "VU signatures: 1 TREP section(s) failed" in message
    assert "VU signatures: 1 TREP section(s) not checked (signature record missing)" in message


def test_incomplete_ef_pair_is_unchecked_not_mismatch(monkeypatch):
    """The verifier counts a missing EF signature record under ``failed``."""
    data = {"metadata": {"is_vu": False, "integrity_check": "EF Signature Verification Failed"},
            "ef_signature_verification": {
                "failed": 1, "total": 9,
                "ef_results": [{"tag": "0x0502", "status": "incomplete",
                                "reason": "missing signature"}]}}
    kinds, message = _kinds_and_message(data, monkeypatch)
    assert _KIND_MISMATCH not in kinds
    assert UNCHECKED in message and MISMATCH not in message


def test_failed_count_without_details_claims_no_mismatch(monkeypatch):
    data = {"metadata": {"is_vu": False, "integrity_check": "EF Signature Verification Failed"},
            "ef_signature_verification": {"failed": 2, "total": 9}}
    kinds, _message = _kinds_and_message(data, monkeypatch)
    assert _KIND_MISMATCH not in kinds
    assert _KIND_UNCHECKED in kinds


def test_incomplete_ef_shows_its_cause_and_is_not_counted_as_failed(monkeypatch):
    """Second review of #60: an incomplete EF must not appear as a failed check."""
    data = {"metadata": {"is_vu": False, "integrity_check": "EF Signature Verification Failed"},
            "ef_signature_verification": {
                "failed": 2, "total": 9,
                "ef_results": [
                    {"tag": "0x0501", "status": "failed"},
                    {"tag": "0x0502", "status": "incomplete",
                     "reason": "missing signature"}]}}
    kinds, message = _kinds_and_message(data, monkeypatch)
    assert {_KIND_MISMATCH, _KIND_UNCHECKED} <= kinds
    assert "EF data signatures: 1 failed verification" in message
    assert "EF data signatures: 1 not checked (missing signature)" in message
    assert "2 failed verification" not in message


def test_only_incomplete_efs_never_say_failed_verification(monkeypatch):
    data = {"metadata": {"is_vu": False, "integrity_check": "EF Signature Verification Failed"},
            "ef_signature_verification": {
                "failed": 1, "total": 9,
                "ef_results": [{"tag": "0x0502", "status": "incomplete",
                                "reason": "duplicate data"}]}}
    _kinds, message = _kinds_and_message(data, monkeypatch)
    assert "failed verification" not in message
    assert "1 not checked (duplicate data)" in message


def test_vu_key_unavailable_reason_is_unchecked(monkeypatch):
    """Once the core reports the missing VU key as a reason (requested from the
    crypto owners), the GUI already treats it as "not checked"."""
    data = {"metadata": {"is_vu": True},
            "signature_verification": {
                "available": True, "msca_to_vu": True, "root_anchored": True,
                "all_treps_valid": False,
                "treps": [{"trep": "0x02", "signature_valid": False,
                           "reason": "VU public key not available"}]}}
    kinds, message = _kinds_and_message(data, monkeypatch)
    assert _KIND_MISMATCH not in kinds
    assert MISMATCH not in message
    assert ("VU signatures: 1 TREP section(s) not checked "
            "(VU public key not available)") in message
    assert "signature record" not in message, "a missing key is not a missing record"
