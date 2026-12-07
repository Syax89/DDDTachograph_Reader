"""Deterministic walker for Gen1 VU downloads (Annex 1B §2.2.6).

A G1 VU download is a sequence of messages ``SID 0x76 + TREP + body`` where
the body length is fully determined by the TREP structure itself (fixed
prefixes plus count-prefixed record sections — there is no TLV length field).
When the download was requested with signatures, each body is followed by its
128-byte RSA signature.

Body layouts (Annex 1B §2.2.6.1-2.2.6.5; the card download is the request in
§2.2.2.9, stored per DDP_049/DDP_050):

  TREP 01 Overview:      certificates(194+194) + VIN(17) + registration(15)
                         + 3×TimeReal(12) + slots(1) [=433]
                         + VuDownloadActivityData(58)
                         + noOfLocks(1) + 98×N + noOfControls(1) + 31×N
  TREP 02 Activities:    dateOfDay(4) + odometerMidnight(3)
                         + noOfIW(2) + 129×N + noOfChanges(2) + 2×N
                         + noOfPlaces(1) + 28×N + noOfConditions(2) + 5×N
  TREP 03 EventsFaults:  noOfFaults(1) + 82×N + noOfEvents(1) + 83×N
                         + overspeedControl(9) + noOfOverspeed(1) + 31×N
                         + noOfTimeAdj(1) + 98×N
  TREP 04 DetailedSpeed: noOfSpeedBlocks(2) + 64×N
  TREP 05 TechnicalData: VuIdentification(116) + SensorPaired(20)
                         + noOfCalibrations(1) + 167×N
  TREP 06 CardDownload:  variable-length card data; body extends to next
                          0x76 TREP marker or EOF
  TREP 11 Sensor/Special: non-standard raw S-section observed in sensor files;
                          body extends to TREP 14 trailer
  TREP 14 Trailer:       2-byte raw terminator observed as 0x0000

Confirmed against real G1 VU downloads: the walk lands exactly on every
subsequent ``0x76 TREP`` marker and on the end of file.
"""
import bisect
import struct

from core.utils import decode_budget
from core.utils.logger import get_logger
from core.parser.card_envelope import card_image_extent
from core.decoders.vu_g1 import (
    _mark_heuristic_sections,
    parse_g1_vu_overview,
    _parse_trep_02_activities,
    _parse_trep_02_g1_structured,
    _parse_trep_03_events_faults,
    _parse_trep_04_speed,
    _parse_trep_05_technical,
    _parse_trep_06_card_download,
    _parse_sensor_download,
)

_log = get_logger(__name__)

RSA_SIGNATURE_LEN = 128
MAX_CHAIN_VALIDATION_DEPTH = 64

TREP_NAMES = {
    0x01: "Overview",
    0x02: "Activities",
    0x03: "EventsFaults",
    0x04: "DetailedSpeed",
    0x05: "TechnicalData",
    0x06: "CardDownload",
    0x11: "SensorSpecialData",
    0x14: "SensorTrailer",
}


def _trep01_body_len(d, p, n):
    q = p + 433 + 58
    if q >= n:
        return None
    q += 1 + d[q] * 98          # VuCompanyLocksData
    if q >= n:
        return None
    q += 1 + d[q] * 31          # VuControlActivityData
    return q - p if q <= n else None


def _trep02_body_len(d, p, n):
    q = p + 7                   # dateOfDay(4) + odometerMidnight(3)
    if q + 2 > n:
        return None
    q += 2 + struct.unpack(">H", d[q:q + 2])[0] * 129   # VuCardIWData
    if q + 2 > n:
        return None
    q += 2 + struct.unpack(">H", d[q:q + 2])[0] * 2     # VuActivityDailyData
    if q + 1 > n:
        return None
    q += 1 + d[q] * 28                                  # VuPlaceDailyWorkPeriodData
    if q + 2 > n:
        return None
    q += 2 + struct.unpack(">H", d[q:q + 2])[0] * 5     # VuSpecificConditionData
    return q - p if q <= n else None


def _trep03_body_len(d, p, n):
    q = p
    if q >= n:
        return None
    q += 1 + d[q] * 82          # VuFaultData
    if q >= n:
        return None
    q += 1 + d[q] * 83          # VuEventData
    q += 9                      # VuOverSpeedingControlData
    if q >= n:
        return None
    q += 1 + d[q] * 31          # VuOverSpeedingEventData
    if q >= n:
        return None
    q += 1 + d[q] * 98          # VuTimeAdjustmentData
    return q - p if q <= n else None


