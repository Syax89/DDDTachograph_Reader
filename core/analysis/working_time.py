"""Indicative working-time analysis under Directive 2002/15/EC (Italy: D.Lgs. 234/2007).

What it does
------------
:func:`analyse_result` reads the activity of a driver-card download as the
working time of a mobile worker: the breaks of art. 5, the 48 h / 60 h weekly
limits of art. 4 and the 10 h limit of art. 7 when night work is performed.
Every result is **indicative**, never a legal determination, and none of it
enters the counts of :mod:`core.analysis.regulation_561`.

The timeline is the one of :func:`core.analysis.regulation_561.build_timeline`;
the rules are this module's own (the breaks of art. 5 are not those of art. 7
of Regulation (EC) No 561/2006). Every time, week and night hour is UTC.

What is an infringement
-----------------------
Only a break rule the card proves (``"infringement"``). Everything else that
looks exceeded is ``"indeterminate"``: the weekly limits and the night limit,
which collective agreements or national law may change (art. 8(1)), and every
result that rests on something the card does not say.

Readings (where the texts leave one open, the one that cannot make a false
infringement)
------------------------------------------------------------------------
* **Working time** is driving and other work (DRIVE, WORK), as marked on the
  card. A period of availability (AVAILABLE) is not counted as working time
  (art. 3(a)-(b); national law or a collective agreement may say otherwise).
* **Out-of-scope (OUT) driving.** Both readings read it out of scope for
  Regulation (EC) No 561/2006. For this Directive the favourable reading takes
  OUT driving as rest and the unfavourable one as work: a result that appears
  only when OUT is counted as work is indeterminate ("To be checked"), never an
  infringement.
* **Break** is recorded rest (REST) of at least 15 min; parts are added up
  (art. 5(2): "subdivided into periods of at least 15 minutes each").
* **A working day** is the work between two daily rests: a stretch with no work
  holding 9 h of rest in one piece, or holding unrecorded time and lasting 9 h.
  The texts do not define the day; a shorter rest joins two days and then counts
  as a break of that day.
* **6 consecutive hours (art. 5(1)).** Work between two breaks. For an
  infringement the work must also be unbroken by 15 min or more of
  availability or unrecorded time; when only such time separates two stretches
  that add up to more than 6 h, the result is indeterminate.
* **Break total (art. 5(1)).** More than 6 h and up to 9 h of work need 30 min
  of break, more than 9 h need 45 min. Indeterminate when the availability and
  unrecorded time of the day could make up the difference, or when the data
  start or end inside the day.
* **Night (art. 3(h)-(i), art. 7).** Night time is a period of at least four
  hours between 00:00 and 07:00 whose hours national law fixes. Work that
  touches 01:00-04:00 UTC is taken as possible night work (it covers the
  03:00-04:00 local hour at UTC+0 to UTC+2). This is a reading: the national
  night is set by the local clock, and at other offsets that window does not
  match every admissible night period. Night results stay To be checked, never
  an infringement. Work between 21:00 and 07:00 UTC that does not touch
  01:00-04:00 is only noted as possibly night work: the night is set by the
  local clock, and in summer it is 22:00-05:00 UTC in Italy. The 21:00-07:00
  window is the 00:00-07:00 local ones at UTC+0 to UTC+3 put together.
* **10 hours (art. 7(1)).** A result is a working day whose own work is over
  10 h within 24 h that hold its own night work. The Directive limits the
  "daily" working time "in each 24 period", so whether 24 h that take in parts
  of two working days count is uncertain: those periods are no results. They
  are listed apart (``night_across_days``) under one note.
* **Week** Monday 00:00 to Sunday 24:00 (art. 3(g)).
* **4 months (art. 4).** Any four months ending at the end of a week (or of the
  data), the average being the work divided by the weeks of the period. The
  four months are a reading: the texts fix them for the 60 h case, and a
  collective agreement may use up to 6 months (art. 8(2)). Judged
  only when the data reach back four months. When whole weeks have no data and
  the average of the other weeks is above 48 h, the result is indeterminate.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from calendar import monthrange
from datetime import datetime, timezone

from core.analysis import regulation_561 as r561

DIRECTIVE = "Directive 2002/15/EC (Italy: D.Lgs. 234/2007)"
DISCLAIMER = ("Indicative only; not a legal determination. Only what the card records is read: "
              "the working-time records of the employer are not this.")

_MINUTE = 60
_HOUR = 3600
_DAY = 86400
_WEEK = 7 * _DAY

WORKING = (r561.DRIVE, r561.WORK)

CONSECUTIVE_WORK_MIN = 6 * 60
BREAK_PART_MIN = 15
BREAK_OVER_6H_MIN = 30
LONG_DAY_MIN = 9 * 60
BREAK_OVER_9H_MIN = 45
DAY_END_REST_MIN = 9 * 60
NIGHT_WORK_DAY_MIN = 10 * 60
WEEK_MAX_MIN = 60 * 60
AVERAGE_WEEK_MIN = 48 * 60
REFERENCE_MONTHS = 4
#: Seconds after 00:00 UTC of the hour taken as night work (a reading, see above), and of the
#: widest night counted as possible: from 21:00 of the day before (hence below zero).
CERTAIN_NIGHT = (1 * _HOUR, 4 * _HOUR)
POSSIBLE_NIGHT = (-3 * _HOUR, 7 * _HOUR)

STATUS_INFRINGEMENT = r561.STATUS_INFRINGEMENT
STATUS_INDETERMINATE = r561.STATUS_INDETERMINATE

RULE_CONSECUTIVE = "consecutive_work"
RULE_BREAKS = "break_total"
RULE_NIGHT = "night_work_day"
RULE_WEEK = "week_60h"
RULE_AVERAGE = "average_48h"
RULES = {
    RULE_CONSECUTIVE: ("Dir. 2002/15 art. 5(1)", "No more than 6 hours of work without a break"),
    RULE_BREAKS: ("Dir. 2002/15 art. 5(1)-(2)", "Break of 30 min (45 min over 9 h) in a working day"),
    RULE_NIGHT: ("Dir. 2002/15 art. 7(1)", "10 hours of work in 24 h with night work"),
    RULE_WEEK: ("Dir. 2002/15 art. 4", "60 hours of work in a week"),
    RULE_AVERAGE: ("Dir. 2002/15 art. 4", "Average of 48 hours a week over 4 months"),
}

#: Why a result is indeterminate, by code (``finding["reasons"]``).
REASONS = {
    "availability": "Time marked as availability is not counted as a break, but a break may have been marked that way.",
    "unrecorded": "Unrecorded time may hide a break or rest.",
    "data_edge": "The data start or end inside this working day.",
    "night_derogation": ("General rule: collective agreements or national law may derogate (art. 8(1)), "
                         "and the program does not know which apply."),
    "week_derogation": "A collective agreement may set other limits.",
    "missing_weeks": "Some weeks of the period have no data.",
    "out_of_scope": ("This result depends on driving recorded as out of scope (OUT) being counted as work; "
                     "the card does not say whether that time was work or rest."),
}

NOT_ASSESSED = (
    "Penalties.",
    "Derogations of collective agreements or national law, and compensation for night work.",
    "Rest periods (art. 6): see the driving and rest times under Regulation (EC) No 561/2006.",
    "The working-time records of the employer (art. 9) and work not marked on the card.",
    "Vehicle-unit downloads.",
)

#: Notes every report carries, whatever the data.
FIXED_NOTES = (
    ("marked_activities", "Working time is driving and other work as marked on the card."),
    ("utc", "Weeks, days and night hours are in UTC, the time the tachograph records, not local time. "
            "The night is set by the local clock; the times here are in UTC and differ from local "
            "time by up to 3 hours."),
    ("reference_period", "The 4-month period is the program's reading: the texts fix it for the 60-hour "
                         "case; a collective agreement may use up to 6 months."),
    ("other_employers", "Work for other employers is not on the card (art. 4(b) counts it): "
                        "the hours are a minimum."),
    ("self_employed", "The card does not say whether the holder is self-employed."),
    ("derogations", "Collective agreements or national law may derogate from the weekly and "
                    "night limits (art. 8(1)), not from the breaks."),
)


class _Block:
    """The time without work between two stretches of work."""

    def __init__(self, start, end, segments):
        self.length = end - start
        longest = 0
        self.rest = 0               # recorded rest in parts of at least 15 min
        unknown = False
        for s, e, kind in segments:
            if kind == r561.REST:
                longest = max(longest, e - s)
                if e - s >= BREAK_PART_MIN * _MINUTE:
                    self.rest += e - s
            elif kind == r561.UNKNOWN:
                unknown = True
        self.ends_day = longest >= DAY_END_REST_MIN * _MINUTE or (
            unknown and self.length >= DAY_END_REST_MIN * _MINUTE)
        #: Time that may have been a break although not recorded as one.
        self.doubt = self.length - self.rest if self.length - self.rest >= BREAK_PART_MIN * _MINUTE else 0
        self.reasons = set()
        if self.doubt:
            if unknown:
                self.reasons.add("unrecorded")
            if any(kind == r561.AVAILABLE for _s, _e, kind in segments):
                self.reasons.add("availability")


def _work_runs(segments):
    """Maximal ``[start, end]`` stretches of driving and other work."""
    runs = []
    for start, end, kind in segments:
        if kind not in WORKING:
            continue
        if runs and runs[-1][1] == start:
            runs[-1][1] = end
        else:
            runs.append([start, end])
    return runs


class _Segments:
    def __init__(self, segments):
        self.items = segments
        self.starts = [s for s, _e, _k in segments]

    def between(self, t0, t1):
        """The segments of ``[t0, t1)``, clipped."""
        i = max(0, bisect_right(self.starts, t0) - 1)
        out = []
        while i < len(self.items) and self.items[i][0] < t1:
            s, e, k = self.items[i]
            if e > t0:
                out.append((max(s, t0), min(e, t1), k))
            i += 1
        return out


class _Work:
    """Seconds of work in any interval, by prefix sums over the work runs."""

    def __init__(self, runs):
        self.starts = [s for s, _e in runs]
        self.ends = [e for _s, e in runs]
        self.before = [0]
        for s, e in runs:
            self.before.append(self.before[-1] + e - s)

    def until(self, t):
        i = bisect_right(self.starts, t)
        if not i:
            return 0
        return self.before[i - 1] + min(t, self.ends[i - 1]) - self.starts[i - 1]

    def between(self, t0, t1):
        return self.until(t1) - self.until(t0)


def _days(timeline, segments, runs):
    """Working days: ``(runs, blocks between them, open)``; ``open``: cut by an edge of the data."""
    if not runs:
        return
    blocks = [_Block(a[1], b[0], segments.between(a[1], b[0])) for a, b in zip(runs, runs[1:], strict=False)]
    before = _Block(timeline.start, runs[0][0], segments.between(timeline.start, runs[0][0]))
    after = _Block(runs[-1][1], timeline.end, segments.between(runs[-1][1], timeline.end))
    cut = [i for i, block in enumerate(blocks) if block.ends_day]
    firsts = [0, *(i + 1 for i in cut)]
    lasts = [*cut, len(runs) - 1]
    for first, last in zip(firsts, lasts, strict=True):
        is_open = (first == 0 and not before.ends_day) or (last == len(runs) - 1 and not after.ends_day)
        yield runs[first:last + 1], blocks[first:last], is_open


def _finding(rule, status, start, end, measured, limit, text, reasons=(), **extra):
    article, _title = RULES[rule]
    reasons = sorted(reasons)
    return {
        "rule": rule, "article": article, "status": status,
        "start": r561.iso_utc(start), "end": r561.iso_utc(end),
        "measured": int(measured), "limit": int(limit), "unit": "min",
        "reasons": reasons,
        "explanation": " ".join([text, *(REASONS[code] for code in reasons)]),
        **extra,
    }


def _stretches(runs, blocks, breaks_on_doubt):
    """Split a working day at its breaks (and, asked so, at doubtful blocks):
    ``(start, end, work seconds, reasons of the doubtful blocks inside)``."""
    start, work, reasons = runs[0][0], runs[0][1] - runs[0][0], set()
    for i, block in enumerate(blocks):
        next_start, next_end = runs[i + 1]
        if block.rest or (breaks_on_doubt and block.doubt):
            yield start, runs[i][1], work, reasons
            start, work, reasons = next_start, 0, set()
        else:
            reasons |= block.reasons
        work += next_end - next_start
    yield start, runs[-1][1], work, reasons


def _consecutive(runs, blocks):
    limit = CONSECUTIVE_WORK_MIN * _MINUTE
    certain = [(s, e, w) for s, e, w, _r in _stretches(runs, blocks, True) if w > limit]
    found = [_finding(RULE_CONSECUTIVE, STATUS_INFRINGEMENT, s, e, w // _MINUTE, CONSECUTIVE_WORK_MIN,
                      f"{r561.format_minutes(w // _MINUTE)} of work with no break of at least 15 min.")
             for s, e, w in certain]
    for start, end, work, reasons in _stretches(runs, blocks, False):
        if work > limit and not any(start <= s < end for s, _e, _w in certain):
            found.append(_finding(
                RULE_CONSECUTIVE, STATUS_INDETERMINATE, start, end, work // _MINUTE, CONSECUTIVE_WORK_MIN,
                f"{r561.format_minutes(work // _MINUTE)} of work with no recorded break.", reasons))
    return found


def _break_total(runs, blocks, is_open):
    work = sum(e - s for s, e in runs) // _MINUTE
    if work <= CONSECUTIVE_WORK_MIN:
        return []
    needed = BREAK_OVER_9H_MIN if work > LONG_DAY_MIN else BREAK_OVER_6H_MIN
    taken = sum(block.rest for block in blocks) // _MINUTE
    if taken >= needed:
        return []
    doubt = sum(block.doubt for block in blocks) // _MINUTE
    reasons = set()
    if taken + doubt >= needed:
        for block in blocks:
            reasons |= block.reasons
    if is_open:
        reasons.add("data_edge")
    status = STATUS_INDETERMINATE if reasons else STATUS_INFRINGEMENT
    return [_finding(
        RULE_BREAKS, status, runs[0][0], runs[-1][1], taken, needed,
        f"{r561.format_minutes(work)} of work in the working day with {taken} min of break "
        f"({needed} min needed).", reasons, work_min=work)]


def _day_hits(t0, t1, hours):
    """Whether ``[t0, t1)`` overlaps the daily window ``hours`` (seconds after 00:00;
    a negative start is on the day before)."""
    day = t0 - t0 % _DAY
    while day + hours[0] < t1:
        if t0 < day + hours[1] and t1 > day + hours[0]:
            return True
        day += _DAY
    return False


def _over_ten_hours(runs, skip=()):
    """``(start, end, seconds)`` of the worst 24 h of each cluster of 24 h windows with
    over 10 h of the work of ``runs`` that hold night work of ``runs``. Windows that
    take in any of the ``skip`` periods are left out."""
    night = []
    for start, end in runs:
        day = start - start % _DAY
        while day < end:
            s, e = max(start, day + CERTAIN_NIGHT[0]), min(end, day + CERTAIN_NIGHT[1])
            if s < e:
                night.append((s, e))
            day += _DAY
    if not night:
        return []
    work, night_work = _Work(runs), _Work(night)
    # The work of a 24 h window peaks where it starts with a run or ends with one, or
    # where it just still reaches a piece of night work or clears a skipped period.
    starts = {s for s, _e in runs} | {e - _DAY for _s, e in runs}
    starts |= {s - _DAY + _MINUTE for s, _e in night} | {e - _MINUTE for _s, e in night}
    starts |= {b for _a, b in skip} | {a - _DAY for a, _b in skip}
    limit = NIGHT_WORK_DAY_MIN * _MINUTE
    clusters = []                                    # [end of the cluster, seconds, window start]
    for t in sorted(starts):
        seconds = work.between(t, t + _DAY)
        if seconds <= limit or not night_work.between(t, t + _DAY):
            continue
        if any(t < b and t + _DAY > a for a, b in skip):
            continue
        if clusters and t < clusters[-1][0]:
            clusters[-1][0] = t + _DAY
            if seconds > clusters[-1][1]:
                clusters[-1][1:] = [seconds, t]
        else:
            clusters.append([t + _DAY, seconds, t])
    found = []
    for _end, seconds, t in clusters:
        first = bisect_right(work.ends, t)
        last = bisect_left(work.starts, t + _DAY) - 1
        found.append((max(t, work.starts[first]), min(t + _DAY, work.ends[last]), seconds))
    return found


def _night(runs, days):
    """The results of the 10 h limit, one per working day over it on its own, and the
    periods that are over it only when two working days are counted together."""
    alone = [period for day_runs in days for period in _over_ten_hours(day_runs)]
    found = [_finding(
        RULE_NIGHT, STATUS_INDETERMINATE, start, end, seconds // _MINUTE, NIGHT_WORK_DAY_MIN,
        f"{r561.format_minutes(seconds // _MINUTE)} of work within 24 hours that include work between "
        "01:00 and 04:00 UTC, which may be night work (the national night is set by the local clock).",
        {"night_derogation"}) for start, end, seconds in alone]
    across = [{"start": r561.iso_utc(start), "end": r561.iso_utc(end), "measured": seconds // _MINUTE,
               "limit": NIGHT_WORK_DAY_MIN, "unit": "min"}
              for start, end, seconds in _over_ten_hours(runs, [(s, e) for s, e, _w in alone])]
    return found, across


def _months_before(t, months):
    when = datetime.fromtimestamp(t, tz=timezone.utc)
    index = when.year * 12 + when.month - 1 - months
    year, month = index // 12, index % 12 + 1
    if year < 1:
        return 0
    return int(when.replace(year=year, month=month, day=min(when.day, monthrange(year, month)[1])).timestamp())


def _weeks(timeline, segments):
    """One entry per week that has data: its drive, other work and availability."""
    starts = set()
    for start, end, kind in segments.items:
        if kind != r561.UNKNOWN:
            starts.update(range(r561._week_start(start), end, _WEEK))
    out = []
    for week in sorted(starts):
        totals = dict.fromkeys((r561.DRIVE, r561.WORK, r561.AVAILABLE, r561.UNKNOWN), 0)
        for s, e, kind in segments.between(week, week + _WEEK):
            if kind in totals:
                totals[kind] += (e - s) // _MINUTE
        out.append({"start": week, "drive_min": totals[r561.DRIVE], "work_min": totals[r561.WORK],
                    "working_min": totals[r561.DRIVE] + totals[r561.WORK],
                    "available_min": totals[r561.AVAILABLE], "unrecorded_min": totals[r561.UNKNOWN],
                    "average_4_months_min": None})
    return out


def _average(timeline, work, weeks):
    """Average weekly work over every 4 months the data reach back over."""
    with_data = [week["start"] for week in weeks]
    by_start = {week["start"]: week for week in weeks}
    ends = sorted({min(start + _WEEK, timeline.end) for start in with_data})
    exceeded = []                                  # (start, end, average min, recorded average, missing)
    for end in ends:
        start = _months_before(end, REFERENCE_MONTHS)
        if start < timeline.start:
            continue
        seconds = work.between(start, end)
        length = (end - start) / _WEEK
        inside = bisect_left(with_data, end) - bisect_right(with_data, start - _WEEK)
        possible = -((r561._week_start(start) - end) // _WEEK)       # weeks touching the period
        missing = max(0, possible - inside)
        average = seconds / _MINUTE / length
        recorded = seconds / _MINUTE / max(length - missing, 1)
        week = by_start.get(r561._week_start(end - 1))
        if week is not None:
            week["average_4_months_min"] = int(average)
        if average > AVERAGE_WEEK_MIN or (missing and recorded > AVERAGE_WEEK_MIN):
            exceeded.append((start, end, average, recorded, missing))
    clusters = []
    for item in exceeded:
        if clusters and item[0] < clusters[-1][-1][1]:
            clusters[-1].append(item)
        else:
            clusters.append([item])
    found = []
    for cluster in clusters:
        start, end, average, recorded, missing = max(cluster, key=lambda x: (x[2], x[3]))
        reasons = {"week_derogation"}
        value = average
        text = (f"Average of {r561.format_minutes(int(average))} of work a week over the 4 months "
                f"(limit 48h00).")
        if missing:
            reasons.add("missing_weeks")
            if average <= AVERAGE_WEEK_MIN:
                value = recorded
                text = (f"Average of {r561.format_minutes(int(recorded))} of work a week over the weeks "
                        f"with data of these 4 months ({missing} without): the 48 h limit cannot be judged.")
        found.append(_finding(RULE_AVERAGE, STATUS_INDETERMINATE, start, end, int(value), AVERAGE_WEEK_MIN,
                              text, reasons, weeks_without_data=missing,
                              over_weeks_with_data=bool(missing) and average <= AVERAGE_WEEK_MIN))
    return found


def _report(status, message, findings=(), **extra):
    findings = list(findings)
    by_rule = {}
    for rule, (article, title) in RULES.items():
        by_rule[rule] = {
            "article": article, "title": title,
            "infringement": sum(1 for f in findings if f["rule"] == rule and f["status"] == STATUS_INFRINGEMENT),
            "indeterminate": sum(1 for f in findings if f["rule"] == rule and f["status"] == STATUS_INDETERMINATE),
        }
    return {
        "status": status, "message": message, "directive": DIRECTIVE, "disclaimer": DISCLAIMER,
        "summary": {
            "infringements": sum(1 for f in findings if f["status"] == STATUS_INFRINGEMENT),
            "indeterminate": sum(1 for f in findings if f["status"] == STATUS_INDETERMINATE),
            "by_rule": by_rule,
        },
        "findings": findings,
        #: Over 10 h in 24 only with two working days together: listed, not judged.
        "night_across_days": [],
        "not_assessed": list(NOT_ASSESSED),
        **extra,
    }


def _evaluate_segments(timeline, raw_segments):
    """All the findings, weeks and totals of one reading of the timeline."""
    segments = _Segments(raw_segments)
    runs = _work_runs(raw_segments)
    work = _Work(runs)
    findings = []
    night_days = possible_night_days = doubt_in_days = 0
    days_worked = []
    for day_runs, blocks, is_open in _days(timeline, segments, runs):
        days_worked.append(day_runs)
        findings += _consecutive(day_runs, blocks)
        findings += _break_total(day_runs, blocks, is_open)
        if any(_day_hits(s, e, CERTAIN_NIGHT) for s, e in day_runs):
            night_days += 1
        elif any(_day_hits(s, e, POSSIBLE_NIGHT) for s, e in day_runs):
            possible_night_days += 1
        doubt_in_days += sum(b.doubt for b in blocks if "unrecorded" in b.reasons)
    night_found, night_across = _night(runs, days_worked)
    findings += night_found
    weeks = _weeks(timeline, segments)
    for week in weeks:
        if week["working_min"] > WEEK_MAX_MIN:
            start = week["start"]
            findings.append(_finding(
                RULE_WEEK, STATUS_INDETERMINATE, start, min(start + _WEEK, timeline.end),
                week["working_min"], WEEK_MAX_MIN,
                f"{r561.format_minutes(week['working_min'])} of work in the week (absolute limit 60 hours, "
                "allowed only if the 4-month average stays within 48 hours).",
                {"week_derogation"}))
    findings += _average(timeline, work, weeks)
    order = list(RULES)
    findings.sort(key=lambda f: (f["start"], order.index(f["rule"]), f["end"]))
    totals = {
        "working_min": sum(week["working_min"] for week in weeks),
        "available_min": sum(week["available_min"] for week in weeks),
        "unrecorded_in_working_days_min": doubt_in_days // _MINUTE,
        "night_work_days": night_days,
        "possible_night_work_days": possible_night_days,
    }
    return findings, night_across, weeks, totals


def _overlaps(a, b):
    return a["start"] < b["end"] and b["start"] < a["end"]


def _combine_readings(unfavourable, favourable):
    """Keep a result only if it stands in both readings; otherwise mark it To be checked."""
    def matches(finding, others):
        return [other for other in others
                if other["rule"] == finding["rule"] and _overlaps(finding, other)]

    def uncertain(finding):
        reasons = sorted(set(finding["reasons"]) | {"out_of_scope"})
        return {**finding, "status": STATUS_INDETERMINATE, "reasons": reasons,
                "explanation": f"{finding['explanation'].rstrip()} {REASONS['out_of_scope']}"}

    # OUT can join two stretches or whole days. Keep each proven stretch with its
    # own times and measurements, even if they overlap a single longer finding.
    out = []
    for finding in favourable:
        overlapping = matches(finding, unfavourable)
        if overlapping and (finding["status"] != STATUS_INFRINGEMENT
                            or any(other["status"] == STATUS_INFRINGEMENT for other in overlapping)):
            out.append(finding)
        else:
            out.append(uncertain(finding))
    for finding in unfavourable:
        if not matches(finding, favourable):
            out.append(uncertain(finding))
    order = list(RULES)
    out.sort(key=lambda f: (f["start"], order.index(f["rule"]), f["end"]))
    return out


def analyse_days(days, conditions=None, *, generation=None) -> dict:
    """Analyse one driver's day records (``results["activities"]`` of a card)."""
    timeline = r561.build_timeline(days, conditions, generation)
    if timeline is None:
        return _report("no_data", "No dated activity record to analyse.")
    raw = list(timeline.segments)
    findings, night_across, weeks, totals = _evaluate_segments(timeline, raw)
    out_intervals = [(s, e) for s, e, _certain in timeline.out_of_scope]
    if out_intervals:
        # Double reading as for Regulation (EC) No 561/2006: the favourable one reads
        # OUT driving as rest, the other as work. A result that depends on that choice
        # is To be checked, never an infringement.
        favourable_segments = r561._merge(r561._relabel(raw, out_intervals, r561.DRIVE, r561.REST))
        favourable, *_ = _evaluate_segments(timeline, favourable_segments)
        findings = _combine_readings(findings, favourable)
    out_min = sum(max(0, min(e, timeline.end) - max(s, timeline.start))
                  for s, e, _certain in timeline.out_of_scope) // _MINUTE
    totals = {**totals, "out_of_scope_min": out_min}
    notes = []
    if out_min:
        notes.append(("out_of_scope", "Driving recorded as out of scope (OUT) is counted as work only in "
                                      "the unfavourable reading: results that depend on it are To be checked."))
    if totals["available_min"]:
        notes.append(("availability", f"{r561.format_minutes(totals['available_min'])} of availability are "
                                      "not counted as working time; national law or a collective agreement may say otherwise."))
    if totals["unrecorded_in_working_days_min"]:
        notes.append(("unrecorded", f"{r561.format_minutes(totals['unrecorded_in_working_days_min'])} of "
                                    "unrecorded time inside working days: breaks or rest may be missing."))
    if totals["possible_night_work_days"]:
        notes.append(("possible_night", f"{totals['possible_night_work_days']} working day(s) with work between 21:00 and "
                                        "07:00 UTC but not between 01:00 and 04:00: possibly night work, "
                                        "not judged (the night is set by the local clock, and in summer "
                                        "it is 22:00-05:00 UTC in Italy)."))
    if night_across:
        notes.append(("night_across_days", f"{len(night_across)} period(s) over 10 hours of work in 24 "
                      "with work between 01:00 and 04:00 UTC (possibly night work) appear only when two working "
                      "days are counted together. The "
                      "Directive limits the \"daily\" working time \"in each 24 period\" (art. 7(1)), "
                      "so this reading is uncertain: they are not listed among the results."))
    notes += FIXED_NOTES
    return _report(
        "analysed", "Driver card activity read as one driver's working time.", findings,
        period={"start": r561.iso_utc(timeline.start), "end": r561.iso_utc(timeline.end),
                "days_recorded": timeline.days, "days_missing": timeline.missing_days},
        totals=totals,
        night_across_days=night_across,
        weeks=[{**week, "start": r561.iso_utc(week["start"])[:10]} for week in weeks],
        notes=[{"code": code, "text": text} for code, text in notes])


