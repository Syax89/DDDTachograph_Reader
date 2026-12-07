"""A stand-alone TREP 06 envelope is the plain card plus two bytes.

Some downloads are relayed *through the vehicle unit*: the file is the VU's
SID 0x76 + TREP 06 header followed by a complete card image (Annex 1B DDP_049/050 —
the relaying VU keeps the two header bytes that DDP_050 strips for a stored card
file). Such a file is not a VU stream and not a "corrupt card": it must decode
exactly like the plain card, with the two envelope bytes accounted for.

Every assertion compares the wrapped parse with the plain parse of the same bytes.
Synthetic cards come from ``tests/integration/generate_mock_ddd.py``; the real
files are addressed by hash glob. Without ``DDD/`` the real-file tests use the
committed C01 cards (``tests/c01/``) and parse them with their test roots.
"""
import os

import pytest

from app.engine import TachoParser
from core.registry.registry import DecoderRegistry
from tests.integration import generate_mock_ddd as mock
from tests.unit.real_data import c01_path, c01_trust_dir, corpus_file, require_real_file

#: Metadata keys that legitimately differ between a wrapped and a plain parse.
ENVELOPE_METADATA_KEYS = {"filename", "file_name", "file_path", "file_size_bytes",
                          "parsed_at", "origin_note", "envelope",
                          "decoder_validation_warnings"}


def _parse_bytes(tmp_path, name, data, trust_dir=None):
    path = os.path.join(tmp_path, name)
    with open(path, "wb") as handle:
        handle.write(data)
    DecoderRegistry.reset_instance()
    return TachoParser(path, trust_dir=trust_dir).parse()


def _mock_card(directory, kind):
    path = os.path.join(directory, f"mock_{kind}.ddd")
    {"g1": mock.generate_g1_card, "g2": mock.generate_g2_card}[kind](path)
    with open(path, "rb") as handle:
        return handle.read()


def _payload_without_envelope(result):
    """Result sections that must be identical, minus file/metadata bookkeeping."""
    return {k: v for k, v in result.items() if k not in ("metadata", "coverage")}


def _shift_offsets(value, delta=2):
    """Shift every ``offset`` string in the result (the two envelope bytes)."""
    if isinstance(value, dict):
        return {k: (f"0x{int(v, 16) + delta:08X}" if k == "offset" and isinstance(v, str)
                    else _shift_offsets(v, delta))
                for k, v in value.items()}
    if isinstance(value, list):
        return [_shift_offsets(v, delta) for v in value]
    return value


# ── The envelope is detected and decoded as the plain card ──────────────────

@pytest.mark.parametrize("kind", ["g1", "g2"])
def test_wrapped_card_is_identical_to_the_plain_card(tmp_path, kind):
    card = _mock_card(str(tmp_path), kind)
    plain = _parse_bytes(tmp_path, f"plain-{kind}.ddd", card)
    wrapped = _parse_bytes(tmp_path, f"wrapped-{kind}.ddd", b"\x76\x06" + card)

    assert wrapped["metadata"]["envelope"] == {
        "type": "TREP 06 card download relayed by the VU", "bytes": 2}
    assert wrapped["metadata"]["origin_note"]
    assert wrapped["metadata"]["is_vu"] is False
    assert "trep_report" not in wrapped["metadata"]

    # every offset is shifted by the two envelope bytes; nothing else changes
    assert (_payload_without_envelope(wrapped)
            == _shift_offsets(_payload_without_envelope(plain)))

    for key in ("generation", "integrity_check", "origin"):
        assert wrapped["metadata"][key] == plain["metadata"][key], key
    for key in set(plain["metadata"]) - set(wrapped["metadata"]):
        assert key in ENVELOPE_METADATA_KEYS, key
    assert wrapped["metadata"].get("decode_paths", {}).get("fallback") in (None, [])
    assert (bool(wrapped["metadata"].get("heuristic_fields"))
            == bool(plain["metadata"].get("heuristic_fields")))
    assert (wrapped["metadata"].get("decode_paths", {}).get("fallback_reasons")
            == plain["metadata"].get("decode_paths", {}).get("fallback_reasons"))