def _trep04_body_len(d, p, n):
    if p + 2 > n:
        return None
    q = p + 2 + struct.unpack(">H", d[p:p + 2])[0] * 64
    return q - p if q <= n else None


def _trep05_body_len(d, p, n):
    q = p + 116 + 20
    if q >= n:
        return None
    q += 1 + d[q] * 167         # VuCalibrationData
    return q - p if q <= n else None


def _trep06_body_len(d, p, n):
    return _next_valid_marker(d, p, n) - p


def _trep14_positions(d, n, ctx=None):
    """Sorted positions of the ``76 14`` trailer markers in ``d`` (cached per walk).

    Indexing once turns :func:`_trep11_body_len` into a bisect instead of a
    forward scan repeated per candidate: a buffer of ``76 06`` followed by N x
    ``76 11`` used to cost O(n^2) (14 s for 32 KB).
    """
    if ctx is None:
        ctx = _new_walk_ctx()
    positions = ctx.get("trep14")
    if positions is None:
        positions = []
        pos = d.find(b"\x76\x14", 0, n)
        while pos != -1:
            positions.append(pos)
            pos = d.find(b"\x76\x14", pos + 1, n)
        ctx["trep14"] = positions
    return positions


def _trep11_body_len(d, p, n, ctx=None):
    # A genuine G1 sensor download (TREP 0x11) is always closed by a
    # ``76 14`` trailer. Without that trailer the ``76 11`` we are looking at
    # is a false marker inside another section's payload (typically a byte pair
    # in TREP 06 card-download data), so this is NOT a valid TREP 11 body.
    # Returning None makes the chain validation reject the candidate boundary,
    # letting the unbounded CardDownload extend to its real end instead of
    # being split mid-record and fed to the sensor decoder as garbage.
    positions = _trep14_positions(d, n, ctx)
    index = bisect.bisect_left(positions, p)
    if index >= len(positions):
        return None
    return positions[index] - p


def _trep14_body_len(d, p, n):
    return 2 if p + 2 <= n else None


def _new_walk_ctx():
    """Shared caches for one walk over a fixed ``(d, n)`` buffer.

    ``markers`` memoises ``_next_valid_marker(p)`` by start offset and ``memo``
    memoises ``_valid_chain_from(pos)`` by position. Both are pure functions of
    the buffer, so sharing them across a whole walk keeps the nested
    CardDownload boundary search polynomial instead of exponential.
    """
    return {"memo": {}, "markers": {}}


def _next_valid_marker(d, p, n, validation_depth=0, ctx=None):
    """Return the next marker that starts a valid TREP chain, or EOF.

    TREP 06 CardDownload has no explicit length. Card EF payloads can contain
    byte pairs such as ``76 01`` that look like message markers, so a raw scan
    would split the card data in the middle. Accept a candidate boundary only
    when the remaining bytes form a valid Annex 1B TREP sequence.

    *ctx* carries the shared memo/cache across a whole walk: without it every
    nested CardDownload node restarts the boundary search from scratch, which a
    crafted repeated ``76 04 00 00 76 06 00 00 00 00`` pattern turns into
    exponential time.
    """
    if ctx is None:
        ctx = _new_walk_ctx()
    markers = ctx["markers"]
    if p in markers:
        return markers[p]
    memo = ctx["memo"]
    pos = p
    result = n
    while pos < n - 1:
        if d[pos] == 0x76 and d[pos + 1] in TREP_NAMES:
            # A nested TREP 06 candidate cannot be disambiguated from card EF
            # payload without a length field; keep it inside the card download.
            if d[pos + 1] != 0x06 and _valid_chain_from(d, pos, n, memo, validation_depth + 1, ctx):
                result = pos
                break
        pos += 1
    markers[p] = result
    return result


