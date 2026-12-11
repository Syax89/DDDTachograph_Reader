"""Country at the start and end of the daily working period (Reg. (EU) No 165/2014 art. 34(7)).

"The driver shall enter in the digital tachograph the symbols of the countries
in which the daily working period started and finished", unless the tachograph
records the location by itself (art. 8). Art. 34 applies from 2 March 2015
(art. 48).

Used by :mod:`core.analysis.regulation_561`. An entry that is not on the card
is an **infringement** only when the card proves it; every doubt makes the
result **indeterminate**; a period for which the card shows an automatically
recorded position gives no result at all.

The periods older than what the card's cyclic place buffer still holds are not
listed one by one: one indeterminate result per side says how many they are.

A daily working period is what lies between two stretches of at least 9 h with
no driving, work or availability. The card route writes the place records to
``results["places"]``; ``results["places_coverage"]`` says how far back each
place buffer reaches and ``results["g2_vehicle_use"]`` which vehicle uses a
second-generation (smart) tachograph wrote. Without ``places_coverage`` (vehicle
units, files with no place EF) nothing is judged.

Border crossings (second subparagraph) are not checked: see
``regulation_561.NOT_MODELLED``.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import date, datetime, timezone
from typing import NamedTuple

_HOUR = 3600
_DAY = 86400

#: Art. 48: art. 34 applies from 2 March 2015.
APPLIES_FROM = int(datetime(2015, 3, 2, tzinfo=timezone.utc).timestamp())
#: Annex IC applies from 15 June 2019 (art. 6 of Implementing Regulation (EU)
#: 2016/799, as replaced by Implementing Regulation (EU) 2018/502). Reading it as
#: "no smart tachograph in service before that day" is this program's inference.
SMART_FROM = int(datetime(2019, 6, 15, tzinfo=timezone.utc).timestamp())
#: A stretch without activity this long separates two daily working periods.
PERIOD_BREAK_S = 9 * _HOUR
#: An entry this close to the start or end of the period belongs to it. This
#: program's choice, not a rule of the Regulation.
ENTRY_TOLERANCE_S = _HOUR

SIDE_START = "start"
SIDE_END = "end"

#: EntryTypeDailyWorkPeriod: entered by the driver or at the card's insertion/
#: withdrawal; 4/5 are assumed by the vehicle unit; 6/7 are satellite based.
_BEGIN_ENTERED, _END_ENTERED = frozenset({0, 2}), frozenset({1, 3})
_BEGIN_ANY, _END_ANY = frozenset({0, 2, 4}), frozenset({1, 3, 5})
_GNSS_TYPES = frozenset({6, 7})
#: Result collections whose records, when they hold a position, were located by satellite.
_POSITION_KEYS = ("places", "gnss_ad_records", "gnss_places", "border_crossings",
                  "load_unload_records")

# Causes of a doubt.
DOUBT_BOUNDARY = "boundary"
DOUBT_ENTRY_ELSEWHERE = "entry_elsewhere"
DOUBT_BUFFER = "buffer"
DOUBT_UNREADABLE = "unreadable"
DOUBT_SMART = "smart"
DOUBT_NO_DRIVING = "no_driving"
DOUBT_OUT = "out_of_scope"
DOUBT_OVERWRITTEN = "overwritten"
DOUBT_CROSSING = "crossing"


class Missing(NamedTuple):
    """One side of a daily working period without its country."""

    side: str
    start: int
    end: int
    window: tuple[int, int]
    #: Empty: the card proves the entry is missing.
    doubts: tuple[str, ...]
    #: How many daily working periods the result stands for (:data:`DOUBT_BUFFER` only).
    periods: int = 1


def _epoch(value):
    try:
        when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return int(when.timestamp())


def _data_end(days):
    """Midnight after the last dated day record, or ``None``."""
    last = None
    for day in days or ():
        try:
            d, m, y = (int(part) for part in str(day.get("date")).split("/"))
            when = date(y, m, d)
        except (AttributeError, ValueError, TypeError):
            continue
        if last is None or when > last:
            last = when
    if last is None:
        return None
    return int(datetime(last.year, last.month, last.day, tzinfo=timezone.utc).timestamp()) + _DAY


def _spans(records):
    out = []
    for record in records or ():
        start = _epoch(record.get("start"))
        if start is None:
            continue
        end = _epoch(record.get("end"))        # "Open Session": still running
        out.append((start, end if end is not None else start + _DAY))
    return out


def evidence(result):
    """What one download says about places, or ``None`` when it holds no place buffer."""
    result = result or {}
    buffers = [b for b in result.get("places_coverage") or [] if isinstance(b, dict)]
    if not buffers:
        return None
    entries = []
    for record in result.get("places") or []:
        when = _epoch(record.get("timestamp"))
        if when is not None:
            entries.append((when, record.get("type_code")))
    positions = []
    for key in _POSITION_KEYS:
        for record in result.get(key) or []:
            if not isinstance(record, dict):
                continue
            if record.get("latitude") is None and not (
                    key == "places" and record.get("type_code") in _GNSS_TYPES):
                continue
            when = _epoch(record.get("timestamp"))
            if when is not None:
                positions.append(when)
    # How far back every buffer still holds all it was written.
    since, covered, unreadable = None, True, []
    for buffer in buffers:
        unreadable += [None if t is None else _epoch(t) for t in buffer.get("unreadable") or []]
        if buffer.get("unreadable_ef"):
            covered = False
        elif not buffer.get("empty_slots"):             # wrapped, or full
            oldest = _epoch(buffer.get("oldest_entry"))
            if oldest is None:
                covered = False
            else:
                since = oldest if since is None else max(since, oldest)
    until = _data_end(result.get("activities"))
    if result.get("is_partial") or until is None:
        covered = False
    generation = str((result.get("metadata") or {}).get("generation") or "").upper()
    return {
        "entries": entries,
        "coverage": (since, until) if covered else None,
        "unreadable": unreadable,
        "partial": bool(result.get("is_partial")),
        "positions": positions,
        "g2_use": _spans(result.get("g2_vehicle_use")),
        "sessions": _spans(result.get("vehicle_sessions")),
        "g2_card": generation.startswith("G2") or any(b.get("application") == "G2" for b in buffers),
    }


class _Record:
    """The evidence of all the downloads of one driver."""

    def __init__(self, downloads):
        self.entries = sorted({entry for d in downloads for entry in d["entries"]},
                              key=lambda e: (e[0], str(e[1])))
        self._times = [t for t, _ in self.entries]
        self.positions = sorted({t for d in downloads for t in d["positions"]})
        self.g2_use = sorted({span for d in downloads for span in d["g2_use"]})
        self.sessions = sorted({span for d in downloads for span in d["sessions"]})
        self.coverage = [d["coverage"] for d in downloads if d["coverage"]]
        self.unreadable = [t for d in downloads for t in d["unreadable"]]
        self.partial = any(d["partial"] for d in downloads)
        self.g2_card = any(d["g2_card"] for d in downloads)

    def types(self, lo, hi, kinds):
        """The times of the entries of ``kinds`` in ``[lo, hi]``."""
        first, last = bisect_left(self._times, lo), bisect_right(self._times, hi)
        return [t for t, code in self.entries[first:last] if code in kinds]

    def next_entry(self, after):
        i = bisect_right(self._times, after)
        return self.entries[i] if i < len(self.entries) else None

    def located(self, lo, hi):
        """Whether a satellite position or a smart tachograph's vehicle use falls in ``lo``-``hi``."""
        i = bisect_left(self.positions, lo - ENTRY_TOLERANCE_S)
        if i < len(self.positions) and self.positions[i] <= hi + ENTRY_TOLERANCE_S:
            return True
        return any(s < hi and e > lo for s, e in self.g2_use)

    def covers(self, since, until):
        return any((lo is None or lo < since) and hi >= until for lo, hi in self.coverage)

    def not_smart_shown(self, driving, end):
        """Whether the card shows that no smart tachograph recorded this driving."""
        if end < SMART_FROM:
            return True
        # Only a second-generation card tells the two apart: a smart tachograph
        # writes its second application, a first-generation unit cannot.
        if not (self.g2_card and self.g2_use):
            return False
        return all(any(s - ENTRY_TOLERANCE_S <= a and b <= e + ENTRY_TOLERANCE_S
                       for s, e in self.sessions) for a, b in driving)