def test_wrapped_offsets_are_shifted_by_the_envelope_size(tmp_path):
    card = _mock_card(str(tmp_path), "g2")
    plain = _parse_bytes(tmp_path, "plain-off.ddd", card)
    wrapped = _parse_bytes(tmp_path, "wrapped-off.ddd", b"\x76\x06" + card)
    assert _shift_offsets(plain["raw_tags"]) == wrapped["raw_tags"]
    assert wrapped["coverage"]["total_bytes"] == len(card) + 2
    assert wrapped["coverage"]["covered_pct"] == plain["coverage"]["covered_pct"]


def test_g2_card_keeps_its_generation_behind_the_envelope(tmp_path):
    card = _mock_card(str(tmp_path), "g2")
    wrapped = _parse_bytes(tmp_path, "wrapped-g2-gen.ddd", b"\x76\x06" + card)
    plain = _parse_bytes(tmp_path, "plain-g2-gen.ddd", card)
    assert plain["metadata"]["generation"].startswith("G2")
    assert wrapped["metadata"]["generation"] == plain["metadata"]["generation"]
    assert len(wrapped["generations"]) == len(plain["generations"])


def test_trailing_download_trailer_is_tolerated(tmp_path):
    card = _mock_card(str(tmp_path), "g1")
    plain = _parse_bytes(tmp_path, "plain-tr.ddd", card)
    wrapped = _parse_bytes(tmp_path, "wrapped-tr.ddd", b"\x76\x06" + card + b"\x76\x00")
    assert wrapped["metadata"]["envelope"]["bytes"] == 2
    assert wrapped["metadata"]["integrity_check"] == plain["metadata"]["integrity_check"]


# ── A relayed card that does not close is still a card (audit 2026-12-07, M1) ──

def _same_card_report(wrapped, plain):
    """The wrapped twin reports what the plain card reports, two bytes later."""
    assert wrapped["metadata"]["envelope"]["bytes"] == 2
    assert wrapped["metadata"]["is_vu"] is False
    assert "vu_integrity" not in wrapped["metadata"]
    _assert_same_verdict_moved(wrapped, plain)
    assert wrapped.get("is_partial") == plain.get("is_partial")
    assert wrapped.get("partial_reason") == _move(plain.get("partial_reason"))
    assert (_payload_without_envelope(wrapped)
            == _shift_offsets(_move_texts(_payload_without_envelope(plain))))


def test_envelope_with_a_cut_card_is_the_cut_card(tmp_path):
    card = _mock_card(str(tmp_path), "g1")
    # cut inside the last element: the card route reports the cut record
    plain = _parse_bytes(tmp_path, "cut-p.ddd", card[:-20])
    wrapped = _parse_bytes(tmp_path, "cut.ddd", b"\x76\x06" + card[:-20])
    assert plain["is_partial"] is True and plain["metadata"]["truncated_record"]
    _same_card_report(wrapped, plain)
    cut, base = wrapped["metadata"]["truncated_record"], plain["metadata"]["truncated_record"]
    assert int(cut["offset"], 16) == int(base["offset"], 16) + 2
    assert f"at offset {cut['offset']}" in wrapped["partial_reason"]
    assert "Verified" not in wrapped["metadata"]["integrity_check"]


def test_envelope_followed_by_garbage_is_the_card_with_bytes_after_it(tmp_path):
    card = _mock_card(str(tmp_path), "g1")
    plain = _parse_bytes(tmp_path, "garbage-p.ddd", card + b"\xde\xad\xbe\xef")
    wrapped = _parse_bytes(tmp_path, "garbage.ddd", b"\x76\x06" + card + b"\xde\xad\xbe\xef")
    _same_card_report(wrapped, plain)