def _valid_chain_from(d, pos, n, memo, validation_depth=0, ctx=None):
    """Return True if bytes from *pos* to EOF form a valid TREP sequence.

    This uses explicit DFS frames rather than Python recursion: a card-download
    marker can be followed by thousands of valid short TREP messages. Nested
    variable-length card-download checks are capped separately.
    """
    if ctx is not None:
        memo = ctx["memo"]
    else:
        ctx = {"memo": memo, "markers": {}}
    if validation_depth > MAX_CHAIN_VALIDATION_DEPTH:
        _log.debug("G1 TREP chain validation depth exceeded at 0x%X", pos)
        return False
    if pos == n:
        return True
    if pos in memo:
        return memo[pos]

    stack = [(pos, None)]
    while stack:
        current, candidate_ends = stack[-1]
        if current == n:
            memo[current] = True
            stack.pop()
            continue
        if current in memo:
            stack.pop()
            continue

        if candidate_ends is None:
            if not _is_marker(d, current):
                memo[current] = False
                stack.pop()
                continue
            trep = d[current + 1]
            body_start = current + 2
            if trep == 0x06:
                body_len = _next_valid_marker(d, body_start, n, validation_depth + 1, ctx) - body_start
            elif trep == 0x11:
                body_len = _trep11_body_len(d, body_start, n, ctx)
            else:
                body_len = _BODY_LEN_FNS[trep](d, body_start, n)
            if body_len is None:
                memo[current] = False
                stack.pop()
                continue
            body_end = body_start + body_len
            if body_end > n:
                memo[current] = False
                stack.pop()
                continue
            candidate_ends = []
            sig_end = body_end + RSA_SIGNATURE_LEN
            if sig_end == n or _is_marker(d, sig_end):
                candidate_ends.append(sig_end)
            if body_end == n or _is_marker(d, body_end):
                candidate_ends.append(body_end)
            stack[-1] = (current, candidate_ends)

        if any(end == n or memo.get(end) is True for end in candidate_ends):
            memo[current] = True
            stack.pop()
            continue
        pending = next((end for end in candidate_ends if end not in memo), None)
        if pending is not None:
            stack.append((pending, None))
            continue
        memo[current] = False
        stack.pop()

    return memo.get(pos, False)


_BODY_LEN_FNS = {
    0x01: _trep01_body_len,
    0x02: _trep02_body_len,
    0x03: _trep03_body_len,
    0x04: _trep04_body_len,
    0x05: _trep05_body_len,
    0x06: _trep06_body_len,
    0x11: _trep11_body_len,
    0x14: _trep14_body_len,
}


def _is_marker(data, pos):
    return pos + 2 <= len(data) and data[pos] == 0x76 and data[pos + 1] in TREP_NAMES


def _marker_in(data, start):
    """True when a ``0x76 TREP`` marker exists at or after ``start``.

    Used to tell a harmless trailing pad/trailer (no further message) from a
    real mis-measured boundary (a message still follows)."""
    if start >= len(data):
        return False
    return any(_is_marker(data, i) for i in range(start, len(data) - 1))


def iter_g1_vu_messages(data):
    """Walk the G1 VU message stream from offset 0.

    Yields dicts ``{pos, trep, body_start, body_end, sig_len, end}``. The walk
    is self-checking: each message must end exactly on the next ``0x76 TREP``
    marker or on EOF (with or without the 128-byte RSA signature), otherwise
    iteration stops. Callers detect a partial walk by comparing the last
    ``end`` with ``len(data)``.
    """
    n = len(data)
    pos = 0
    ctx = _new_walk_ctx()
    while pos < n:
        if not _is_marker(data, pos):
            return
        trep = data[pos + 1]
        body_start = pos + 2
        if trep == 0x06:
            # A card image relayed inside the VU transfer (DDP_049): the region is
            # a complete card STAP stream, so its extent comes from the card's own
            # length fields — not from a boundary search — and it carries no VU
            # TREP signature (the card has its own EF signatures).
            extent, elements = card_image_extent(memoryview(data)[body_start:])
            if not (elements and (body_start + extent == n
                                  or _is_marker(data, body_start + extent))):
                # The STAP walk can run past the card into the following VU
                # section when the card's last element is followed by bytes that
                # still look like an element. The next valid TREP marker is the
                # bound then; the region is accepted only when the bytes up to it
                # are a complete card.
                boundary = _next_valid_marker(data, body_start, n, ctx=ctx)
                if boundary - body_start > 0:
                    inner, elements = card_image_extent(
                        memoryview(data)[body_start:boundary])
                    if elements and inner == boundary - body_start:
                        extent = inner
            if elements and (body_start + extent == n
                             or _is_marker(data, body_start + extent)):
                end = body_start + extent
                yield {"pos": pos, "trep": trep, "body_start": body_start,
                       "body_end": end, "sig_len": 0, "end": end,
                       "card_region": True, "card_bytes": extent,
                       "card_elements": elements}
                pos = end
                continue
        card_incomplete = False
        if trep == 0x06:
            # CardDownload length is determined by the boundary search; share
            # the walk caches so each position is resolved once (see
            # _next_valid_marker).
            body_len = _next_valid_marker(data, body_start, n, ctx=ctx) - body_start
            # The header promises a card image; when the bytes are not a complete
            # card stream, that is an INTEGRITY finding (the region does not
            # close), reported instead of passing as a legacy card body.
            inner, elements = card_image_extent(
                memoryview(data)[body_start:body_start + body_len])
            card_incomplete = not (elements and inner == body_len)
        elif trep == 0x11:
            body_len = _trep11_body_len(data, body_start, n, ctx)
        else:
            body_len = _BODY_LEN_FNS[trep](data, body_start, n)
        if body_len is None:
            return
        body_end = body_start + body_len

        # The signature is present when the next marker (or EOF) sits exactly
        # 128 bytes after the body; absent when it sits right at the body end.
        # A trailing pad/trailer after the last signed message (a stray byte, or
        # any bytes that do not start a further message) must not discard the
        # whole block: accept it when no TREP marker follows the signature.
        sig_at = body_end + RSA_SIGNATURE_LEN
        if sig_at == n or _is_marker(data, sig_at):
            sig_len = RSA_SIGNATURE_LEN
        elif body_end == n or _is_marker(data, body_end):
            sig_len = 0
        elif not _marker_in(data, sig_at):
            sig_len = RSA_SIGNATURE_LEN if sig_at <= n else 0
        else:
            return

        end = body_end + sig_len
        message = {"pos": pos, "trep": trep, "body_start": body_start,
                   "body_end": body_end, "sig_len": sig_len, "end": end}
        if card_incomplete:
            message["card_region_incomplete"] = True
        yield message
        pos = end