def analyse_result(result) -> dict:
    """Analyse a parsed download; vehicle-unit downloads are ``not_applicable``."""
    if ((result or {}).get("metadata") or {}).get("is_vu"):
        return _report("not_applicable", "Vehicle-unit download: its activity is not one driver's working time.")
    data = result or {}
    return analyse_days(data.get("activities") or [], data.get("specific_conditions") or [],
                        generation=(data.get("metadata") or {}).get("generation"))


def format_report(report) -> list[str]:
    """Plain-text lines for a report from :func:`analyse_result`."""
    lines = ["=" * 60, "WORKING TIME - " + DIRECTIVE.upper(), "=" * 60, report["disclaimer"]]
    if report["status"] != "analysed":
        lines += ["", report["message"], "=" * 60]
        return lines
    period = report["period"]
    summary = report["summary"]
    lines += [
        "",
        f"Period (UTC): {period['start']} to {period['end']} ({period['days_recorded']} days recorded, "
        f"{period['days_missing']} missing)",
        "These results are not counted among those of Regulation (EC) No 561/2006.",
        f"Infringements (breaks): {summary['infringements']}   To be checked: {summary['indeterminate']}",
        "",
        f"{'Rule':<79}{'Infr.':>7}{'Check':>8}",
    ]
    for item in summary["by_rule"].values():
        name = f"{item['article']} {item['title']}"
        lines.append(f"{name:<79}{item['infringement']:>7}{item['indeterminate']:>8}")
    if report["findings"]:
        lines.append("")
    for finding in report["findings"]:
        status = "INFRINGEMENT" if finding["status"] == STATUS_INFRINGEMENT else "TO BE CHECKED"
        lines.append(f"[{status}] {finding['article']} {finding['start']} -> {finding['end']}")
        lines.append(f"    {finding['explanation']}")
    if report["night_across_days"]:
        lines += ["", "Over 10 hours in 24 only across two working days (not results, see Notes):"]
        lines += [f"  {item['start']} -> {item['end']}  {r561.format_minutes(item['measured'])}"
                  for item in report["night_across_days"]]
    if report["weeks"]:
        lines += ["", f"{'Week of':<12}{'Drive':>8}{'Work':>8}{'Total':>8}{'Avail.':>8}{'4-month avg':>13}"]
        for week in report["weeks"]:
            average = week["average_4_months_min"]
            lines.append(
                f"{week['start']:<12}" + "".join(
                    f"{r561.format_minutes(week[key]):>8}"
                    for key in ("drive_min", "work_min", "working_min", "available_min"))
                + f"{r561.format_minutes(average) if average is not None else '-':>13}")
    lines += ["", "Notes:"]
    lines += [f"  - {note['text']}" for note in report["notes"]]
    lines += ["", "Not assessed:"]
    lines += [f"  - {item}" for item in report["not_assessed"]]
    lines.append("=" * 60)
    return lines