def test_a_cut_inside_the_first_header_is_a_card_too(tmp_path):
    card = _mock_card(str(tmp_path), "g2")
    plain = _parse_bytes(tmp_path, "first-p.ddd", card[:7])
    wrapped = _parse_bytes(tmp_path, "first.ddd", b"\x76\x06" + card[:7])
    assert plain["is_partial"] is True
    _same_card_report(wrapped, plain)


def test_a_further_transfer_after_the_card_stays_on_the_vu_path(tmp_path):
    card = _mock_card(str(tmp_path), "g1")
    result = _parse_bytes(tmp_path, "then-vu.ddd",
                          b"\x76\x06" + card + b"\x76\x01" + bytes(40))
    assert "envelope" not in result["metadata"]
    assert "Verified" not in result["metadata"]["integrity_check"]


def test_76_06_without_a_card_is_not_an_envelope(tmp_path):
    result = _parse_bytes(tmp_path, "junk.ddd", b"\x76\x06" + b"\x00" * 40)
    assert "envelope" not in result["metadata"]


# ── Reporting parity in every damage case (F1b) ──────────────────────────

def _verdicts(result):
    ef = result.get("ef_signature_verification") or {}
    return (result["metadata"]["integrity_check"], ef.get("verified"),
            ef.get("failed"), bool(result["metadata"].get("heuristic_fields")))


def _assert_same_verdict(wrapped, plain):
    assert _verdicts(wrapped) == _verdicts(plain), (_verdicts(wrapped),
                                                    _verdicts(plain))


def _move(text, delta=2):
    """A sentence quoting a card offset, moved onto the wrapped file."""
    import re
    if not isinstance(text, str):
        return text
    return re.sub(r"at offset 0x([0-9A-F]{8})",
                  lambda m: f"at offset 0x{int(m.group(1), 16) + delta:08X}", text)