_TREP_HANDLERS = {0x01, 0x02, 0x03, 0x04, 0x05}


def _decode_clamped(trep, body, results, message_offset=None, original=None):
    """Decode a count-clamped body with the TREP's own handler (normative path).

    *original* is the cut body the prefix was clamped from: a TREP 02 day takes
    its declared change count from it, not from the clamped header.
    """
    from core.decoders.vu_g1 import (
        _parse_trep_02_g1_structured, _parse_trep_03_structured,
        _parse_trep_04_speed, _parse_trep_05_technical, parse_g1_vu_overview,
        trep02_declared_changes)
    if trep == 0x01:
        parse_g1_vu_overview(body, results, message_offset=message_offset)
    elif trep == 0x02:
        # ``partial``: the body holds the COMPLETE leading sections of a cut
        # message, so the handler decodes those and tolerates the absent trailing
        # ones instead of rejecting the whole body.
        declared = (trep02_declared_changes(original)
                    if original is not None else None)
        if not _parse_trep_02_g1_structured(body, results,
                                           message_offset=message_offset,
                                           partial=True,
                                           declared_changes=declared):
            raise ValueError("clamped TREP 02 did not validate")
    elif trep == 0x03:
        if not _parse_trep_03_structured(body, results,
                                         message_offset=message_offset,
                                         partial=True):
            raise ValueError("clamped TREP 03 did not validate")
    elif trep == 0x04:
        _parse_trep_04_speed(body, results)
    elif trep == 0x05:
        _parse_trep_05_technical(body, results, message_offset=message_offset)


def _heuristic_zone(data, start, end, results, only_treps=None):
    """Run the scoped scan on ``data[start:end]``; return (path, reason).

    ``only_treps`` restricts the scan to the TREP of the failed unit: a zone that
    begins inside the payload of another message must not be re-interpreted as a
    message of a different type.
    """
    before = {key: len(value) for key, value in _result_records(results).items()}
    recovered = False
    try:
        from core.decoders.vu_g1 import parse_vu_download_messages
        from core.parser.heuristic_zone import prune_candidates
        parse_vu_download_messages(data[start:end], results, base_offset=start,
                                   only_treps=only_treps)
        # The scan may only ADD what the normative pass did not publish and what
        # passes the field validity: a re-read of a published record and an empty
        # day (a false marker inside another message's payload) are dropped here.
        dropped = prune_candidates(before, results)
        if dropped:
            _log.debug("VU zone 0x%X-0x%X: dropped %d candidate record(s): %s",
                       start, end, len(dropped), ", ".join(dropped))
        recovered = any(len(value) > before.get(key, 0)
                        for key, value in _result_records(results).items())
    except Exception as exc:
        _log.warning("VU zone 0x%X-0x%X: heuristic failed: %s", start, end, exc)
    path = "heuristic" if recovered else "unreadable"
    return path, ("cut remainder (incomplete final record); "
                  + ("recovered by the byte scan" if recovered
                     else "nothing recoverable"))


