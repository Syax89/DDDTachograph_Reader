"""What the integrity check found, and the one signature verdict built from it.

Pure functions (no Tk), shared by the window and the PDF report:

* :func:`integrity_findings` returns the kinds of problem found (incomplete,
  mismatch, unchecked) with the technical bullets of the integrity window;
* :func:`signature_category` reduces those kinds to one of four categories,
  and :func:`category_label` gives the category's words.

The label at the top of the window, the Integrity row of File Info, the Status
row of the overview and the PDF all show :func:`category_label`, so they can
never disagree with the plain sentences of the integrity window, which come
from the same kinds. The four labels and :data:`SCOPE_NOTE` were agreed with
the compliance review (DDD Normativa); a change of wording goes through them.
"""
from app.gui_text import _envelope_notice, _header_notice, _integrity_bullets
from app.i18n import _
from core.crypto.revocation import describe as describe_revoked
from core.utils.decode_budget import describe as describe_decoded_data_limit, limit_name
from core.utils.report_format import (
    VERDICT_PARTIAL,
    VERDICT_VERIFIED,
    integrity_verdict,
)

KIND_INCOMPLETE = "incomplete"
KIND_MISMATCH = "mismatch"
KIND_UNCHECKED = "unchecked"
#: A certificate of the chain is on the list of revoked certificates built into
#: the program. It is never a category of its own: the file is *not all
#: signatures checked* (the signatures cannot be placed before or after a
#: revocation whose date nobody publishes), and this kind adds its own plain
#: sentence to the window.
KIND_REVOKED = "revoked"

#: The four signature verdicts. Three are the kinds of problem; "verified"
#: means none of them was found.
CATEGORY_MISMATCH = KIND_MISMATCH
CATEGORY_INCOMPLETE = KIND_INCOMPLETE
CATEGORY_UNCHECKED = KIND_UNCHECKED
CATEGORY_VERIFIED = "verified"

#: Most serious first: a file in several categories is labelled by the first.
#: A mismatch is the only case where the data contradict a signature.
SEVERITY = (CATEGORY_MISMATCH, CATEGORY_INCOMPLETE, CATEGORY_UNCHECKED)

#: English msgids of the labels; the window translates them, the PDF (English)
#: prints them as they are. "Not all signatures checked", not "Signatures not
#: checked": the category also covers a file where most signatures were checked.
CATEGORY_LABELS = {
    CATEGORY_MISMATCH: "Signature mismatch",
    CATEGORY_INCOMPLETE: "Data incomplete",
    CATEGORY_UNCHECKED: "Not all signatures checked",
    CATEGORY_VERIFIED: "Signatures verified",
}

#: The fixed note next to the verdict in File Info and in the PDF. The short
#: form of the scope sentence of the integrity window. "Certificate revocation",
#: never "revocation" alone, which reads as the withdrawal of a driver card. The
#: program carries the list of revoked certificates the JRC published when this
#: version was made (core.crypto.revocation); it looks nothing up on the network.
SCOPE_NOTE = ("Technical check, not an official verification; certificate "
              "revocation checked only against the list built into this version.")


def category_label(category):
    """The translated words for *category*."""
    return _(CATEGORY_LABELS[category])


def signature_category(data):
    """The one signature verdict for *data*: a ``CATEGORY_*`` value."""
    kinds, _warnings, _notices = integrity_findings(data)
    for category in SEVERITY:
        if category in kinds:
            return category
    return CATEGORY_VERIFIED


def _ef_crypto_failures(efv):
    """EF signatures that were computed and did not match.

    The verifier's ``failed`` counter also includes "incomplete" pairs (data or
    signature record missing or duplicated). Without per-EF results the count
    cannot be split, so nothing is claimed to be a mismatch.
    """
    return sum(1 for result in efv.get("ef_results") or []
               if result.get("status") == "failed")


