"""Shared activity-totals computation (no tkinter dependency).

Extracted verbatim from ``app/gui.py`` (``_compute_activity_totals`` and
``ActivityTimelineChart._parse_time``) so the CLI summary and the PDF export
use exactly the same slot-aware semantics as the GUI timeline.

Semantics:
- Changes are grouped per card slot (``First``/``Second``) first, so crew
  days (two drivers recording simultaneously) keep their timelines
  independent. That holds for a vehicle unit only: a driver card records one
  holder, and its slot bit says which slot the card sat in, so a card day is
  one timeline (``one_driver=True``). Splitting it made a day on which the
  card moved from slot 1 to slot 2 count the hours before the move twice
  (once as activity in slot 1, once as an UNKNOWN lead-in of slot 2): 33 h 40
  in one day.
- Drive/Work durations are summed across slots (each driver accumulates
  independently).
- Rest/Available/Unknown durations are kept at the **maximum** across slots
  because they share the same 24h day and cannot exceed it (they are periods,
  not additive).
- A slot that held no card at any time of the day (the empty co-driver slot of
  a single-manned vehicle unit) is left out of the totals, unless no slot held
  a card that day.
- An activity label that is not one of the four recognised kinds is bucketed
  as ``UNKNOWN`` rather than silently dropped, so no recorded hour disappears
  from the totals.
- The day ends at 86400 seconds (``24:00``), except the most recent day of a
  download: from its ``recorded_until`` instant on, time is UNKNOWN (see
  :func:`_cut_at`). Callers pass it as ``recorded_until``
  (:func:`recorded_until_seconds`).
- Non-dict entries and unusable (out-of-range / unparsable) times are skipped.

The totals come from one segmentation routine (:func:`day_segments`). The
GUI's activity timeline draws from the same routine (see
``ActivityTimelineChart``), so the chart and the dashboard can never paint
different hours for the same day. The Reg. (EC) 561/2006 analysis lives in
:mod:`core.analysis.regulation_561`.
"""

# Recognised activity kinds; order matches the GUI's ACTIVITY_COLORS keys.
ACTIVITY_KINDS = ("DRIVE", "WORK", "REST", "AVAILABLE")
# Bucket for any activity label outside ACTIVITY_KINDS (see app/gui.py:1704).
UNKNOWN_ACTIVITY = "UNKNOWN"

#: End of the tachograph day, in seconds since midnight (``24:00``).
DAY_END_SECONDS = 86400

#: Kinds summed across slots; every other kind is a period kept at the maximum.
#: Drive/Work accumulate per driver, Rest/Available/Unknown cannot exceed a 24h
#: day (see the module docstring).
_SUM_ACROSS_SLOTS = frozenset({"DRIVE", "WORK"})



def parse_time(time_str):
    """Parse an ``'HH:MM'`` time to seconds since midnight, or ``None``.

    Only exactly two colon-separated integer parts inside a real clock range
    are accepted: ``0 <= hours <= 24``, ``0 <= minutes < 60``, with ``24:00``
    the only valid 24-hour value. Out-of-range values (``'25:00'``,
    ``'08:75'``, ``'24:01'``) and negative values are rejected as unusable
    (``None``). This is the range guard the report's former ``_time_to_minutes``
    applied; every consumer (report tables, PDF cover, CLI summary and the GUI
    timeline) now routes through this single function.
    """
    parts = str(time_str).split(":")
    if len(parts) != 2:
        return None
    try:
        hours, minutes = int(parts[0]), int(parts[1])
    except (ValueError, TypeError):
        return None
    if not 0 <= hours <= 24 or not 0 <= minutes < 60 or (hours == 24 and minutes):
        return None
    return hours * 3600 + minutes * 60


def is_card_result(data) -> bool:
    """True when a parse result is a driver-card download (one holder).

    A malformed or absent ``metadata`` reads as a card, the parser's default.
    """
    meta = data.get("metadata") if isinstance(data, dict) else None
    return not (meta.get("is_vu") if isinstance(meta, dict) else False)


def one_timeline(changes):
    """A driver card's changes as one holder's timeline (the slot dropped).

    Of two changes at the same minute the later one in the list owns it: the
    segmentation sorts stably.
    """
    return [dict(ch, slot="First") if isinstance(ch, dict) else ch
            for ch in changes or []]