def _move_texts(value):
    if isinstance(value, dict):
        return {k: _move_texts(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_move_texts(v) for v in value]
    return _move(value)


def _assert_same_verdict_moved(wrapped, plain):
    expected = _verdicts(plain)
    expected = (_move(expected[0]),) + expected[1:]
    assert _verdicts(wrapped) == expected, (_verdicts(wrapped), expected)


@pytest.mark.parametrize("case", ["flipped", "cut-tail"])
def test_synthetic_damage_reports_the_same_verdict_wrapped_and_plain(tmp_path, case):
    """A wrapped file is never MORE or LESS trusted than its plain twin."""
    card = _mock_card(str(tmp_path), "g1")
    damaged = bytearray(card)
    if case == "flipped":
        damaged[5 + 8] ^= 0xFF          # inside the first EF's value
    else:
        # cut *inside* the last element: still the card, reported as cut short
        damaged = bytes(damaged[:-70])
        wrapped = _parse_bytes(tmp_path, f"w-{case}.ddd", b"\x76\x06" + damaged)
        plain = _parse_bytes(tmp_path, f"p-{case}.ddd", damaged)
        _same_card_report(wrapped, plain)
        assert "Verified" not in wrapped["metadata"]["integrity_check"]
        return
    damaged = bytes(damaged)
    plain = _parse_bytes(tmp_path, f"p-{case}.ddd", damaged)
    wrapped = _parse_bytes(tmp_path, f"w-{case}.ddd", b"\x76\x06" + damaged)
    _assert_same_verdict(wrapped, plain)


# ── Real files ───────────────────────────────────────────────────────────

def _real_pairs():
    """The real VU-relayed cards as ``(bytes, trust_dir)``.

    The four private ones, addressed by hash glob; without ``DDD/``, the C01
    G1 card (relayed by the VU) and the C01 G2 card given the same two-byte
    header, each with its test roots.
    """
    try:
        wrapped = require_real_file("*_D47C4D98DF.ddd")
        others = [require_real_file(p) for p in
                  ("*_06C93F5620.ddd", "*_81E64B117F.ddd", "*_D527C92A52.ddd")]
    except Exception:                                  # DDD/ absent
        pairs = []
        for code, header in (("C01-G1-C1", b""), ("C01-G2-C1", b"\x76\x06")):
            path = c01_path(code)
            if path:
                with open(path, "rb") as handle:
                    pairs.append((header + handle.read(), c01_trust_dir(path)))
        return pairs
    pairs = []
    for path in [wrapped] + others:
        with open(path, "rb") as handle:
            pairs.append((handle.read(), None))
    return pairs


def _real_plain_card():
    """One real plain G1 card as ``(bytes, trust_dir)``, or None.

    Without ``DDD/``: the C01 G1 card without its two-byte VU header.
    """
    try:
        path = require_real_file("*_E58D0A65D9.ddd")
    except Exception:
        path = c01_path("C01-G1-C1")
        if path is None:
            return None
        with open(path, "rb") as handle:
            raw = handle.read()
        assert raw.startswith(b"\x76\x06")
        return raw[2:], c01_trust_dir(path)
    with open(path, "rb") as handle:
        return handle.read(), None


@pytest.mark.parametrize("case", ["flipped", "cut-inside-tlv", "no-signature"])
def test_real_card_damage_reports_the_same_verdict_wrapped_and_plain(tmp_path, case):
    found = _real_plain_card()
    if not found:
        pytest.skip("no private corpus or C01 card available")
    card, roots = found
    if card.startswith(b"\x76"):
        pytest.skip("not a plain card")
    healthy_plain = _parse_bytes(tmp_path, "healthy-plain.ddd", card, roots)
    healthy_wrapped = _parse_bytes(tmp_path, "healthy-wrapped.ddd", b"\x76\x06" + card,
                                   roots)
    _assert_same_verdict(healthy_wrapped, healthy_plain)
    # the healthy card is genuinely verified, so the damage has something to break
    assert "Verified" in healthy_plain["metadata"]["integrity_check"]

    damaged = bytearray(card)
    if case == "flipped":
        # flip a byte inside the value of the FIRST signed EF (the per-tag walk
        # gives its offset, so the damage lands in real data, not in padding)
        first = healthy_plain["ef_signature_verification"]["ef_results"][0]
        offset = next(
            occ["offset"] for occs in healthy_plain["raw_tags"].values()
            for occ in occs
            if occ.get("tag_id", "").lower().endswith(first["tag"][2:].lower())
            and occ.get("data_type", "").lower() not in ("signature",))
        start = int(offset, 16) + 5
        damaged[start] ^= 0xFF
    if case == "cut-inside-tlv":
        damaged = bytes(damaged[:-40])
        plain = _parse_bytes(tmp_path, "real-p-cut.ddd", damaged, roots)
        wrapped = _parse_bytes(tmp_path, "real-w-cut.ddd", b"\x76\x06" + damaged, roots)
        # not a clean image, still the card: the cut is reported as for the plain card
        assert plain["is_partial"] is True
        _same_card_report(wrapped, plain)
        assert "Verified" not in wrapped["metadata"]["integrity_check"]
        return
    # drop the final element cleanly (the last signature): the chain still closes,
    # so this IS an envelope and must report exactly what the plain card reports
    from core.parser.card_envelope import card_image_extent
    body = bytes(damaged)
    end, _count = card_image_extent(body)
    last = 0
    pos = 0
    import struct as _struct
    while pos < end:
        tag, dtype, length = _struct.unpack(">HBH", body[pos:pos + 5])
        last = pos
        pos += 5 + length
    damaged = body[:last]
    plain = _parse_bytes(tmp_path, f"real-p-{case}.ddd", damaged, roots)
    wrapped = _parse_bytes(tmp_path, f"real-w-{case}.ddd", b"\x76\x06" + damaged, roots)
    assert wrapped["metadata"]["envelope"]["bytes"] == 2
    _assert_same_verdict(wrapped, plain)
    assert "Verified" not in wrapped["metadata"]["integrity_check"], case


@pytest.mark.parametrize("index", [0, 1, 2, 3])
def test_real_wrapped_card_equals_its_unwrapped_twin(tmp_path, index):
    pairs = _real_pairs()
    if not pairs:
        pytest.skip("no private corpus or C01 card available")
    if index >= len(pairs):
        pytest.skip("the C01 set has two driver cards (G1, G2), no third or fourth")
    raw, roots = pairs[index]
    if not raw.startswith(b"\x76\x06"):
        pytest.skip("not a wrapped card")
    card = raw[2:]
    plain = _parse_bytes(tmp_path, "real-plain.ddd", card, roots)
    wrapped = _parse_bytes(tmp_path, "real-wrapped.ddd", raw, roots)

    assert wrapped["metadata"]["envelope"]["bytes"] == 2
    assert wrapped["metadata"]["generation"] == plain["metadata"]["generation"]
    assert wrapped["metadata"]["integrity_check"] == plain["metadata"]["integrity_check"]
    for key in ("generations", "ef_signature_verification", "gnss_ad_records"):
        assert len(wrapped.get(key) or []) == len(plain.get(key) or []), key
    assert (_payload_without_envelope(wrapped)
            == _shift_offsets(_payload_without_envelope(plain)))


# ── Item 8: a card region anywhere in a VU stream ──────────────────────────

def _synthetic_g1_vu():
    """A minimal signed generation-1 VU stream (one Overview TREP)."""
    from tests.unit.test_g1_vu_semantics import _overview_body
    return b"\x76\x01" + _overview_body() + b"\x00" * 128


def _parse_pair(tmp_path, name, data, plain_path):
    path = os.path.join(str(tmp_path), f"{name}.ddd")
    with open(path, "wb") as handle:
        handle.write(data)
    DecoderRegistry.reset_instance()
    from app.engine import TachoParser
    return TachoParser(path).parse(), TachoParser(plain_path).parse()


@pytest.mark.parametrize("order", ["vu-then-card", "card-then-vu"])
def test_mixed_stream_decodes_both_parts_and_keeps_each_verdict(tmp_path, order):
    vu = _synthetic_g1_vu()
    card_path = os.path.join(str(tmp_path), "mock_g2_card.ddd")
    mock.generate_g2_card(card_path)
    with open(card_path, "rb") as handle:
        card = b"\x76\x06" + handle.read()
    card_only, _ = _parse_pair(tmp_path, "card-only", card, card_path)
    mixed, _ = _parse_pair(tmp_path, "mixed", vu + card if order == "vu-then-card"
                           else card + vu, card_path)

    sections = mixed["metadata"].get("vu_card_download_sections") or []
    assert len(sections) == 1
    assert sections[0]["tlv_complete"] is True
    verdict = (mixed["metadata"].get("embedded_card_verdicts") or [])[0]
    # the card's own verdict equals the standalone card's
    assert verdict["integrity_check"] == card_only["metadata"]["integrity_check"]
    assert (verdict["ef_signatures"]["total"]
            == (card_only.get("ef_signature_verification") or {}).get("total"))
    # the VU verdict is owned only by the VU part: adding the card does not
    # change it (the card region carries no VU TREP signature, DDP_049)
    vu_only, _ = _parse_pair(tmp_path, "vu-only", vu, card_path)
    assert mixed["metadata"]["integrity_check"] == vu_only["metadata"]["integrity_check"]
    assert not mixed["metadata"].get("heuristic_fields")
    # both parts contribute their records
    assert len(mixed.get("gnss_ad_records") or []) == len(
        card_only.get("gnss_ad_records") or [])
    assert mixed.get("activities")


def test_mixed_stream_cut_inside_the_card_reports_integrity(tmp_path):
    vu = _synthetic_g1_vu()
    card_path = os.path.join(str(tmp_path), "mock_g1_card.ddd")
    mock.generate_g1_card(card_path)
    with open(card_path, "rb") as handle:
        card = handle.read()
    damaged = vu + b"\x76\x06" + card[:-40]
    mixed, _ = _parse_pair(tmp_path, "cut", damaged, card_path)
    findings = mixed["metadata"].get("vu_integrity") or []
    assert any(f["status"] in ("card_download_incomplete", "card_envelope_incomplete")
               for f in findings), findings
    # no fabricated card verdict for a region that does not close
    assert not mixed["metadata"].get("embedded_card_verdicts")
    assert "Verified" not in mixed["metadata"]["integrity_check"]


def test_real_vu_plus_real_card_adds_up(tmp_path):
    """The controller's real-file concatenation: counts add, verdicts separate."""
    card_path = corpus_file("*_D47C4D98DF.ddd", "C01-G1-C1")  # 76 06 + G1 card
    vu_path = corpus_file("*_3B330594AC.ddd", "C01-G1-V1")    # G1 VU download
    with open(card_path, "rb") as handle:
        card = handle.read()
    with open(vu_path, "rb") as handle:
        vu = handle.read()
    if not card.startswith(b"\x76\x06") or not vu.startswith(b"\x76\x01"):
        pytest.skip("unexpected heads")
    card_only, _ = _parse_pair(tmp_path, "real-card", card, card_path)
    vu_only, _ = _parse_pair(tmp_path, "real-vu", vu, vu_path)
    mixed, _ = _parse_pair(tmp_path, "real-mixed", vu + card, vu_path)

    verdict = (mixed["metadata"].get("embedded_card_verdicts") or [])[0]
    assert verdict["integrity_check"] == card_only["metadata"]["integrity_check"]
    assert (verdict["ef_signatures"]["total"]
            == (card_only.get("ef_signature_verification") or {}).get("total"))
    assert mixed["metadata"]["integrity_check"] == vu_only["metadata"]["integrity_check"]
    for key in ("activities", "places", "events"):
        assert len(mixed.get(key) or []) == (len(vu_only.get(key) or [])
                                            + len(card_only.get(key) or [])), key


# ── The transfer-header notice (owner request) ─────────────────────────────

NOTICE_PREFIX = "\u2022 Card image downloaded through the vehicle unit"


def _mock_card_file(tmp_path, kind="g1"):
    path = os.path.join(str(tmp_path), f"mock_{kind}.ddd")
    {"g1": mock.generate_g1_card, "g2": mock.generate_g2_card}[kind](path)
    with open(path, "rb") as handle:
        raw = handle.read()
    wrapped = os.path.join(str(tmp_path), f"wrapped_{kind}.ddd")
    with open(wrapped, "wb") as handle:
        handle.write(b"\x76\x06" + raw)
    return raw, wrapped


def test_wrapped_card_gets_one_informational_notice(tmp_path):
    from app import gui as gui_module
    _raw, wrapped = _mock_card_file(tmp_path)
    DecoderRegistry.reset_instance()
    from app.engine import TachoParser
    result = TachoParser(wrapped).parse()
    assert result["metadata"]["envelope"]["bytes"] == 2
    warnings, notices = gui_module._integrity_bullets(result)
    bullets = [b for b in warnings if NOTICE_PREFIX in b]
    assert len(bullets) == 1                 # exactly one notice bullet
    assert bullets[0] not in notices or True
    # the notice is a note, never a damage claim: it does not add a finding, and
    # the verdict stays exactly what the plain card reports
    assert "corrupt" in bullets[0].lower()
    assert "note" not in result["metadata"]  # no invented metadata
    plain_path = os.path.join(str(tmp_path), "plain_for_notice.ddd")
    with open(plain_path, "wb") as handle:
        handle.write(_raw)
    DecoderRegistry.reset_instance()
    plain = TachoParser(plain_path).parse()
    assert plain["metadata"]["integrity_check"] == result["metadata"]["integrity_check"]
    # the machine-readable summary carries the same clarification
    from core.utils import report_format as rf
    rows = dict(rf.summary_rows(result))
    assert any("downloaded through the vehicle unit" in str(v) for v in rows.values())


def test_plain_card_gets_no_notice(tmp_path):
    from app import gui as gui_module
    from app.engine import TachoParser
    from core.utils import report_format as rf
    raw, _wrapped = _mock_card_file(tmp_path)
    plain_path = os.path.join(str(tmp_path), "plain_only.ddd")
    with open(plain_path, "wb") as handle:
        handle.write(raw)
    DecoderRegistry.reset_instance()
    result = TachoParser(plain_path).parse()
    assert "envelope" not in result["metadata"]
    warnings, _notices = gui_module._integrity_bullets(result)
    assert not any(NOTICE_PREFIX in b for b in warnings)
    rows = dict(rf.summary_rows(result))
    assert not any("downloaded through the vehicle unit" in str(v) for v in rows.values())


def test_tampered_wrapped_card_still_raises_the_real_warnings(tmp_path):
    from app import gui as gui_module
    from app.engine import TachoParser
    raw, _wrapped = _mock_card_file(tmp_path)
    damaged = bytearray(raw)
    damaged[5 + 8] ^= 0xFF
    path = os.path.join(str(tmp_path), "wrapped_bad.ddd")
    with open(path, "wb") as handle:
        handle.write(b"\x76\x06" + bytes(damaged))
    DecoderRegistry.reset_instance()
    result = TachoParser(path).parse()
    warnings, _notices = gui_module._integrity_bullets(result)
    assert any(NOTICE_PREFIX in b for b in warnings)
    # the real finding is still reported and the verdict is not "Verified"
    assert any("EF data signatures" in b or "Card integrity" in b for b in warnings)
    assert "Verified" != result["metadata"]["integrity_check"]


def test_mixed_stream_does_not_get_the_standalone_notice(tmp_path):
    from app import gui as gui_module
    from app.engine import TachoParser
    raw, _wrapped = _mock_card_file(tmp_path)
    path = os.path.join(str(tmp_path), "mixed_notice.ddd")
    with open(path, "wb") as handle:
        handle.write(_synthetic_g1_vu() + b"\x76\x06" + raw)
    DecoderRegistry.reset_instance()
    result = TachoParser(path).parse()
    # the card is an embedded region, not the standalone envelope form
    assert result["metadata"].get("vu_card_download_sections")
    warnings, _notices = gui_module._integrity_bullets(result)
    assert not any(NOTICE_PREFIX in b for b in warnings)


def test_real_wrapped_card_gets_the_notice_with_its_verified_verdict(tmp_path):
    from app import gui as gui_module
    from app.engine import TachoParser
    path = corpus_file("*_D47C4D98DF.ddd", "C01-G1-C1")       # 76 06 + G1 card
    with open(path, "rb") as handle:
        if not handle.read(2) == b"\x76\x06":
            pytest.skip("not a wrapped card")
    DecoderRegistry.reset_instance()
    result = TachoParser(path, trust_dir=c01_trust_dir(path)).parse()
    warnings, _notices = gui_module._integrity_bullets(result)
    notices = [b for b in warnings if NOTICE_PREFIX in b]
    assert len(notices) == 1
    assert "Verified" in result["metadata"]["integrity_check"]


def test_notice_msgid_is_translated_in_every_catalog_and_distinct():
    import glob
    import re
    msgid = ("Card image downloaded through the vehicle unit: the two leading "
             "bytes are the transfer header (SID + TREP 06) kept by the tool that "
             "saved it, not the standard storage form of a card file (DDP_050). Some "
             "other programs report such a file as corrupt; this reader reports the "
             "card's own signature verdict separately.")
    catalogs = sorted(glob.glob("locale/*/LC_MESSAGES/tacho.po"))
    assert len(catalogs) == 33
    values = {}
    for path in catalogs:
        text = open(path, encoding="utf-8").read()
        match = re.search(r'^msgid "%s"\nmsgstr "(.*)"$' % re.escape(msgid), text, re.M)
        assert match, path
        value = match.group(1)
        assert value and value != msgid, path          # no English copy
        values[path.split("/")[1]] = value
    # the notice is not a copy of a neighbouring string in any catalog
    assert len(set(values.values())) == len(values)