def _periods(segments, active_kinds):
    """``(before, block, after)``: the activity between two stretches of at least 9 h without any.

    ``before`` / ``after`` are the segments of that stretch, ``None`` at an edge
    of the data without one.
    """
    stretches, run = [], []
    for segment in segments:
        if segment[2] in active_kinds:
            run = []
            stretches.append((False, [segment]))
        elif run:
            run.append(segment)
        else:
            run = [segment]
            stretches.append((True, run))
    parts: list = []                              # alternating separators and blocks
    for resting, items in stretches:
        separator = resting and sum(e - s for s, e, _ in items) >= PERIOD_BREAK_S
        if separator:
            parts.append((True, list(items)))
        elif parts and not parts[-1][0]:
            parts[-1][1].extend(items)
        else:
            parts.append((False, list(items)))
    for i, (separator, items) in enumerate(parts):
        if not separator:
            before = parts[i - 1][1] if i else None
            after = parts[i + 1][1] if i + 1 < len(parts) else None
            yield before, items, after


def _joined(segments, bridges, rest):
    """``segments`` with the art. 9(1) interruptions ``bridges`` read as rest."""
    return [(s, e, rest if any(lo <= s and e <= hi for lo, hi in bridges) else k) for s, e, k in segments]


def judge(segments, manual, out_of_scope, downloads, *, drive, work, available, unknown,
          rest, bridges=(), crossings=()):
    """The countries missing, and how many daily working periods were judged.

    ``segments`` are the timeline's ``(start, end, kind)``; ``manual`` the work
    and availability entered by hand; ``out_of_scope`` the OUT intervals;
    ``downloads`` the :func:`evidence` of each download; ``drive`` to ``rest``
    are the segment kinds. ``bridges`` are the art. 9(1) interruptions of a rest
    on a ferry or train: they are part of the rest, not a working period of
    their own. Activity within an hour of one of the ``crossings`` next to the
    start or end of a period makes that side doubtful.
    """
    record = _Record(downloads)
    active_kinds = (drive, work, available)
    manual_starts = [s for s, _ in manual]

    def by_hand(segment):
        i = bisect_right(manual_starts, segment[0]) - 1
        return i >= 0 and segment[0] < manual[i][1]

    def aboard(lo, hi):
        """Whether activity in ``lo``-``hi`` is within an hour of a ferry/train crossing."""
        return any(k in active_kinds and s < hi and e > lo
                   and any(e > begin - _HOUR and s < end + _HOUR for begin, end in crossings)
                   for s, e, k in segments)

    missing: list[Missing] = []
    #: side -> the periods the buffers no longer reach.
    forgotten: dict[str, list[Missing]] = {SIDE_START: [], SIDE_END: []}
    judged = 0
    for before, block, after in _periods(_joined(segments, bridges, rest), active_kinds):
        active = [s for s in block if s[2] in active_kinds]
        driving = [(s, e) for s, e, k in active if k == drive]
        if not driving and not any(k == work for _, _, k in active):
            continue
        a, b = active[0][0], active[-1][1]
        if a < APPLIES_FROM:
            continue
        judged += 1
        if record.located(a, b):                 # art. 34(7) last subparagraph
            continue
        first = before[0][0] if before else block[0][0]
        last = after[-1][1] if after else block[-1][1]
        shared = []
        if not driving:
            shared.append(DOUBT_NO_DRIVING)
        if any(s < b and e > a for s, e, *_ in out_of_scope):
            shared.append(DOUBT_OUT)
        if record.partial or not record.coverage or any(
                t is None or first <= t <= last + ENTRY_TOLERANCE_S for t in record.unreadable):
            shared.append(DOUBT_UNREADABLE)
        # Without any coverage (a cut or broken file) that is DOUBT_UNREADABLE, not age.
        old = not record.partial and bool(record.coverage) and not record.covers(first, b)
        # A rest that reaches an edge of the data may go on, or hide an entry, beyond it.
        first_edge = before is None or before[0][0] <= segments[0][0]
        last_edge = after is None or after[-1][1] >= segments[-1][1]
        if not record.not_smart_shown(driving, b):
            shared.append(DOUBT_SMART)
        too_long = b - a > _DAY

        no_begin = not record.types(first, a + ENTRY_TOLERANCE_S, _BEGIN_ENTERED)
        if no_begin and old:
            forgotten[SIDE_START].append(Missing(SIDE_START, a, b, (first, last), (DOUBT_BUFFER,)))
        elif no_begin:
            doubts = list(shared)
            if (too_long or first_edge or any(k == unknown for _, _, k in before)
                    or by_hand(active[0])):
                doubts.insert(0, DOUBT_BOUNDARY)
            if record.types(first, b - 1, _BEGIN_ANY):
                doubts.append(DOUBT_ENTRY_ELSEWHERE)
            if aboard(first, a + ENTRY_TOLERANCE_S):
                doubts.append(DOUBT_CROSSING)
            missing.append(Missing(SIDE_START, a, b, (first, last), tuple(doubts)))

        # Past the next activity an end entry belongs to that period; only at
        # the end of the data is there none to take it.
        until = last + ENTRY_TOLERANCE_S if last >= segments[-1][1] else last
        no_end = not record.types(b - ENTRY_TOLERANCE_S, until, _END_ENTERED)
        if no_end and old:
            forgotten[SIDE_END].append(Missing(SIDE_END, a, b, (first, last), (DOUBT_BUFFER,)))
        elif no_end:
            doubts = list(shared)
            if (too_long or last_edge or any(k == unknown for _, _, k in after)
                    or by_hand(active[-1])):
                doubts.insert(0, DOUBT_BOUNDARY)
            if record.types(a + 1, until, _END_ANY):
                doubts.append(DOUBT_ENTRY_ELSEWHERE)
            if aboard(b - ENTRY_TOLERANCE_S, last):
                doubts.append(DOUBT_CROSSING)
            later = record.next_entry(until)
            # Annex IC requirement 59: an end entered at a withdrawal is temporary
            # until a begin is entered; the next end overwrites it.
            if (later and later[1] in _END_ANY and record.g2_card
                    and record.located(later[0] - ENTRY_TOLERANCE_S, later[0])
                    and not record.types(b, later[0], _BEGIN_ANY)):
                doubts.append(DOUBT_OVERWRITTEN)
            missing.append(Missing(SIDE_END, a, b, (first, last), tuple(doubts)))
    for items in forgotten.values():
        if items:
            head, tail = items[0], items[-1]
            missing.append(head._replace(end=tail.end, window=(head.window[0], tail.window[1]),
                                         periods=len(items)))
    return missing, judged