def technical_reason(data):
    """Why the signatures are not verified, in English, for a technical bullet.

    The detailed wording the window used as its label before the four
    categories; it is kept, untranslated like every technical bullet, where a
    bullet must name the reason.
    """
    meta = data.get("metadata") or {}
    integrity = meta.get("integrity_check", "")
    efv = data.get("ef_signature_verification") or {}
    sv = data.get("signature_verification") or {}

    if data.get("certificate_revoked") or sv.get("certificate_revoked"):
        return "a certificate of the chain is on the list of revoked certificates"
    profile = data.get("certificate_profile_problems") or sv.get("certificate_profile_problems")
    profile_reason = ("a certificate of the chain lacks an element of its profile: "
                      + "; ".join(profile)) if profile else ""

    if meta.get("is_vu") is True:
        sv_ok = sv.get("all_treps_valid") is True
        vu_chain_ok = sv.get("msca_to_vu") is True
        if integrity.startswith("Invalid Certificate Chain"):
            return "Certificate chain invalid"
        if integrity.startswith("Error") or meta.get("parse_error"):
            return "Verification error"
        if sv.get("certificate_dates_invalid"):
            return "a certificate was not valid when the download was signed"
        if profile_reason:
            return profile_reason
        if sv_ok and sv.get("embedded_cards_unverified"):
            # Only when the VU's own signatures hold: a card image that is not
            # verified must not hide a failed signature or a broken chain.
            return "a card image relayed through the vehicle unit is not verified"
        if sv_ok and meta.get("decoded_data_limit"):
            # The signatures check out over the raw bytes, but the data
            # shown stops where decoding stopped: never "verified" alone.
            return ("signatures valid, decoding stopped at the "
                    + limit_name(meta["decoded_data_limit"]))
        if sv_ok and vu_chain_ok and sv.get("root_anchored"):
            if sv.get("unsigned_bytes"):
                return "bytes outside every signed section"
            return "VU signatures verified (root anchored)"
        if sv_ok and vu_chain_ok:
            return "VU TREP signatures verified (chain partial)"
        if sv_ok:
            return "VU TREP signatures valid (chain unverified)"
        if integrity.startswith("Partial"):
            return "Partial verification"
        if "Missing ERCA" in integrity:
            return "ERCA root not available"
        if "Incomplete" in integrity:
            return "Incomplete certificates"
        if "Error" in integrity:
            return "Verification error"
        return integrity or "N/A"

    verdict = integrity_verdict(data)
    if verdict == VERDICT_VERIFIED:
        return "All signatures verified"
    if efv.get("failed", 0):
        return "Signature mismatch"
    if efv.get("skipped", 0):
        return "EF signatures incomplete"
    if "Invalid" in integrity:
        return "Certificate chain invalid"
    if profile_reason:
        return profile_reason
    if "anchor" in integrity.lower() or "Missing ERCA" in integrity:
        return "Certificate chain not anchored to a trusted root"
    if "not trusted" in integrity:
        return "Card signing key not trusted"
    if "EF Signature Verification Failed" in integrity:
        return "EF signature verification failed"
    if "Error" in integrity:
        return "Verification error"
    if efv.get("unsigned_records") or efv.get("missing_core_efs"):
        return "EF signatures incomplete"
    if efv.get("untrusted_generations"):
        return "Card signing key not trusted"
    if not (efv.get("ef_results") or []):
        return "No EF signatures verified"
    if verdict == VERDICT_PARTIAL and meta.get("decoded_data_limit"):
        return "decoding stopped at the " + limit_name(meta["decoded_data_limit"])
    if verdict == VERDICT_PARTIAL:
        return "Partial verification"
    if "Incomplete" in integrity:
        return "Incomplete certificates"
    if integrity.startswith(("Verified", "Partial")):
        return "EF signatures incomplete"
    return integrity or "N/A"