def _uncovered_ranges(covered, size):
    """Byte ranges of ``[0, size)`` that no unit covers, merged and ordered."""
    ranges = sorted((max(0, start), min(size, end)) for start, end in covered)
    gaps = []
    cursor = 0
    for start, end in ranges:
        if start > cursor:
            gaps.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < size:
        gaps.append((cursor, size))
    return [(start, end) for start, end in gaps if end > start]


def _result_records(results):
    """Mapping of result keys to the lists they hold (records published so far)."""
    return {key: value for key, value in (results or {}).items()
            if isinstance(value, list)}


def _dispatch_trep02(body, res, message_offset=None):
    # The walk yields exact bodies, so try the deterministic layout first:
    # the heuristic wrapper rejects short bodies (< 50 bytes) that are
    # legitimate card-not-inserted days (18-byte TREP 02 messages).
    if not _parse_trep_02_g1_structured(body, res,
                                        message_offset=message_offset):
        _parse_trep_02_activities(body, res)


#: TREPs whose handler takes the message offset: a stored record's identity is
#: its position in the download, never a subset of its decoded fields.
_OFFSET_AWARE = (0x01, 0x02, 0x03, 0x05)


def _g1_handler(trep):
    """The handler of one TREP (looked up per call, so a patched name applies)."""
    return {
        0x01: parse_g1_vu_overview,
        0x02: _dispatch_trep02,
        0x03: _parse_trep_03_events_faults,
        0x04: _parse_trep_04_speed,
        0x05: _parse_trep_05_technical,
        0x06: _parse_trep_06_card_download,
        0x11: _parse_sensor_download,
    }.get(trep)


def decode_g1_message(trep, body, results, message_offset=None):
    """Run the TREP handler of one G1 message body, exactly as the walk does.

    Returns the handler's outcome (``None`` when the TREP has no handler).
    """
    handler = _g1_handler(trep)
    if handler is None:
        return None
    if trep in _OFFSET_AWARE:
        return handler(body, results, message_offset=message_offset)
    return handler(body, results)