def _activity_segments(changes, recorded_until=None, one_driver=False):
    """Return ``{slot: [(start_second, end_second, kind), ...]}`` for one day.

    The one place where a day's changes become a timeline. Changes are grouped
    per card slot, sorted, a missing leading 00:00 status entry is filled with
    UNKNOWN, unrecognised activity labels and card-not-inserted periods are
    declassified to UNKNOWN, and unusable times are skipped. The segments of a
    slot tile the whole 24h day, so no recorded minute can be counted twice or
    lost.
    """
    if one_driver:
        changes = one_timeline(changes)
    per_slot: dict[str, list[tuple[int, str]]] = {}
    for ch in changes:
        if not isinstance(ch, dict):
            continue
        t = parse_time(ch.get("time", ""))
        if t is None:
            continue
        act = str(ch.get("activity", "")).upper()
        if act not in ACTIVITY_KINDS:
            act = UNKNOWN_ACTIVITY
        elif ch.get("card_inserted") is False and ch.get("crew") is False:
            # Annex 1C §2.1 note (2): during a card-not-inserted period
            # ('p'=1) with a single crew member ('c'=0) the recorded activity
            # code `aa` is "not relevant"; the period is UNKNOWN, not a real
            # REST/WORK/etc. Declassify it so card-absent minutes cannot
            # inflate the activity totals (F-F4). Both bits must be explicitly
            # present and false: records without the flags are left untouched.
            act = UNKNOWN_ACTIVITY
        slot = str(ch.get("slot") or "First")
        per_slot.setdefault(slot, []).append((t, act))

    segments: dict[str, list[tuple[int, int, str]]] = {}
    for slot, parsed in per_slot.items():
        parsed.sort(key=lambda item: item[0])
        # Annex 1C §2.170 (VuActivityDailyData): a daily record "always
        # includes two ActivityChangeInfo words giving the status of the two
        # slots at 00:00". When that leading entry is absent — dropped by a
        # decoder, or the day starts with the card not yet inserted — the
        # interval [00:00, first recorded change) was attributed to no activity
        # at all and silently vanished (a day of 06:00→24:00 totalled 18h, not
        # 24h). Bucket it as UNKNOWN, matching §2.1 note (2) ("UNKNOWN periods
        # correspond to periods where the driver card was not inserted"), so no
        # recorded hour disappears from the day.
        if parsed[0][0] > 0:
            parsed.insert(0, (0, UNKNOWN_ACTIVITY))
        segments[slot] = [
            (start, parsed[i + 1][0] if i + 1 < len(parsed) else DAY_END_SECONDS, act)
            for i, (start, act) in enumerate(parsed)
        ]
    if recorded_until is not None and 0 <= recorded_until < DAY_END_SECONDS:
        segments = {slot: _cut_at(segs, recorded_until)
                    for slot, segs in segments.items()}
    return segments


def _cut_at(segments, cut):
    """Turn everything after ``cut`` (seconds) into UNKNOWN.

    The last day of a download ends where the recording ends, not at 24:00:
    the final status entry says what was going on at that instant, not how
    long it lasted. Extending it to midnight invented hours — a driver card
    downloaded at 18:49 whose last entry was "DRIVE at 15:59" showed 8 h of
    driving nobody recorded. The day still tiles 24 h; the unrecorded tail is
    UNKNOWN, like any other period the record leaves unattributed.
    """
    out = []
    for start, end, act in segments:
        if end <= cut:
            out.append((start, end, act))
        elif start >= cut:
            out.append((start, end, UNKNOWN_ACTIVITY))
        else:
            out.append((start, cut, act))
            out.append((cut, end, UNKNOWN_ACTIVITY))
    return out


def recorded_until_seconds(day):
    """The ``recorded_until`` cut of a day record, in seconds, or ``None``.

    Set by the parser on the most recent day of a download only (see
    ``TachoParser._mark_last_recorded_day``); every other day ends at 24:00.
    """
    if not isinstance(day, dict):
        return None
    value = day.get("recorded_until")
    return parse_time(value) if value else None


def day_segments(changes, recorded_until=None, one_driver=False):
    """Public name of the shared day segmentation (see :func:`_activity_segments`).

    Consumers that draw a day rather than total it — the GUI activity timeline
    — call this instead of re-deriving the segmentation, so a chart and the
    dashboard can never disagree about which minutes were DRIVE, REST or an
    unrecorded (UNKNOWN) period.
    """
    return _activity_segments(changes, recorded_until, one_driver)


def _slots_with_a_card(changes):
    """Slots holding a card for at least part of the day.

    A slot counts unless *every* one of its changes explicitly says
    ``card_inserted`` False; records that carry no such flag (driver-card
    downloads) always count, so their totals are unchanged.
    """
    carded = set()
    for ch in changes:
        if isinstance(ch, dict) and ch.get("card_inserted") is not False \
                and parse_time(ch.get("time", "")) is not None:
            carded.add(str(ch.get("slot") or "First"))
    return carded


def compute_activity_totals(changes, recorded_until=None, one_driver=False):
    """Return dict {ACTIVITY: total_minutes} from a list of activity changes.

    Keys: DRIVE, WORK, REST, AVAILABLE, UNKNOWN. Any activity label outside the
    recognised kinds is accumulated as UNKNOWN so its hours stay in the totals
    instead of vanishing. A card-not-inserted period ('p'=1, 'c'=0 — the record
    carries ``card_inserted`` False and ``crew`` False) is likewise bucketed as
    UNKNOWN: Annex 1C §2.1 declares its activity code "not relevant". See the
    module docstring for the slot-grouping / sum-vs-max semantics (UNKNOWN uses
    max, like REST/AVAILABLE).
    """
    totals = {a: 0 for a in ACTIVITY_KINDS + (UNKNOWN_ACTIVITY,)}
    if one_driver:
        changes = one_timeline(changes)
    carded = _slots_with_a_card(changes)
    for slot, segments in _activity_segments(changes, recorded_until).items():
        if carded and slot not in carded:
            # A slot with no card inserted all day (the empty co-driver slot of
            # a single-manned vehicle unit) records no driver at all. Counting
            # its 24h of card-absent UNKNOWN made every VU day read
            # "Unknown 24:00", and the day total exceed 24h, although only one
            # driver was on board. A day on which no slot ever held a card
            # keeps its UNKNOWN time (``carded`` is empty).
            continue
        slot_tot: dict[str, int] = {}
        for start, end, act in segments:
            slot_tot[act] = slot_tot.get(act, 0) + (end - start) // 60
        for act, mins in slot_tot.items():
            if act in _SUM_ACROSS_SLOTS:
                totals[act] += mins
            else:
                if mins > totals[act]:
                    totals[act] = mins
    return totals