def integrity_findings(data):
    """``(kinds, warnings, notices)`` of the integrity check of *data*.

    *kinds* is the set of ``KIND_*`` problems found, *warnings* the technical
    bullets (English, as every catalog header states for parser diagnostics)
    and *notices* the bullets that describe the file's form, not a problem.
    """
    meta = data.get("metadata", {})
    warnings = []
    kinds = set()

    trep = meta.get("trep_report") or {}
    if trep and trep.get("is_partial"):
        kinds.add(KIND_INCOMPLETE)
        warnings.append(
            f"• Download completeness: "
            f"{trep.get('mandatory_ok', 0)}/{trep.get('mandatory_total', 0)} "
            f"mandatory section(s) read ({trep.get('completeness_pct', 0)}%)")
        missing = trep.get("mandatory_missing") or []
        if missing:
            warnings.append(
                "• Missing mandatory section(s): "
                + ", ".join(t["name"] for t in missing))
        suspect = trep.get("decoded_suspect") or []
        if suspect:
            warnings.append(
                "• Corrupted/implausible section(s) (data discarded): "
                + ", ".join(t["name"] for t in suspect))
        if not trep.get("complete_walk", True):
            # Single source: the bullet text (including the schema-violation
            # explanation) comes from _integrity_bullets, which the tests
            # call too. A walk that consumed every byte but found a section
            # whose array list differs from Appendix 7 must say THAT.
            shared, _notices = _integrity_bullets(data)
            structure = [b for b in shared
                         if "schema violation" in b
                         or "did not reach the end of file" in b]
            if structure:
                warnings.extend(b for b in structure if b not in warnings)
            else:
                warnings.append(
                    "• The structural walk did not reach the end of file")

    cut = meta.get("truncated_record")
    if isinstance(cut, dict):
        # A card download cut short inside a record (issue #55): the records
        # after it are not in the file at all.
        kinds.add(KIND_INCOMPLETE)
        warnings.append(
            f"• Download cut short inside record {cut.get('tag', '?')} at offset "
            f"{cut.get('offset', '?')}: every record after it is missing"
            + ("; the complete records before the cut are shown"
               if cut.get("records_decoded") else ""))

    limit = meta.get("decoded_data_limit")
    if isinstance(limit, dict):
        kinds.add(KIND_INCOMPLETE)
        warnings.append("• " + describe_decoded_data_limit(limit))

    salvaged = meta.get("salvage_recovered")
    if salvaged:
        kinds.add(KIND_INCOMPLETE)
        warnings.append(
            "• Data recovered from damaged regions (low confidence): "
            + ", ".join(salvaged))

    for pw in meta.get("parse_warnings") or []:
        if isinstance(pw, dict):
            kinds.add(KIND_INCOMPLETE)
            warnings.append(
                f"• Parsing phase '{pw.get('phase', '?')}' failed: "
                f"{pw.get('message', 'unknown error')} "
                f"(partial data shown)")

    heuristic = meta.get("heuristic_fields") or {}
    if heuristic:
        kinds.add(KIND_INCOMPLETE)
        sections = ", ".join(sorted(heuristic.keys()))
        warnings.append(
            f"• Some values were recovered heuristically (low "
            f"confidence), not by deterministic spec parsing: {sections}")

    cov_report = data.get("coverage") or {}

    # Cryptographic validation: how much of the decoded data is signature-
    # verified vs. not (more meaningful than raw byte coverage).
    sv = data.get("signature_verification") or {}
    treps = sv.get("treps") or []
    if treps:
        # Reuse the verifier's own accounting (app/engine.py for G1,
        # core/crypto/vu_signature.py for G2). TREP 0x11/0x14 sensor
        # sections carry signature_valid=None ("signature not applicable")
        # and must not be recounted over len(treps): doing so produced a
        # spurious warning on a fully verified G1 VU download.
        if not sv.get("all_treps_valid"):
            kinds.add(KIND_UNCHECKED)
            warnings.append(
                f"• VU sections validated: "
                f"{sv.get('summary') or 'not all sections were validated'}")
    elif sv.get("available") is False:
        kinds.add(KIND_UNCHECKED)
        warnings.append(
            "• VU sections validated: 0 — signatures could not be "
            "verified (VU public key unavailable)")

    efv = data.get("ef_signature_verification") or {}
    ef_results = efv.get("ef_results") or []
    if ef_results:
        ef_ok = sum(1 for e in ef_results if e.get("status") == "verified")
        ef_total = len(ef_results)
        if ef_ok < ef_total:
            kinds.add(KIND_UNCHECKED)
            warnings.append(
                f"• Card data validated: {ef_ok}/{ef_total} EF "
                f"signature(s) verified; {ef_total - ef_ok} NOT validated")

    unknown = cov_report.get("classifications", {}).get("Unknown", 0)
    if unknown > 0:
        kinds.add(KIND_INCOMPLETE)
        warnings.append(
            f"• {unknown:,} bytes classified as Unknown (unparseable)")

    uncovered = cov_report.get("uncovered_ranges") or []
    if uncovered:
        kinds.add(KIND_INCOMPLETE)
        warnings.append(
            f"• {len(uncovered)} uncovered byte range(s) in the file")

    decoder_failures = meta.get("decoder_failure_count", 0)
    if decoder_failures > 0:
        kinds.add(KIND_INCOMPLETE)
        warnings.append(
            f"• {decoder_failures} decoder(s) failed during parsing")

    revoked = data.get("certificate_revoked") or sv.get("certificate_revoked") or []
    if revoked:
        kinds.update({KIND_UNCHECKED, KIND_REVOKED})
        read_on = next((m.get("list_read_on") for m in revoked if m.get("list_read_on")), "")
        warnings.append(
            "• Certificate revocation: "
            + "; ".join(describe_revoked(match) for match in revoked)
            + " is on the list of revoked certificates built into this version"
            + (f" (JRC site, read {read_on})" if read_on else "")
            + ". The list gives no date of revocation, so the program cannot tell"
            " whether the file was signed before or after it; the signatures"
            " are not shown to be wrong")

    profile = (data.get("certificate_profile_problems")
               or sv.get("certificate_profile_problems") or [])
    if profile:
        kinds.add(KIND_UNCHECKED)
        warnings.append(
            "• Certificate profile: " + "; ".join(profile)
            + ". A certificate of the chain lacks an element every certificate of the"
            " profile has, so the chain is not taken as verified; the signatures"
            " are not shown to be wrong")

    integrity = meta.get("integrity_check", "")
    if "Error" in integrity:
        kinds.add(KIND_UNCHECKED)
        warnings.append(f"• Integrity check: {integrity}")
    elif "Incomplete" in integrity:
        kinds.add(KIND_UNCHECKED)
        warnings.append(f"• Certificate chain: {integrity}")

    ef_failed = efv.get("failed", 0)
    if ef_failed:
        # ``failed`` also counts EFs whose data or signature record is
        # missing or duplicated ("incomplete"): those could not be
        # checked, they did not fail a check. Only a signature that was
        # computed and did not match is a mismatch, and each group gets
        # its own technical line (the incomplete one names the cause).
        crypto_failed = _ef_crypto_failures(efv)
        incomplete = [r for r in efv.get("ef_results") or []
                      if r.get("status") == "incomplete"]
        if crypto_failed:
            kinds.add(KIND_MISMATCH)
            warnings.append(
                f"• EF data signatures: {crypto_failed} failed verification")
        if incomplete:
            kinds.add(KIND_UNCHECKED)
            causes = ", ".join(sorted({str(r.get("reason") or "incomplete")
                                       for r in incomplete}))
            warnings.append(
                f"• EF data signatures: {len(incomplete)} not checked "
                f"({causes})")
        unexplained = ef_failed - crypto_failed - len(incomplete)
        if unexplained > 0:
            # A counter without per-EF results: report the number as
            # the verifier gave it, without claiming a mismatch.
            kinds.add(KIND_UNCHECKED)
            warnings.append(
                f"• EF data signatures: {unexplained} failed or "
                f"incomplete (no per-EF details)")
    ef_skipped = efv.get("skipped", 0)
    if ef_skipped:
        kinds.add(KIND_UNCHECKED)
        warnings.append(
            f"• Card data signatures: {ef_skipped} EF signature(s) not checked")
    verdict = integrity_verdict(data)
    if (meta.get("is_vu") is not True and verdict != VERDICT_VERIFIED
            and not ef_failed and not ef_skipped):
        kinds.add(KIND_UNCHECKED)
        warnings.append(f"• Card integrity: {technical_reason(data)}")

    if sv.get("available") and not sv.get("msca_to_vu"):
        kinds.add(KIND_UNCHECKED)
        warnings.append("• VU signature: MSCA→VU chain NOT verified")
    if sv.get("available") and not sv.get("root_anchored"):
        kinds.add(KIND_UNCHECKED)
        warnings.append("• VU signature: root ERCA key absent (not anchored)")
    # A TREP verdict of False with a ``reason`` was not checked (signature
    # record missing, duplicated or not last, VU key not available,
    # signature not usable); one without a reason is an ECDSA/RSA check
    # that really failed.
    trep_false = [t for t in (sv.get("treps") or [])
                  if t.get("signature_valid") is False]
    trep_failed = sum(1 for t in trep_false if not t.get("reason"))
    trep_structural = [t for t in trep_false if t.get("reason")]
    if trep_failed:
        kinds.add(KIND_MISMATCH)
        warnings.append(f"• VU signatures: {trep_failed} TREP section(s) failed")
    if trep_structural:
        kinds.add(KIND_UNCHECKED)
        reasons = ", ".join(sorted({str(t["reason"]) for t in trep_structural}))
        warnings.append(
            f"• VU signatures: {len(trep_structural)} TREP section(s) "
            f"not checked ({reasons})")

    # A verdict that is not "verified" must show in the window as well as in
    # the label: when no bullet above explains it (a vehicle unit with bytes
    # outside every signed section, a certificate not valid at the download,
    # a chain the integrity text alone calls invalid), it is a signature that
    # was not checked, and the bullet names the reason.
    if verdict != VERDICT_VERIFIED and not kinds & {KIND_MISMATCH, KIND_UNCHECKED}:
        kinds.add(KIND_UNCHECKED)
        warnings.append(f"• Signature verdict: {technical_reason(data)}")

    # A card image relayed through the vehicle unit gets ONE informational
    # bullet: it is the standard card plus the transfer header, not damage.
    # It is kept apart from the real warnings so a healthy file is never
    # announced as a warning.
    notices = [note for note in (_envelope_notice(data), _header_notice(data)) if note]
    return kinds, warnings, notices