def walk_g1_vu(data, results):
    """Semantic dispatch of a G1 VU download via the deterministic walk.

    Each message body is handed once, at its exact offset, to the existing
    structured TREP parsers (instead of the legacy byte-by-byte 0x76 scan).
    Returns ``(messages, complete)`` where *complete* is True when the walk
    covered the whole file.
    """
    data = bytes(data)
    messages = list(iter_g1_vu_messages(data))
    trailing = len(data) - messages[-1]["end"] if messages else 0
    signature_bytes = sum(m["sig_len"] for m in messages)
    # Complete when the walk consumed every byte, or when the only remainder is
    # padding: a run of 0x00/0xFF fill or a bare marker prefix that no message
    # can start. A remainder that is neither is a *short signature block* (a cut
    # RSA signature leaves 1..127 arbitrary bytes after the body) or trailing
    # junk: both are INTEGRITY findings, not a decoding failure, and they must not
    # let the download claim a complete walk.
    pad = data[messages[-1]["end"]:] if messages else b""
    # Only 0x00/0xFF fill is padding (Appendix 1 §2: unused content is filled with
    # FF, and erased space is zeroed). A lone 0x76 is the first byte of a truncated
    # section marker, not fill: it makes the walk incomplete, and the byte is still
    # reported in metadata.vu_integrity.
    padding_only = (not pad) or all(b in (0x00, 0xFF) for b in pad)
    complete = bool(messages) and not _marker_in(data, messages[-1]["end"]) and padding_only
    results["_g1_walk_signature_bytes"] = signature_bytes
    if trailing:
        results["_g1_walk_trailing_bytes"] = trailing

    integrity = []
    if messages and trailing and not padding_only:
        # 0x00/0xFF fill after the last signature is padding (a VU fills unused
        # space with FF, and erased space is zeroed); only a remainder with other
        # bytes is a finding.
        last = messages[-1]
        if last["sig_len"] == 0 and trailing < RSA_SIGNATURE_LEN:
            # The body is complete and decodable; only the signature block is
            # shorter than the 128 bytes the generation-1 transfer defines.
            integrity.append({"trep": f"0x{last['trep']:02X}",
                              "status": "signature_truncated",
                              "missing_bytes": RSA_SIGNATURE_LEN - trailing,
                              "trailing_bytes": trailing})
        else:
            integrity.append({"trep": f"0x{last['trep']:02X}",
                              "status": "trailing_bytes",
                              "missing_bytes": 0,
                              "trailing_bytes": trailing})
    dispatch_failed = False
    budget_spent = False
    card_regions = []
    heuristic_units = []
    units = []
    for msg in messages:
        body = data[msg["body_start"]:msg["body_end"]]
        units.append({"trep": f"0x{msg['trep']:02X}", "offset": msg["pos"],
                      "length": msg["end"] - msg["pos"], "path": "normative"})
        if msg.get("card_region_incomplete"):
            card_regions.append({
                "offset": msg["body_start"],
                "bytes": msg["body_end"] - msg["body_start"],
                # The EF chain could not be walked, so no element count is known:
                # null, never a fabricated zero.
                "tlvs": None,
                "tlv_complete": False,
                "boundary": "resynchronised (card EF stream does not close)",
                "delegated": False,
            })
            integrity.append({"trep": "0x06", "status": "card_download_incomplete",
                              "missing_bytes": 0,
                              "trailing_bytes": msg["body_end"] - msg["body_start"]})
        if msg.get("card_region"):
            # The bytes are a card image: recorded here and handed to the plain
            # card pipeline by the engine. They are not VU TREP payload, so they
            # take no part in the VU signature accounting.
            card_regions.append({
                "offset": msg["body_start"],
                "bytes": msg["card_bytes"],
                "tlvs": msg["card_elements"],
                "tlv_complete": True,
                "boundary": "STAP/EF framing",
                "delegated": False,
            })
            continue
        handler = _g1_handler(msg["trep"])
        if handler is None:
            continue
        if not decode_budget.charge(decode_budget.g1_message_cost(msg["trep"], len(body)),
                                    scope="g1_vu_messages", offset=msg["pos"],
                                    length=msg["end"] - msg["pos"]):
            # The decoded-size budget (core.utils.decode_budget) is spent: the
            # message keeps its place in the file but is not decoded.
            budget_spent = True
            units[-1]["path"] = "not_decoded"
            units[-1]["reason"] = "decoded-data limit reached"
            continue
        try:
            outcome = decode_g1_message(msg["trep"], body, results,
                                        message_offset=msg["pos"])
            if outcome is False:
                # A structured parser that *reports* a structural failure is a
                # failed unit just like one that raises: the heuristic gets its
                # byte range, and the record count cannot silently shrink.
                raise ValueError("structural validation failed")
        except Exception as exc:  # a decoder bug must not break the walk
            dispatch_failed = True
            # WARNING, not DEBUG: this is a swallowed decode error whose only
            # other trace is the fallback the caller now declares.
            _log.warning("G1 VU TREP %02X dispatch failed at 0x%X: %s",
                         msg["trep"], msg["pos"], exc)
            # Normative partial read first: records are fixed-size sequences, so
            # every COMPLETE record before the truncation point is decoded by the
            # same handler (count-clamped) and published with normative provenance;
            # only the cut remainder becomes the failed range.
            prefix = None
            try:
                from core.decoders.vu_g1 import _complete_prefix_body
                prefix = _complete_prefix_body(msg["trep"], body)
            except Exception:                       # the clamp must never break the walk
                prefix = None
            if prefix and prefix[1] > 0:
                clamped, consumed = prefix
                try:
                    if msg["trep"] == 0x02:
                        # the same partial read as a zone cut at the tail: the
                        # day keeps the change count its uncut header declares
                        _decode_clamped(0x02, clamped, results, msg["pos"],
                                        original=body)
                    elif msg["trep"] in (0x01, 0x03, 0x05):
                        handler(clamped, results, message_offset=msg["pos"])
                    else:
                        handler(clamped, results)
                    units[-1]["length"] = 2 + consumed
                    units[-1]["reason"] = (
                        "complete records before the truncation point")
                    tail_start = msg["body_start"] + consumed
                    tail_end = msg["end"]
                    if tail_end > tail_start:
                        tail_path, tail_reason = _heuristic_zone(
                            data, tail_start, tail_end, results)
                        units.append({"trep": f"0x{msg['trep']:02X}",
                                      "offset": tail_start,
                                      "length": tail_end - tail_start,
                                      "path": tail_path, "reason": tail_reason})
                        if tail_path == "heuristic":
                            heuristic_units.append(dict(units[-1]))
                    continue
                except Exception as clamp_exc:
                    _log.warning("G1 VU TREP %02X partial read failed at 0x%X: %s",
                                 msg["trep"], msg["pos"], clamp_exc)
            # Per-TREP rule: the heuristic sees exactly this unit's bytes (marker
            # included, so it can recognise the TREP itself) and nothing else. Its
            # records keep file-global identities (base_offset), so they cannot
            # collide with — or duplicate — anything the walk published.
            recovered = False
            try:
                from core.decoders.vu_g1 import parse_vu_download_messages
                parse_vu_download_messages(
                    data[msg["pos"]:msg["end"]], results,
                    base_offset=msg["pos"])
                recovered = True
            except Exception as scan_exc:      # the scan is the last resort
                _log.warning("G1 VU TREP %02X heuristic failed at 0x%X: %s",
                             msg["trep"], msg["pos"], scan_exc)
            path = "heuristic" if recovered else "unreadable"
            units[-1]["path"] = path
            heuristic_units.append(dict(units[-1]))

    # Every byte must belong to a unit. Whatever the walk did not cover — a
    # truncated last message, trailing junk, the remainder after a failed resync —
    # becomes ONE zone: the scoped heuristic runs on exactly those bytes and its
    # records are tagged as before; if it recovers nothing the zone is unreadable.
    covered = [(msg["pos"], msg["end"]) for msg in messages]
    covered.extend((region["offset"], region["offset"] + region["bytes"])
                   for region in card_regions)
    for (start, end) in _uncovered_ranges(covered, len(data)):
        if budget_spent or (decode_budget.current() is not None
                            and decode_budget.current().exceeded):
            # Nothing more is decoded once the budget is spent, by the
            # normative pass or by the scan.
            decode_budget.charge(0, scope="g1_vu_messages", offset=start,
                                 length=end - start)
            units.append({"trep": "0x00", "offset": start, "length": end - start,
                          "path": "not_decoded",
                          "reason": "decoded-data limit reached"})
            continue
        # A zone that opens with a TREP marker may be a message the walk could not
        # bound (cut at the tail). Its complete records are still fixed-size, so they
        # are read normatively first and only the cut remainder becomes the zone.
        if end - start > 2 and data[start] == 0x76 and data[start + 1] in _TREP_HANDLERS:
            trep = data[start + 1]
            try:
                from core.decoders.vu_g1 import _complete_prefix_body
                prefix = _complete_prefix_body(trep, data[start + 2:end])
            except Exception:                          # the clamp must not break the walk
                prefix = None
            if prefix and prefix[1] > 0:
                clamped, consumed = prefix
                try:
                    before_keys = set(((results.get("metadata") or {})
                                       .get("heuristic_fields") or {}))
                    _decode_clamped(trep, clamped, results, start,
                                    original=data[start + 2:end])
                    # The path must name the route that produced THIS unit's
                    # records: TREP 03/05 fall back to their internal heuristic
                    # when the clamped body still does not fit the layout, and a
                    # unit calling itself normative while its records carry
                    # heuristic provenance (and no position identity) would lie.
                    after = ((results.get("metadata") or {})
                             .get("heuristic_fields") or {})
                    used_internal = any(key not in before_keys and
                                        f"TREP{trep:02d}" in key for key in after)
                    units.append({"trep": f"0x{trep:02X}", "offset": start,
                                  "length": 2 + consumed,
                                  "path": "heuristic" if used_internal else "normative",
                                  "reason": ("complete records before the truncation "
                                             "point, read by the internal fallback"
                                             if used_internal else
                                             "complete records before the truncation "
                                             "point")})
                    remainder_start = start + 2 + consumed
                    if end > remainder_start:
                        path, reason = _heuristic_zone(data, remainder_start, end,
                                                       results, only_treps={trep})
                        units.append({"trep": f"0x{trep:02X}",
                                      "offset": remainder_start,
                                      "length": end - remainder_start,
                                      "path": path, "reason": reason})
                        if path == "heuristic":
                            heuristic_units.append(dict(units[-1]))
                    continue
                except Exception as exc:
                    _log.warning("G1 VU zone 0x%X: partial read failed: %s", start, exc)
        zone = data[start:end]
        if all(byte in (0x00, 0xFF) for byte in zone):
            # The tolerance both walkers already apply: 0x00/0xFF fill after the
            # last message is PADDING (a VU fills unused space with FF, erased space
            # is zeroed). Declared as a unit so every byte is accounted for, and not
            # a finding: the file is not partial.
            units.append({"trep": "0x00", "offset": start, "length": end - start,
                          "path": "padding",
                          "reason": "0x00/0xFF fill after the last message (padding)"})
            continue
        recovered = False
        before = {key: len(value) for key, value in _result_records(results).items()}
        # A zone that does not start on a message boundary may only be scanned
        # for the TREP its own first bytes declare; without one there is nothing
        # to look for (the bytes are junk, not a message of some other type).
        zone_trep = (data[start + 1] if start + 1 < end and data[start] == 0x76
                     else None)
        try:
            from core.decoders.vu_g1 import parse_vu_download_messages
            from core.parser.heuristic_zone import prune_candidates
            parse_vu_download_messages(data[start:end], results, base_offset=start,
                                       only_treps={zone_trep} if zone_trep else set())
            filled = prune_candidates(before, results)
            if filled:
                _log.debug("VU zone 0x%X-0x%X: dropped %d candidate record(s): %s",
                           start, end, len(filled), ", ".join(sorted(filled)))
            # "Recovered" means it actually added something: a zone the scan could
            # read nothing distinct from is unreadable, not heuristic.
            recovered = any(len(value) > before.get(key, 0)
                            for key, value in _result_records(results).items())
        except Exception as exc:                        # the last resort
            _log.warning("VU unclaimed zone 0x%X-0x%X: heuristic failed: %s",
                         start, end, exc)
        units.append({
            "trep": "0x00",
            "offset": start,
            "length": end - start,
            "path": "heuristic" if recovered else "unreadable",
            "reason": ("bytes no normative unit accounted for "
                       "(truncated message, junk or resync remainder)"),
        })
        if recovered:
            heuristic_units.append(dict(units[-1]))
    units.sort(key=lambda unit: unit["offset"])
    if not units and data:
        # Nothing decoded at all (a file cut inside the first message header): the
        # bytes still belong to ONE declared zone, so the invariant "units tile the
        # file" holds for every input and the reader is told what happened.
        recovered = False
        before = {key: len(value) for key, value in _result_records(results).items()}
        zone_trep = data[1] if len(data) > 1 and data[0] == 0x76 else None
        try:
            from core.decoders.vu_g1 import parse_vu_download_messages
            from core.parser.heuristic_zone import prune_candidates
            parse_vu_download_messages(data, results, base_offset=0,
                                       only_treps={zone_trep} if zone_trep else set())
            prune_candidates(before, results)
            recovered = any(len(value) > before.get(key, 0)
                            for key, value in _result_records(results).items())
        except Exception as exc:                        # the last resort
            _log.warning("VU stream: no message decoded and the scan failed: %s", exc)
        units.append({"trep": "0x00", "offset": 0, "length": len(data),
                      "path": "heuristic" if recovered else "unreadable",
                      "reason": "no message could be decoded in the whole stream"})
        if recovered:
            heuristic_units.append(dict(units[-1]))
    if units:
        # Per-unit provenance: what was decoded normatively, what needed the
        # heuristic on its own byte range, and what stayed unreadable. Non
        # overlapping, ordered, and their lengths sum to the file size.
        # One list, exposed where every surface reads it (top level) and under
        # metadata as the same object — the probes and the report keys use both.
        results["vu_units"] = units
        metadata = results.setdefault("metadata", {})
        metadata["vu_units"] = units
        metadata["vu_units_cover_file"] = (
            sum(unit["length"] for unit in units) == len(data))
    if heuristic_units:
        results.setdefault("metadata", {})["vu_heuristic_units"] = heuristic_units
        # A unit decoded by the backup route is marked exactly like before: the
        # section names the heuristic touched.
        _mark_heuristic_sections(results)
    if integrity:
        # Model-only: which section's byte run does not match the normative
        # length, and by how much (a short signature block, trailing junk, a card
        # region that does not close). Integrity is not decodability.
        results.setdefault("metadata", {}).setdefault(
            "vu_integrity", []).extend(integrity)
    if card_regions:
        results.setdefault("metadata", {}).setdefault(
            "vu_card_download_sections", []).extend(card_regions)
    complete = complete and not dispatch_failed and not budget_spent
    # Decodability is a separate question from integrity: every message the walk
    # yielded was decoded by its TREP parser unless the walk stopped on a marker
    # it could not parse (or a parser raised). A short signature block or trailing
    # junk leaves this True — the records are there, only the integrity report
    # says the block is incomplete.
    undecodable_tail = bool(messages) and _marker_in(data, messages[-1]["end"])
    results["_g1_walk_decoded_all"] = (bool(messages) and not undecodable_tail
                                       and not dispatch_failed and not budget_spent)
    _log.debug("G1 VU walk: %d messages, complete=%s, decoded_all=%s",
               len(messages), complete, results["_g1_walk_decoded_all"])
    return messages, complete
