"""Indicative driving- and rest-time analysis under Regulation (EC) No 561/2006.

What it does
------------
:func:`analyse_result` takes a parsed driver-card download and judges its
recorded activity against the driving-time, break and rest rules of
Regulation (EC) No 561/2006 (as amended by Regulation (EU) 2020/1054). Every
result is **indicative**: it reads only what the card recorded, it models a
subset of the Regulation, and it is never a legal determination about a driver.

The analysis is deterministic. It never reads the wall clock; every time is
UTC, the time base the tachograph records in.

Timeline
--------
The day records (``results["activities"]``) are concatenated into one
continuous UTC timeline. Each day is segmented by
:func:`core.utils.activity_stats.day_segments` — the same routine the totals
and the GUI chart use — after folding the card's two slot labels into one
timeline (a driver card belongs to one driver; the slot only says where the
card sat). A day missing between two recorded days is UNKNOWN, as is a
card-not-inserted period and anything after the ``recorded_until`` cut of the
last day. The data starts at 00:00 of the first recorded day and ends at that
cut (24:00 when there is none).

Readings of the Regulation
--------------------------
* **Break (art. 4(d), art. 7).** A break is "any period during which a driver
  may not carry out any driving or any other work and which is used
  exclusively for recuperation". Only REST counts. WORK is other work, and
  AVAILABLE (a period of availability) is not a break either: the driver must
  stay available to start work. A qualifying break is 45 min, or 15 min
  followed later by 30 min; a split's first part counts from the last
  qualifying break onward, even before driving resumes (the reading most
  favourable to the driver). Driving is cumulative between qualifying breaks;
  exactly 4 h 30 min is compliant.
* **Daily driving (art. 4(k), art. 6(1)).** Driving between the end of one
  daily (or weekly) rest and the start of the next, not per calendar day.
  9 h, extendable to 10 h at most twice per fixed week; an extension belongs to
  the week in which its daily driving period starts. A period above 10 h is an
  infringement on its own and is not also counted as an extension.
* **Weekly / fortnightly driving (art. 6(2), 6(3)).** Fixed weeks, Monday
  00:00 to Sunday 24:00 UTC; 56 h per week, 90 h per two consecutive weeks.
* **Daily rest (art. 4(g), art. 8(1), 8(2), 8(4)).** Within every 24 h after
  the end of the previous daily or weekly rest, the first REST period of which
  at least 9 h falls inside that window is the daily rest: regular when 11 h of
  it fall inside, or when a REST of at least 3 h lay entirely inside the window
  before it (the 3 h + 9 h split); otherwise reduced (art. 8(2): "the portion
  ... which falls within that 24-hour period"). The rule applies to a weekly
  rest that ends the window too. When no such rest exists, the window is an
  infringement and the walk resumes at the end of the next REST of at least
  9 h. At most three reduced daily rests between two weekly rests.
* **Weekly rest (art. 4(h), art. 8(6), 8(9)).** Any REST of at least 24 h is a
  weekly rest; at least 45 h is regular. It must start no later than six
  24-hour periods (144 h) after the end of the previous one, and any two
  consecutive fixed weeks need two weekly rests, at least one regular. A weekly
  rest that falls in two weeks "may be counted in either week, but not in both"
  (art. 8(9)): every such rest is given to one of its two weeks, and a pair of
  weeks fails only when no such choice satisfies every pair of weeks the data
  covers. A REST that spans a whole fixed week (leave) satisfies both pairs of
  weeks that week belongs to.
* **Compensation of a reduced weekly rest (art. 8(6b)-(7)).** A reduced
  weekly rest is made up en bloc by a later rest, taken before the end of the
  third week after its own week (the later week when it spans two, art. 8(9)).
  That rest holds the missing hours (45 h less the reduced rest) beyond its own
  needs: the 9 h it is attached to, or 45 h when it is 45 h or more. One rest may
  make up several reductions; the 9 h or 45 h count once and each reduction needs
  hours of its own. Where four consecutive calendar weeks hold more than two
  reduced weekly rests, only one per week is made up, the one closest to the
  six-day deadline (Commission guidance, not binding); a rest that spans two
  weeks counts in one of them (see :func:`_counted_weeks`). A required reduced
  rest does not itself make up another. When the reduced rest is next to another
  reduced weekly rest, the art. 8(6) derogation may apply and the finding is
  indeterminate (not for passenger transport). Data that end before the
  deadline are not judged.

Derogations the record cannot decide
------------------------------------
Where the Regulation allows a derogation whose conditions the card does not
record, a finding the derogation could lift is **indeterminate**, never an
infringement. The ``transport`` argument (``"goods"`` or ``"passenger"``) rules
out the derogations of the other sector; left ``None``, every one is possible.

* **Out of scope (art. 3, art. 6(5), art. 9(3)).** Driving inside an
  OutOfScope Begin/End pair of the card's SpecificConditions (EF 0x0522) is not
  driving time under the Regulation. It is read as other work (art. 6(5) and
  9(3) make commercial out-of-scope driving other work) in one reading and as
  rest in the other, since private use may be free time. An End without its
  Begin, or a Begin without its End, leaves the driving in doubt.
* **Ferry / train (art. 9(1)).** A regular daily or reduced weekly rest taken
  while the vehicle is on a ferry or train may be interrupted at most twice by
  other activities of at most 1 h in total. Around a recorded crossing the
  favourable reading joins such interruptions into one rest (at most two, 1 h
  in total, per rest, over any number of crossings), only when the rest
  without them reaches 11 h; the interruptions never count as rest, also inside
  the 24-hour window. Generation 1 records
  only the crossing time, not its end: the crossing is then assumed to last at
  most :data:`G1_CROSSING_SPAN_S` (an assumption, not a rule of the Regulation).
* **Two consecutive reduced weekly rests (art. 8(6) third subparagraph).**
  Allowed in international goods transport outside the Member State of
  establishment if any four consecutive weeks hold four weekly rests, two of
  them regular. A pair of weeks that fails only for want of a regular rest is
  indeterminate, unless a fully recorded four-week window around it already
  fails that condition.
* **Twelve-day derogation (art. 8(6a), as amended by Regulation (EU)
  2024/1258).** In a single occasional passenger service the weekly rest may be
  postponed for up to twelve 24-hour periods after a regular weekly rest. A
  weekly rest that starts later than 144 h but within 288 h after a regular (or
  unknown) weekly rest, and the pairs of weeks that gap touches, are
  indeterminate.
* **Occasional passenger services (Regulation (EU) 2024/1258, from 22 May
  2024).** Art. 7 third paragraph allows the break as two breaks of at least
  15 min each, 45 min in total (recital 8), in either order; art. 8(2a) allows
  the daily rest within 25 h once (twice in a service of eight days or more)
  when the day's driving is at most 7 h. A break or daily rest finding these
  would lift is indeterminate (the card records neither the kind of service
  nor where one starts or ends); before 22 May 2024 it stays an infringement.

Unrecorded time and the edges of the data
-----------------------------------------
Driving is never inferred from an unrecorded period. Whether an unrecorded
period was rest is not known either, so the whole analysis runs twice: once
reading every UNKNOWN period as rest (the reading most favourable to the
driver) and once reading it as not rest. A finding is an **infringement** only
when both readings produce it (the two findings overlap in time); a finding
only one reading produces is **indeterminate** — the record cannot decide it.

At the edges, a REST that touches the start or the end of the data has an
unknown length and is read as long enough for anything (a regular weekly
rest); the 24 h window still open at the end of the data is not judged; a
daily driving period cut by the start of the data is judged on the driving it
holds (a lower bound) but not counted as an extension, because the week it
started in is unknown; a fixed week the data does not fully cover is judged
only when its recorded driving already exceeds the limit.

Multi-manning (two drivers)
---------------------------
The card says of every activity recorded while it is inserted whether it was in
"crew" status; a manual entry made without the card says nothing about it. Driving
limits are the same for one driver and for two.

* **Daily rest (art. 4(o), art. 8(5)).** A daily driving period is multi-manned
  when every minute from one hour after its first driving (the second driver is
  optional in the first hour; Commission enforcement guidance, TRACE, not
  binding) to the start of the next rest of at least 9 h, or to the end of the
  30 h, is recorded in crew status. A rest of 9 h inside 30 h is then enough. A
  period with no crew status in its first 24 h (no second card in the
  tachograph) is a single driver's: art. 4(o) requires the second driver after
  the first hour, so solo driving recorded later than that excludes
  multi-manning. But one with work or availability entered by hand (card out, so
  no crew status either way) and no driving after the first hour does not show
  it. Any other period is mixed, a gap without crew status of any length
  included: the 24 h window is not applied against the driver, so what only that
  window fails is indeterminate, and what fails the 30 h window too is an
  infringement.
* **Reduced daily rests (art. 4(g), 8(4)).** A multi-manned driver's rest of 9 h
  to 11 h is a reduced daily rest like any other and counts toward the three,
  also when it ends between the 24th and the 30th hour, unless a rest of 3 h
  before it makes it a split regular one. A rest counts as proven where both
  readings of a mixed period agree; a count that needs a rest only one of them
  (or a rest running past the 30th hour) makes reduced is indeterminate. This
  includes a rest of 11 h or more of which less than 11 h lie inside the 30 h: a
  limit of this program, as readings of that case differ.
* **Break (art. 7 first and fourth paragraphs).** In crew status with the card in
  the co-driver slot, availability may be a break, or a part of a split break,
  taken in the vehicle driven by the other driver (Commission questions and
  answers, not binding: a team may split its break). The card does not record
  whether the driver was assisting, nor when, so any minute of that availability
  may have been break or not: one stretch can hold a break and, apart from it,
  the first part of a split one. A finding is an infringement only if it stands
  whichever of those minutes were breaks; otherwise it is indeterminate.

Country of the daily working period
-----------------------------------
One check comes from another act: art. 34(7) of Regulation (EU) No 165/2014,
the country entered at the start and end of the daily working period. Its
rules (:data:`PLACE_RULES`) are decided by :mod:`core.analysis.daily_places`
from the card's place records, not from the two readings above: an infringement
only when the card proves the entry is missing, indeterminate otherwise.

Time away from the vehicle
--------------------------
Art. 34(3) of the same Regulation is read by :mod:`core.analysis.card_gaps`: the
card proves only a *gap*, the time between a withdrawal and the next insertion
that no manual entry covers. That is a fact about the card, not a result: it is
not a finding and is in no count of infringements or "to be checked" results.
The report gives it apart, as ``card_gaps`` (see :func:`_card_gaps`): the number
of such periods, and one ``{"kind": "gap", ...}`` item for each. The unrecorded
time is read like any UNKNOWN period in the two readings: the favourable one
takes it as rest, so the gap can turn an infringement into a result to be
checked, never into an infringement.

:data:`NOT_MODELLED` lists every provision left out.
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from itertools import product
from math import prod
from typing import Iterable, NamedTuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core.analysis import card_gaps, daily_places
from core.utils.activity_stats import UNKNOWN_ACTIVITY, day_segments, parse_time, recorded_until_seconds

REGULATION = "Regulation (EC) No 561/2006"

DISCLAIMER = (
    "Indicative analysis of the recorded tachograph data only; not a legal "
    "determination. Several provisions of Regulation (EC) No 561/2006 are not "
    "assessed, and recording gaps can make a result indeterminate."
)

#: Appended to every finding's explanation.
FINDING_NOTICE = "Indicative only; not a legal determination."

_HOUR = 3600
_DAY = 86400
_WEEK = 7 * _DAY

DRIVE = "DRIVE"
WORK = "WORK"
AVAILABLE = "AVAILABLE"
REST = "REST"
UNKNOWN = UNKNOWN_ACTIVITY
#: Internal to :func:`_may_be_compliant`: availability that may be a break in a moving vehicle.
_RIDING = "RIDING"

# ── Limits (minutes) ─────────────────────────────────────────────────────────
#: Art. 7: driving allowed before a qualifying break.
BREAK_AFTER_DRIVING_MIN = 270
#: Art. 7: an uninterrupted break of at least 45 min ...
BREAK_FULL_MIN = 45
#: ... or a break of at least 15 min followed by one of at least 30 min.
BREAK_SPLIT_FIRST_MIN = 15
BREAK_SPLIT_SECOND_MIN = 30
#: Minutes of one co-driver availability beyond which no further choice appears:
#: a full break to end the one going on, one of its own and one running on.
_RIDING_CAP_MIN = 3 * (BREAK_FULL_MIN + 1)
#: Art. 6(1): daily driving time, and its twice-a-week extension.
DAILY_DRIVING_MIN = 540
DAILY_DRIVING_EXTENDED_MIN = 600
DAILY_EXTENSIONS_PER_WEEK = 2
#: Art. 6(2) / 6(3).
WEEKLY_DRIVING_MIN = 56 * 60
FORTNIGHTLY_DRIVING_MIN = 90 * 60
#: Art. 4(g) / 8: regular, reduced and split daily rest.
REGULAR_DAILY_REST_MIN = 11 * 60
REDUCED_DAILY_REST_MIN = 9 * 60
SPLIT_REST_FIRST_MIN = 3 * 60
#: Art. 8(4).
MAX_REDUCED_DAILY_RESTS = 3
#: Art. 4(h) / 8(6).
REGULAR_WEEKLY_REST_MIN = 45 * 60
REDUCED_WEEKLY_REST_MIN = 24 * 60
WEEKLY_REST_INTERVAL_MIN = 6 * 24 * 60
WEEKLY_RESTS_PER_TWO_WEEKS = 2
#: Art. 8(6) third subparagraph: four weekly rests, two regular, in four weeks.
WEEKLY_RESTS_PER_FOUR_WEEKS = 4
REGULAR_WEEKLY_RESTS_PER_FOUR_WEEKS = 2
#: Art. 8(6a): weekly rest postponed up to twelve 24-hour periods.
POSTPONED_WEEKLY_REST_INTERVAL_MIN = 12 * 24 * 60
#: Art. 7 third paragraph (occasional passenger services): two breaks of at
#: least 15 min each, 45 min in total (recital 8 of Reg. (EU) 2024/1258).
BREAK_PASSENGER_SECOND_MIN = 15
#: Reg. (EU) 2024/1258 (OJ L 2.5.2024) entered into force on the twentieth day
#: after publication: art. 7 third paragraph and art. 8(2a) apply from 22 May
#: 2024 00:00 (read as UTC; the Regulation gives no time of day or zone).
PASSENGER_RULES_FROM = int(datetime(2024, 5, 22, tzinfo=timezone.utc).timestamp())
#: Art. 8(2a) may be used once in a single occasional passenger service of at
#: least six consecutive 24-hour periods, twice in one of at least eight. The
#: limit is per service, not per period between weekly rests: a service may span
#: a weekly rest, so between two weekly rests the end of one 8-day service (two
#: uses) and the start of another of six days or more (one use) give three
#: lawful uses. The card records neither the kind of service nor where one
#: starts or ends, so no count is ever certain: every 25-hour rest is
#: indeterminate, never an infringement for its number.
#: Art. 8(2a): daily rest within 25 h when the day's driving is at most 7 h.
PASSENGER_DAILY_REST_WINDOW_MIN = 25 * 60
PASSENGER_DAILY_DRIVING_MIN = 7 * 60
#: Art. 9(1): a rest on a ferry or train may be interrupted twice, 1 h in total.
CROSSING_INTERRUPTIONS = 2
CROSSING_INTERRUPTION_MIN = 60
#: Generation 1 records a ferry/train crossing as one time, without its end.
#: Assumed longest crossing, in seconds (an assumption, not a legal limit).
G1_CROSSING_SPAN_S = 24 * 3600

#: SpecificConditionType (Annex IC, data dictionary SpecificConditionType).
COND_OUT_BEGIN = 0x01
COND_OUT_END = 0x02
COND_CROSSING_BEGIN = 0x03          # generation 1: the crossing itself
COND_CROSSING_END = 0x04            # generation 2 only

TRANSPORT_GOODS = "goods"
TRANSPORT_PASSENGER = "passenger"

STATUS_INFRINGEMENT = "infringement"
STATUS_INDETERMINATE = "indeterminate"

# ── Rule identifiers ─────────────────────────────────────────────────────────
RULE_BREAK = "break_after_driving"
RULE_DAILY_DRIVING = "daily_driving"
RULE_DAILY_EXTENSIONS = "daily_driving_extensions"
RULE_WEEKLY_DRIVING = "weekly_driving"
RULE_FORTNIGHTLY_DRIVING = "fortnightly_driving"
RULE_DAILY_REST = "daily_rest"
RULE_REDUCED_REST_COUNT = "reduced_daily_rest_count"
RULE_WEEKLY_REST_START = "weekly_rest_interval"
RULE_WEEKLY_REST_TWO_WEEKS = "weekly_rests_two_weeks"
RULE_REST_COMPENSATION = "weekly_rest_compensation"
#: Reg. (EU) No 165/2014 art. 34(7), judged by :mod:`core.analysis.daily_places`.
RULE_PLACE_START = "place_start_country"
RULE_PLACE_END = "place_end_country"
#: Reg. (EU) No 165/2014 art. 34(3), read by :mod:`core.analysis.card_gaps`: given
#: apart as ``report["card_gaps"]``, never as a rule or a finding.
CARD_GAP_ARTICLE = "Art. 34(3) Reg. 165/2014"
#: The ``kind`` of each item of ``report["card_gaps"]["items"]``.
CARD_GAP_KIND = "gap"

#: ``rule id -> (article, short title)``, in report order.
RULES = {
    RULE_BREAK: ("Art. 7", "Break after 4h30 of driving"),
    RULE_DAILY_DRIVING: ("Art. 6(1)", "Daily driving time"),
    RULE_DAILY_EXTENSIONS: ("Art. 6(1)", "Extended (10 h) driving days per week"),
    RULE_WEEKLY_DRIVING: ("Art. 6(2)", "Weekly driving time"),
    RULE_FORTNIGHTLY_DRIVING: ("Art. 6(3)", "Driving time in two consecutive weeks"),
    RULE_DAILY_REST: ("Art. 8(1)-(2)", "Daily rest within 24 hours"),
    RULE_REDUCED_REST_COUNT: ("Art. 8(4)", "Reduced daily rests between weekly rests"),
    RULE_WEEKLY_REST_START: ("Art. 8(6)", "Weekly rest within six 24-hour periods"),
    RULE_WEEKLY_REST_TWO_WEEKS: ("Art. 8(6), 8(9)", "Weekly rests in two consecutive weeks"),
    RULE_REST_COMPENSATION: ("Art. 8(6b)-(7)", "Compensation of a reduced weekly rest"),
    RULE_PLACE_START: ("Art. 34(7) Reg. 165/2014", "Country at start of work day"),
    RULE_PLACE_END: ("Art. 34(7) Reg. 165/2014", "Country at end of work day"),
}
#: Rules reported only when the file holds place records.
PLACE_RULES = (RULE_PLACE_START, RULE_PLACE_END)

#: ``(article, title)`` of a :data:`RULE_DAILY_REST` finding judged against the 30 h of art. 8(5).
MULTI_MANNING_DAILY_REST = ("Art. 8(5)", "Daily rest within 30 hours (multi-manning)")
#: Art. 8(5): a multi-manned driver's daily rest within 30 h.
MULTI_MANNING_REST_WINDOW_MIN = 30 * 60
#: Art. 4(o): the second driver is optional in the first hour of multi-manning.
MULTI_MANNING_OPTIONAL_MIN = 60
_SINGLE, _MULTI, _MIXED = "single", "multi", "mixed"

#: Provisions of the Regulation this analysis does not model.
NOT_MODELLED = (
    "Multi-manning (art. 4(o), 7 and 8(5)) is read from the crew status of the card "
    "only. A period recorded partly as crew, or entered partly by hand with no "
    "driving to show it was a single driver's, is never judged against the 24-hour "
    "daily rest window on its own. Whether the driver was assisting during "
    "availability in the co-driver slot and whether the vehicle was moving then are "
    "not known: results that depend on these are indeterminate.",
    "Art. 8(6b)-(7) compensation of reduced weekly rests, read as follows: a rest "
    "of at least 45 h gives only the hours beyond 45 h, because its own 45 h is "
    "the regular weekly rest, and a closed rest under 45 h that makes a reduction "
    "up is no weekly rest of the two-week rule, so the same hours never count twice. "
    "One rest may make up several reductions, each with hours of its own. "
    "A closed rest of 24-44 h within the window of an earlier reduction may make "
    "that reduction up if its week also contains a regular weekly rest, in either "
    "order. In this case it does not create a new compensation obligation. "
    "The card does not say which rest a week counts, so the choice is read from the "
    "record alone.",
    "The derogations the card cannot prove or disprove (art. 8(6) two consecutive "
    "reduced weekly rests in international goods transport; art. 8(6a) twelve-day "
    "derogation and art. 7 third paragraph and 8(2a) for occasional passenger "
    "services, as amended by Regulation (EU) 2024/1258) are not checked in full: "
    "findings they could lift are reported as indeterminate.",
    "Art. 8(8)-(8a) where a rest is taken (vehicle, accommodation, return home).",
    "Art. 9(1) ferry/train rests: the sleeper-cabin condition and the 8-hour "
    "journey for regular weekly rests are not recorded; rests around a recorded "
    "crossing are judged both with and without the allowed interruptions. "
    "Art. 9(2) travel to take charge of a vehicle.",
    "Art. 12 departures to reach a suitable stopping place, or to reach home or "
    "the operational centre by up to 1 h / 2 h (second and third paragraphs, "
    "added by Regulation (EU) 2020/1054): the reason is written by hand, not "
    "recorded on the card.",
    "National and art. 13-14 exemptions. Out-of-scope (OUT) driving recorded on "
    "the card is never counted as driving time; whether it was other work or "
    "free time is not known.",
    "Art. 6(2) limits on weekly working time (Directive 2002/15/EC), which are not "
    "part of these results (see the working-time results), and art. 6(5) recording "
    "of other work.",
    "Driving during unrecorded periods (card not inserted, missing days) is "
    "never inferred; such periods only make results indeterminate.",
    "Art. 34(7) of Regulation (EU) No 165/2014, the country entered after crossing "
    "a border (from 2 February 2022), is not checked: a card does not show when a "
    "border was crossed unless a smart tachograph (version 2) recorded it, and "
    "such a tachograph records the crossing by itself: the vehicle unit does so "
    "from 21 August 2023 (Implementing Regulation (EU) 2021/1228), and only "
    "version 2 (G2.2) cards can hold the record (EF 0x0528). Only the countries "
    "at the start and end of the daily working period are checked.",
    "Vehicle-unit downloads: the timeline there belongs to a vehicle and its "
    "card slots, not to one driver, so they are not analysed.",
    "Art. 4(i) week: weeks run from Monday 00:00 to Sunday 24:00 in the time "
    "zone chosen for the analysis (UTC, the time the tachograph records, unless "
    "changed). The Regulation does not state a time zone, and the program does "
    "not know which one a check uses: results near the start or end of a week "
    "may differ. The tachograph's own calculations use UTC weeks (Annex IC of "
    "Regulation (EU) 2016/799).",
    "Art. 34(3) of Regulation (EU) No 165/2014, time away from the vehicle "
    "entered by hand: the card proves only a gap, the time between a withdrawal "
    "and the next insertion that no manual entry covers, and what the driver did "
    "in it is not on the card. Such a gap is given apart, as information "
    "(``card_gaps``): it is not a finding and it is in no count. The card does not "
    "show what the driver did: the gap is not proof of rest or break, but the "
    "unrecorded time is read like any UNKNOWN period (the favourable reading takes "
    "it as rest), so it can turn an infringement into a result to be checked, "
    "never into an infringement; no tolerance is applied. "
    "The authorisation for a withdrawal (art. 34(1)) is not on the card; the "
    "withdrawal itself is. Only a gap whose withdrawal and next insertion are both "
    "on the card, and which does not reach into a stretch left out of the "
    "analysis, is listed.",
    "Seriousness of infringements (Regulation (EU) 2016/403) and penalties: "
    "findings are not classified and no penalty is indicated.",
)


#: A longer run of days with no record is left out of the analysis, which reads
#: only :data:`GAP_MARGIN_DAYS` of it on each side. This program's choice, not a
#: rule: one wrong date, or two downloads years apart, would otherwise fill
#: memory and report years of weeks that nothing is known about.
LONG_GAP_DAYS = 56
GAP_MARGIN_DAYS = 28


class Timeline(NamedTuple):
    """A continuous UTC activity timeline built from day records.

    ``segments`` tile ``[start, end)`` with ``(start_s, end_s, kind)`` tuples
    (epoch seconds), adjacent segments of one kind merged. ``crew`` holds the
    ``(start_s, end_s)`` intervals recorded in crew (multi-manning) mode with the
    card inserted.
    """

    start: int
    end: int
    segments: tuple[tuple[int, int, str], ...]
    crew: tuple[tuple[int, int], ...]
    days: int
    missing_days: int
    #: ``(start_s, end_s, certain)`` out-of-scope intervals; ``certain`` is
    #: False when the Begin or the End is not on record.
    out_of_scope: tuple[tuple[int, int, bool], ...] = ()
    #: ``(start_s, end_s)`` ferry/train crossings.
    crossings: tuple[tuple[int, int], ...] = ()
    #: ``(start_s, end_s)`` runs of more than :data:`LONG_GAP_DAYS` days with no day record.
    long_gaps: tuple[tuple[int, int], ...] = ()
    #: The parts of ``crew`` with the card outside the driver slot.
    co_driver: tuple[tuple[int, int], ...] = ()
    #: Work and availability entered by hand (card out): crew status not recorded either way.
    manual: tuple[tuple[int, int], ...] = ()
    #: ``(start_s, end_s, state)`` of the card over the whole timeline, the states of :mod:`core.analysis.card_gaps`.
    card_states: tuple[tuple[int, int, str], ...] = ()


class _Run(NamedTuple):
    """A maximal REST run; ``open_*`` marks a run cut by an edge of the data.

    ``bridges`` are art. 9(1) interruptions joined inside the run: they are
    not rest, so every length below leaves them out.
    """

    start: int
    end: int
    open_start: bool
    open_end: bool
    bridges: tuple[tuple[int, int], ...] = ()

    @property
    def length(self):
        """Rest time of the run, interruptions excluded."""
        return self.end - self.start - sum(e - s for s, e in self.bridges)

    def net_until(self, t):
        """Rest time from the run's start up to ``t``, interruptions excluded."""
        end = min(self.end, t)
        return end - self.start - sum(_overlap(s, e, self.start, end) for s, e in self.bridges)


class _Raw(NamedTuple):
    """A rule failure produced by one reading of the timeline."""

    rule: str
    start: int
    end: int
    measured: int
    limit: int
    unit: str
    detail: str
    #: Why a derogation the record cannot decide may lift this finding.
    why: str = ""
    #: The article and title, where they are not the rule's own (:data:`RULES`).
    article: str = ""
    title: str = ""


# ── Small helpers ────────────────────────────────────────────────────────────
_EPOCH_ORDINAL = date(1970, 1, 1).toordinal()


def _parse_date(text):
    """``'dd/mm/yyyy'`` → :class:`datetime.date`, or ``None``."""
    try:
        day, month, year = (int(part) for part in str(text).split("/"))
        return date(year, month, day)
    except (ValueError, TypeError):
        return None


def _day_start(day):
    return (day.toordinal() - _EPOCH_ORDINAL) * _DAY


def _week_start(t):
    """Monday 00:00 UTC of the fixed week holding epoch second ``t``."""
    days = t // _DAY
    weekday = (days + 3) % 7          # 1970-01-01 was a Thursday (weekday 3)
    return (days - weekday) * _DAY


class _Weeks(list):
    """The week starts in ``[first, last)`` (epoch seconds), and four more after them.

    A week runs from Monday 00:00 to the next Monday 00:00 in the time zone of the
    analysis: 168 h, but 167 h or 169 h around a change of the clock. Index ``k`` is
    the start of week ``k``; :meth:`after` its end and the later boundaries, so no
    rule adds a fixed number of days to a start.
    """

    def __init__(self, starts, more):
        super().__init__(starts)
        self.bounds = list(starts) + list(more)

    def after(self, k, count=1):
        """The start of week ``k + count``: the end of week ``k`` for ``count`` 1."""
        return self.bounds[k + count]

    def locate(self, t):
        """The index of the week that holds ``t`` (-1 before the first week)."""
        return bisect_right(self.bounds, t) - 1


class _Zone:
    """The time zone the weeks of art. 4(i) are counted in: ``UTC`` or an IANA name.

    UTC is the time the tachograph records; the Regulation names no time zone
    (:data:`NOT_MODELLED`). Instants, rests and results stay in UTC; only the
    week boundaries move.
    """

    def __init__(self, name="UTC"):
        if not isinstance(name, str) or not name.strip():
            raise ValueError("week_timezone must be 'UTC' or an IANA time zone name")
        self.name = name.strip()
        self._tz = None
        if self.name != "UTC":
            try:
                self._tz = ZoneInfo(self.name)
            except (ZoneInfoNotFoundError, ValueError, OSError) as error:
                raise ValueError(f"unknown time zone for the weeks: {self.name!r}") from error

    @property
    def is_utc(self):
        return self._tz is None

    def _monday(self, t):
        local = datetime.fromtimestamp(t, tz=self._tz)
        return local.date() - timedelta(days=local.weekday())

    def _midnight(self, day):
        return int(datetime(day.year, day.month, day.day, tzinfo=self._tz).timestamp())

    def week_start(self, t):
        """Monday 00:00 of the week holding epoch second ``t``."""
        if self._tz is None:
            return _week_start(t)
        return self._midnight(self._monday(t))

    def weeks(self, t0, t1):
        """The :class:`_Weeks` of the data from ``t0`` to ``t1``."""
        if self._tz is None:
            first = _week_start(t0)
            starts = []
            week = first
            while week < t1:
                starts.append(week)
                week += _WEEK
            return _Weeks(starts, [week + k * _WEEK for k in range(4)])
        day = self._monday(t0)
        starts, more = [], []
        while True:
            start = self._midnight(day)
            if start < t1:
                starts.append(start)
            else:
                more.append(start)
                if len(more) == 4:
                    return _Weeks(starts, more)
            day += timedelta(days=7)

    def local_iso(self, t):
        """Epoch seconds → ``'YYYY-MM-DDTHH:MM+HH:MM'`` in the zone (the offset in force at ``t``)."""
        return datetime.fromtimestamp(t, tz=self._tz or timezone.utc).isoformat(timespec="minutes")

    def label(self, t):
        """The date of the week starting at ``t``, with the zone if it is not UTC."""
        if self._tz is None:
            return _date_text(t)
        return f"{datetime.fromtimestamp(t, tz=self._tz).strftime('%Y-%m-%d')} ({self.name})"


_UTC = _Zone()


def iso_utc(t):
    """Epoch seconds → ``'YYYY-MM-DDTHH:MMZ'``."""
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def _date_text(t):
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%d")


def format_minutes(minutes):
    """``271`` → ``'4h31'``."""
    minutes = int(minutes)
    sign = "-" if minutes < 0 else ""
    minutes = abs(minutes)
    return f"{sign}{minutes // 60}h{minutes % 60:02d}"


def _merge(segments):
    out: list[tuple[int, int, str]] = []
    for start, end, kind in segments:
        if end <= start:
            continue
        if out and out[-1][2] == kind and out[-1][1] == start:
            out[-1] = (out[-1][0], end, kind)
        else:
            out.append((start, end, kind))
    return out


def _merge_intervals(intervals):
    out: list[tuple[int, int]] = []
    for start, end in sorted(intervals):
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(end, out[-1][1]))
        else:
            out.append((start, end))
    return out


def _overlap(a_start, a_end, b_start, b_end):
    return max(0, min(a_end, b_end) - max(a_start, b_start))


def _periods_meet(a, b):
    if (a.start, a.end) == (b.start, b.end):
        return True
    return a.start < b.end and b.start < a.end


# ── Timeline ─────────────────────────────────────────────────────────────────
def _changes(day):
    return [ch for ch in (day.get("changes") or []) if isinstance(ch, dict)]


def _condition_time(record):
    """Epoch seconds of a ``results["specific_conditions"]`` record, or ``None``."""
    stamp = record.get("timestamp")
    try:
        when = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return int(when.timestamp())


#: Activity changes are recorded to the minute, condition times to the second.
_CARD_CHANGE_SLACK_S = 60


def _card_changes(card_out, t0, t1):
    """The times of the insertions and withdrawals that ``card_out`` shows, sorted.

    The edges of the data are neither: the card did not move there.
    """
    return sorted(t for period in card_out for t in period if t0 < t < t1)


def _closed_at(changes, since, before):
    """The first change of the card after ``since`` and before ``before``, or ``None``."""
    return next((c for c in changes if since < c < before), None)


def _opened_at(changes, end, default):
    """The last change of the card surely before ``end``, else ``default``."""
    return max((c for c in changes if c < end - _CARD_CHANGE_SLACK_S), default=default)


def condition_intervals(conditions, t0, t1, generation=None, card_out=()):
    """Out-of-scope and ferry/train intervals from SpecificConditions records.

    ``conditions`` are the parser's ``{"timestamp", "type_code"}`` records.
    Returns ``(out_of_scope, crossings)``: ``(start, end, certain)`` and
    ``(start, end)`` tuples clipped to ``[t0, t1]``. In generation 1 type 0x03
    is a single crossing time; from generation 2 it opens a crossing that 0x04
    closes. A record's own ``"generation"`` key, when present, overrides
    ``generation`` (downloads of several generations merged).

    ``card_out`` are the sorted, merged ``(start, end)`` periods without the
    card. Inserting or withdrawing the card closes an opened "out of scope"
    condition (Annex IC, requirement 62; Annex IB likewise), so an OUT Begin
    whose End is not on record stops at the next insertion or withdrawal and an
    OUT End without its Begin starts at the one before it. A Begin and an End
    with such a change between them are two such halves. All of these are marked
    uncertain. Where the record shows no change of the card, and for a crossing
    without its other half, the edge of the data or a fixed span is used.
    """
    def is_g1(value):
        return str(value or "").strip().upper().startswith("G1")

    events = []
    for record in conditions or ():
        if not isinstance(record, dict):
            continue
        t = _condition_time(record)
        code = record.get("type_code")
        if t is not None and code in (COND_OUT_BEGIN, COND_OUT_END, COND_CROSSING_BEGIN, COND_CROSSING_END):
            # A record may carry its own download's generation (merged downloads).
            events.append((t, code, is_g1(record.get("generation", generation))))
    events.sort()
    out: list[tuple[int, int, bool]] = []
    crossings: list[tuple[int, int]] = []
    out_open = None
    cross_open = None
    changes = _card_changes(card_out, t0, t1)
    for t, code, g1 in events:
        if out_open is not None and code in (COND_OUT_BEGIN, COND_OUT_END):
            # An End written as the card moves still closes its own Begin; a new Begin has no such doubt.
            closed = _closed_at(changes, out_open, t - _CARD_CHANGE_SLACK_S if code == COND_OUT_END else t + 1)
            if closed is not None:
                out.append((out_open, closed, False))
                out_open = None
        if code == COND_OUT_BEGIN:
            if out_open is None:
                out_open = t
        elif code == COND_OUT_END:
            if out_open is not None:
                out.append((out_open, t, True))
                out_open = None
            else:
                out.append((_opened_at(changes, t, t0), t, False))
        elif code == COND_CROSSING_BEGIN:
            if g1:
                crossings.append((t, t + G1_CROSSING_SPAN_S))
            elif cross_open is None:
                cross_open = t
        elif not g1:                                   # COND_CROSSING_END
            if cross_open is not None:
                crossings.append((cross_open, t))
                cross_open = None
            else:
                crossings.append((max(t0, t - G1_CROSSING_SPAN_S), t))
    if out_open is not None:
        closed = _closed_at(changes, out_open, t1)
        out.append((out_open, t1 if closed is None else closed, False))
    if cross_open is not None:
        crossings.append((cross_open, min(t1, cross_open + G1_CROSSING_SPAN_S)))
    out = [(max(s, t0), min(e, t1), c) for s, e, c in out if s < t1 and e > t0 and e > s]
    crossings = [(max(s, t0), min(e, t1)) for s, e in crossings if s < t1 and e > t0 and e >= s]
    return tuple(out), tuple(crossings)


def build_timeline(days: Iterable, conditions=None, generation=None) -> Timeline | None:
    """Concatenate driver-card day records into one UTC timeline.

    Returns ``None`` when no day record carries a usable date or the data is
    empty. A date recorded twice keeps the record with more changes.
    ``conditions`` (the card's SpecificConditions records) and the card's
    ``generation`` add the out-of-scope and ferry/train intervals.
    """
    by_date: dict[date, dict] = {}
    for day in days or ():
        if not isinstance(day, dict):
            continue
        when = _parse_date(day.get("date"))
        if when is None:
            continue
        kept = by_date.get(when)
        if kept is None or len(_changes(day)) > len(_changes(kept)):
            by_date[when] = day
    if not by_date:
        return None

    ordered = sorted(by_date)
    t0 = _day_start(ordered[0])
    segments: list[tuple[int, int, str]] = []
    crew: list[tuple[int, int]] = []
    co_driver: list[tuple[int, int]] = []
    manual: list[tuple[int, int]] = []
    card_out: list[tuple[int, int]] = []
    long_gaps: list[tuple[int, int]] = []
    states: list[tuple[int, int, str]] = []
    missing = 0
    previous_end = t0
    t1 = t0
    for when in ordered:
        day = by_date[when]
        base = _day_start(when)
        if base > previous_end:
            missing += (base - previous_end) // _DAY
            segments.append((previous_end, base, UNKNOWN))
            card_out.append((previous_end, base))
            # No record of a day after a withdrawal: the card stayed out, nothing entered.
            after_out = states and states[-1][2] in (card_gaps.UNKNOWN, card_gaps.KNOWN)
            states.append((previous_end, base, card_gaps.UNKNOWN if after_out else card_gaps.NO_DATA))
            if base - previous_end > LONG_GAP_DAYS * _DAY:
                long_gaps.append((previous_end, base))
        # One driver, one timeline: the slot only says where the card sat.
        changes = [dict(ch, slot="First") for ch in _changes(day)]
        cut = recorded_until_seconds(day)
        per_day = day_segments(changes, cut).get("First") or [(0, _DAY, UNKNOWN)]
        # ``day_segments`` sorts stably, so of two changes at one time the
        # later one owns the segment; the dict keeps the later one too.
        timed = [(parse_time(ch.get("time", "")), ch.get("crew") is True, ch.get("card_inserted") is False,
                  ch.get("slot")) for ch in _changes(day)]
        timed = sorted((item for item in timed if item[0] is not None), key=lambda item: item[0])
        crew_at = {t: crewed for t, crewed, _, _ in timed}
        out_at = {t: absent for t, _, absent, _ in timed}
        slot_at = {t: slot for t, _, _, slot in timed}
        for start, end, kind in per_day:
            # With crew set, a card-out period holds a manual entry: known activity, card still out.
            if out_at.get(start):
                card_out.append((base + start, base + end))
                if kind in (WORK, AVAILABLE):
                    manual.append((base + start, base + end))
            segments.append((base + start, base + end, kind))
            # Card out: ``c`` = 1 is a manual entry (KNOWN), ``c`` = 0 is UNKNOWN (Annex IC §2.1).
            if start not in out_at:
                state = card_gaps.NO_DATA                  # the 00:00 status the record lacks
            elif out_at[start]:
                state = card_gaps.KNOWN if crew_at.get(start) else card_gaps.UNKNOWN
            else:
                state = card_gaps.IN
            states.append((base + start, base + end, state))
            # Without the card the crew bit says "entered by hand", not "two drivers".
            if kind != UNKNOWN and crew_at.get(start) and not out_at.get(start):
                crew.append((base + start, base + end))
                if slot_at.get(start) != "First":
                    co_driver.append((base + start, base + end))
        previous_end = base + _DAY
        t1 = base + (cut if cut is not None else _DAY)

    segments = [(s, min(e, t1), k) for s, e, k in segments if s < t1]
    if t1 <= t0:
        return None
    states = [(s, min(e, t1), k) for s, e, k in states if s < t1]
    out_of_scope, crossings = condition_intervals(conditions, t0, t1, generation, _merge_intervals(card_out))
    return Timeline(start=t0, end=t1, segments=tuple(_merge(segments)),
                    crew=tuple(_merge_intervals((s, min(e, t1)) for s, e in crew if s < t1)),
                    days=len(ordered), missing_days=missing,
                    out_of_scope=out_of_scope, crossings=crossings, long_gaps=tuple(long_gaps),
                    co_driver=tuple(_merge_intervals((s, min(e, t1)) for s, e in co_driver if s < t1)),
                    manual=tuple(_merge_intervals((s, min(e, t1)) for s, e in manual if s < t1)),
                    card_states=card_gaps.merge(states))


def _clip(items, lo, hi):
    """The ``(start, end, ...)`` tuples of ``items`` that fall in ``[lo, hi]``, cut to it."""
    return tuple((max(s, lo), min(e, hi), *rest) for s, e, *rest in items if s < hi and e > lo)


def _parts(timeline):
    """``(timeline, recorded)`` stretches to analyse one by one.

    Without a long gap that is the whole timeline and ``recorded`` is ``None``.
    Otherwise ``recorded`` is the ``(start, end)`` between two long gaps and the
    stretch adds :data:`GAP_MARGIN_DAYS` of unrecorded time on each side.
    """
    if not timeline.long_gaps:
        yield timeline, None
        return
    edges = [timeline.start, *(t for gap in timeline.long_gaps for t in gap), timeline.end]
    margin = GAP_MARGIN_DAYS * _DAY
    for first, last in zip(edges[::2], edges[1::2], strict=True):
        lo, hi = max(timeline.start, first - margin), min(timeline.end, last + margin)
        cut = {name: _clip(getattr(timeline, name), lo, hi)
               for name in ("segments", "crew", "co_driver", "manual", "out_of_scope", "crossings")}
        yield timeline._replace(start=lo, end=hi, long_gaps=(), **cut), (first, last)


def _not_analysed(timeline):
    """The report's entries for the days left out because of long gaps."""
    margin = GAP_MARGIN_DAYS * _DAY
    return [{
        "start": iso_utc(start + margin),
        "end": iso_utc(end - margin),
        "reason": "no_records",
        "explanation": (f"No day is recorded for {(end - start) // _DAY} days in a row, so this stretch is left "
                        f"out and nothing in it is judged; reduced daily rests (art. 8(4)) are counted afresh after it. "
                        f"A wrong date in the file can leave such a gap too."),
    } for start, end in timeline.long_gaps]


def _relabel(segments, intervals, kind, new_kind):
    """``segments`` with the parts of ``kind`` inside ``intervals`` made ``new_kind``."""
    intervals = _merge_intervals(intervals)
    if not intervals:
        return list(segments)
    out: list[tuple[int, int, str]] = []
    for start, end, k in segments:
        if k != kind:
            out.append((start, end, k))
            continue
        cursor = start
        for lo, hi in intervals:
            if hi <= cursor or lo >= end:
                continue
            lo, hi = max(lo, cursor), min(hi, end)
            if lo > cursor:
                out.append((cursor, lo, k))
            out.append((lo, hi, new_kind))
            cursor = hi
        if cursor < end:
            out.append((cursor, end, k))
    return _merge(out)


def _crossing_interruptions(segments, crossings):
    """Art. 9(1): the interruptions the favourable reading joins into a rest.

    An interruption is a run of non-REST time of at most 1 h, with REST on both
    sides, that overlaps a crossing or lies within an hour of one (boarding and
    leaving often fall just outside the recorded crossing). The derogation
    covers a *regular* daily rest or a reduced weekly rest, interrupted at most
    twice and for 1 h in total, whatever the number of crossings. REST
    segments linked by such interruptions form one rest, which gets at most
    two of them in all (never two groups of two), and is joined only when its rest
    time *without* them reaches 11 h. The interruptions stay what they were
    (driving stays driving); :func:`_rest_runs` leaves them out of every rest
    length, including the part of a rest inside a 24-hour window.

    Known limit: two separate rests on close crossings whose activity in
    between lasts at most 1 h (e.g. 11 h, 30 min, 5 h, 30 min, 6 h) form one
    chain too, so only one group of interruptions is joined, the one with the
    most rest time. Reading the chain as one rest is an inference: art. 9(1)
    does not say where one interrupted rest ends and the next begins.

    Returns the chosen interruptions as ``(start, end)`` intervals.
    """
    if not crossings:
        return []
    segs = list(segments)
    gaps = []                       # (start, end, REST index before, REST index after)
    i = 0
    while i < len(segs):
        if segs[i][2] == REST:
            i += 1
            continue
        j = i
        while j + 1 < len(segs) and segs[j + 1][2] != REST:
            j += 1
        if i > 0 and j < len(segs) - 1:
            start, end = segs[i][0], segs[j][1]
            near = any(end > c_start - _HOUR and start < c_end + _HOUR for c_start, c_end in crossings)
            if near and end - start <= CROSSING_INTERRUPTION_MIN * 60:
                gaps.append((start, end, i - 1, j + 1))
        i = j + 1
    chains: list[list[tuple[int, int, int, int]]] = []
    for gap in gaps:                # gaps sharing a REST segment could join one rest
        if chains and chains[-1][-1][3] == gap[2]:
            chains[-1].append(gap)
        else:
            chains.append([gap])

    chosen: list[tuple[int, int]] = []

    def pick(chain):
        best = None
        for a in range(len(chain)):
            for b in range(a, min(a + CROSSING_INTERRUPTIONS, len(chain))):
                group = chain[a:b + 1]
                interrupted = sum(end - start for start, end, _, _ in group)
                if interrupted > CROSSING_INTERRUPTION_MIN * 60:
                    break
                net = segs[group[-1][3]][1] - segs[group[0][2]][0] - interrupted
                if net >= REGULAR_DAILY_REST_MIN * 60 and (best is None or net > best[0]):
                    best = (net, a, b)
        if best is None:
            return
        _, a, b = best
        chosen.extend((start, end) for start, end, _, _ in chain[a:b + 1])
        # A chain is one rest broken by short interruptions: it gets at most
        # two of them in all. Splitting it into several rests of two
        # interruptions each would turn a rest interrupted more often than
        # art. 9(1) allows into several lawful ones.

    for chain in chains:
        pick(chain)
    return sorted(chosen)


def _rest_runs(segments, bridges, t0, t1):
    """REST runs, joining two REST segments across a chosen art. 9(1) interruption."""
    bridge_set = set(bridges)
    runs: list[tuple[int, int, list]] = []
    current = None
    i, n = 0, len(segments)
    while i < n:
        start, end, kind = segments[i]
        if kind == REST:
            if current is None:
                current = [start, end, []]
            else:
                current[1] = end
            i += 1
            continue
        j = i
        while j + 1 < n and segments[j + 1][2] != REST:
            j += 1
        gap = (start, segments[j][1])
        if current is not None and gap in bridge_set and j + 1 < n:
            current[2].append(gap)
        elif current is not None:
            runs.append(current)
            current = None
        i = j + 1
    if current is not None:
        runs.append(current)
    return [_Run(s, e, s == t0, e == t1, tuple(b)) for s, e, b in runs]


def _interpret(timeline, favourable):
    """One reading of the timeline: ``(segments, driving segments, art. 9(1) interruptions)``.

    Both readings take driving inside a recorded out-of-scope pair out of the
    driving time. The favourable reading reads UNKNOWN and out-of-scope driving
    as REST and joins art. 9(1) interruptions around a crossing to the rest;
    the other keeps UNKNOWN as non-rest, reads out-of-scope driving as other
    work, and keeps driving whose out-of-scope pair is incomplete as driving.
    The interruptions keep their activity: driving on and off a ferry still
    counts as driving time, and the rest around them is measured without them.
    """
    segments = list(timeline.segments)
    certain = [(s, e) for s, e, ok in timeline.out_of_scope if ok]
    uncertain = [(s, e) for s, e, ok in timeline.out_of_scope if not ok]
    if favourable:
        segments = _relabel(segments, certain + uncertain, DRIVE, REST)
        segments = _merge((s, e, REST if k == UNKNOWN else k) for s, e, k in segments)
        return segments, segments, _crossing_interruptions(segments, timeline.crossings)
    segments = _relabel(segments, certain, DRIVE, WORK)
    return segments, segments, []


class _DriveIndex:
    """Driving seconds inside any interval, by binary search."""

    def __init__(self, segments):
        self._starts: list[int] = []
        self._ends: list[int] = []
        self._cum = [0]
        for start, end, kind in segments:
            if kind == DRIVE:
                self._starts.append(start)
                self._ends.append(end)
                self._cum.append(self._cum[-1] + end - start)

    def _before(self, t):
        i = bisect_right(self._starts, t)
        if i == 0:
            return 0
        return self._cum[i - 1] + min(t, self._ends[i - 1]) - self._starts[i - 1]

    def between(self, a, b):
        return self._before(b) - self._before(a) if b > a else 0

    def first(self, a, b):
        """When the first driving inside ``[a, b)`` starts, or ``None``."""
        i = bisect_right(self._ends, a)
        return max(self._starts[i], a) if i < len(self._starts) and self._starts[i] < b else None


# ── One reading of the timeline ──────────────────────────────────────────────
def _take_break(state, seconds):
    """The ``(driving, split started, touched)`` state of :func:`_breaks` after a rest."""
    _, split, _ = state
    minutes = seconds // 60
    if minutes >= BREAK_FULL_MIN or (split and minutes >= BREAK_SPLIT_SECOND_MIN):
        return 0, False, False
    if minutes >= BREAK_SPLIT_FIRST_MIN:
        return state[0], True, state[2]
    return state


def _best(states):
    """``states`` without those another one is at least as good as in every way."""
    def covers(a, b):
        return a != b and a[0] <= b[0] and a[1] >= b[1] and a[2] <= b[2]
    return {state for state in states if not any(covers(other, state) for other in states)}


def _after_block(states, block):
    """``states`` after a block of rest and co-driver availability, for every
    choice of its availability minutes taken as break (the others cut it)."""
    shape = tuple((min((end - start) // 60, BREAK_FULL_MIN if kind == REST else _RIDING_CAP_MIN), kind == REST)
                  for start, end, kind in block)
    return _best({(acc if kept else 0, split_after, touched_after)
                  for acc, split, touched in states
                  for kept, split_after, touched_after in _block_outcomes(shape, split, touched)})


@lru_cache(maxsize=4096)
def _block_outcomes(shape, split, touched):
    """The ``(driving kept, split started, touched)`` results of a block given as
    ``(minutes, is rest)`` pieces. A block only keeps or clears the driving
    before it, so 1 stands for it and the result is shared by every amount."""
    running = {(0, (1, split, touched))}    # (minutes of the break going on, state)
    for minutes, is_rest in shape:
        if is_rest:
            running = {(min(run + minutes, BREAK_FULL_MIN), state) for run, state in running}
            continue
        for _ in range(minutes):
            running = ({(min(run + 1, BREAK_FULL_MIN), state) for run, state in running}
                       | {(0, _take_break(state, run * 60)) for run, state in running})
    return frozenset(_take_break(state, run * 60) for run, state in running)


def _may_be_compliant(segments, co_driver, raw):
    """Whether, for some choice of the co-driver availability minutes taken as
    break, no driving over the limit reaches into ``raw``.

    The card does not record when the driver was assisting: any minute of that
    availability may be break or not, so one stretch can hold a 45 min break and,
    after a minute of assisting, the first part of a split one. Recorded rest is
    always break. Every choice is followed at once, block by block (a block is
    rest and such availability in one piece); a rest of 45 min starts the count
    anew whatever was chosen before it.
    """
    full = [(s, e) for s, e, k in segments if k == REST and e - s >= BREAK_FULL_MIN * 60]
    lo = max((e for _, e in full if e <= raw.start), default=segments[0][0])
    hi = min((s for s, _ in full if s >= raw.end), default=segments[-1][1])
    limit = (BREAK_AFTER_DRIVING_MIN + 1) * 60
    marked = _relabel(_clip(segments, lo, hi), co_driver, AVAILABLE, _RIDING)
    states = {(0, False, False)}
    block: list[tuple[int, int, str]] = []
    for start, end, kind in [*marked, (hi, hi, WORK)]:
        if kind in (REST, _RIDING):
            block.append((start, end, kind))
            continue
        if block:
            states = _after_block(states, block)
            block = []
        if kind == DRIVE:
            hit = start < raw.end and end > raw.start
            driven = {(min(acc + end - start, limit), split, touched or hit) for acc, split, touched in states}
            states = _best({state for state in driven if not (state[2] and state[0] >= limit)})
    return bool(states)


def _breaks_rule(segments, transport=None, co_driver=()):
    """Art. 7, with its two possible derogations: the break in a moving vehicle
    (fourth paragraph, ``co_driver``) and the occasional-passenger split (third).

    Where a shorter stretch is over the limit whichever availability in the
    vehicle was a break, that stretch is the finding: it is what the record
    proves. Each is checked on its own: where each can be cleared by a choice,
    but not all by the same one, the whole is left indeterminate. The passenger
    split applies from :data:`PASSENGER_RULES_FROM` only: a finding whose
    driving starts earlier is never lifted by it.
    """
    found, counts = _breaks(segments)
    if co_driver and found:
        riding = _relabel(segments, co_driver, AVAILABLE, REST)
        shorter, _ = _breaks(riding)
        proven: list[_Raw] = []
        for raw in found:
            inside = [other for other in shorter if raw.start <= other.start and other.end <= raw.end
                      and not _may_be_compliant(segments, co_driver, other)]
            proven += inside or [raw._replace(why=_WHY_CREW_BREAK)]
        found, segments = proven, riding
    if transport == TRANSPORT_GOODS or not found:
        return found, counts
    passenger, _ = _breaks(segments, passenger=True)
    found = [raw if raw.why or raw.start < PASSENGER_RULES_FROM
             or any(_periods_meet(raw, other) for other in passenger)
             else raw._replace(why=_WHY_PASSENGER_BREAK)
             for raw in found]
    return found, counts


def _breaks(segments, passenger=False):
    """Art. 7: driving accumulated between qualifying breaks.

    A qualifying break is 45 min, or 15 min followed by 30 min. With
    ``passenger`` (art. 7 third paragraph, Reg. (EU) 2024/1258) it may also be
    two breaks of at least 15 min each in either order, as long as together
    they reach the 45 min minimum (recital 8 of Reg. 2024/1258): 30 + 15 and
    20 + 25 qualify, 15 + 15 does not.
    """
    found: list[_Raw] = []
    assessed = 0
    acc = 0
    stretch_start = None
    last_drive_end = 0
    split_started = False
    first_part = 0

    def close():
        nonlocal assessed
        if stretch_start is None:
            return
        assessed += 1
        minutes = acc // 60
        if minutes > BREAK_AFTER_DRIVING_MIN:
            found.append(_Raw(
                RULE_BREAK, stretch_start, last_drive_end, minutes, BREAK_AFTER_DRIVING_MIN, "minutes",
                f"{format_minutes(minutes)} of driving without a qualifying break (45 min, or 15 min "
                f"then 30 min); limit {format_minutes(BREAK_AFTER_DRIVING_MIN)}."))

    for start, end, kind in segments:
        length_min = (end - start) // 60
        if kind == DRIVE:
            if stretch_start is None:
                stretch_start = start
            acc += end - start
            last_drive_end = end
        elif kind == REST:
            second = split_started and (
                length_min >= BREAK_SPLIT_SECOND_MIN
                or (passenger and length_min >= BREAK_PASSENGER_SECOND_MIN
                    and first_part + length_min >= BREAK_FULL_MIN))
            if length_min >= BREAK_FULL_MIN or second:
                close()
                acc = 0
                stretch_start = None
                split_started = False
                first_part = 0
            elif length_min >= BREAK_SPLIT_FIRST_MIN:
                split_started = True
                first_part = max(first_part, length_min)
    close()
    return found, {RULE_BREAK: assessed}


class _Period(NamedTuple):
    """A daily driving period: from the end of one rest to the next rest."""

    start: int
    end: int
    open_start: bool


def _passenger_late_rest(runs, i, ref, drive):
    """Art. 8(2a): a 9 h rest inside 25 h after ``ref`` with at most 7 h of driving before it."""
    window_end = ref + PASSENGER_DAILY_REST_WINDOW_MIN * 60
    j = i
    while j < len(runs) and runs[j].start < window_end:
        run = runs[j]
        if (run.net_until(window_end) >= REDUCED_DAILY_REST_MIN * 60
                and drive.between(ref, run.start) <= PASSENGER_DAILY_DRIVING_MIN * 60):
            return True
        j += 1
    return False


class _Team(NamedTuple):
    """What tells a single driver's daily driving period from a multi-manned one."""

    crew: tuple[tuple[int, int], ...]
    manual: tuple[tuple[int, int], ...]
    drive: _DriveIndex


def _manning(team, ref, until):
    """Whether the daily driving period from ``ref`` to ``until`` was multi-manned (art. 4(o)).

    ``_SINGLE``: no crew status in its first 24 h. ``_MULTI``: crew status all
    the way from one hour after the first driving to ``until`` (at most 30 h
    after ``ref``). ``_MIXED``: anything else, and a period with no crew status
    but with entries made by hand and no driving after the first hour.
    """
    day_end = min(until, ref + _DAY)
    first = team.drive.first(ref, until)
    start = (ref if first is None else first) + MULTI_MANNING_OPTIONAL_MIN * 60
    if not any(_overlap(s, e, ref, day_end) for s, e in team.crew):
        by_hand = any(_overlap(s, e, ref, day_end) for s, e in team.manual)
        return _MIXED if by_hand and not team.drive.between(start, day_end) else _SINGLE
    end = min(until, ref + MULTI_MANNING_REST_WINDOW_MIN * 60)
    covered = start < end and sum(_overlap(s, e, start, end) for s, e in team.crew) >= end - start
    return _MULTI if covered else _MIXED


def _daily(runs, t0, t1, drive=None, transport=None, team=None):
    """Art. 8(1)-(5): daily rests, and the daily driving periods between them.

    ``team``: a multi-manned period has 30 h for its daily rest (art. 8(5), see
    :func:`_manning`).
    """
    team = team or _Team((), (), _DriveIndex(()))
    found: list[_Raw] = []
    periods: list[_Period] = []
    assessed_rest = 0
    assessed_reduced = 0
    # ``reduced``: rests that may be reduced ones; ``sure``: those the record shows to be.
    ref, ref_open, i, reduced, sure = t0, True, 0, 0, 0
    if runs and runs[0].open_start:
        # The data opens inside a rest of unknown length: read it as a weekly rest.
        if runs[0].open_end:
            return found, periods, {RULE_DAILY_REST: 0, RULE_REDUCED_REST_COUNT: 0}
        ref, ref_open, i = runs[0].end, False, 1

    while ref < t1:
        window_end = ref + _DAY
        chosen = None
        split = False
        longest = 0
        j = i
        while j < len(runs) and runs[j].start < window_end:
            run = runs[j]
            inside = run.net_until(window_end)
            longest = max(longest, inside)
            if inside >= REDUCED_DAILY_REST_MIN * 60:
                chosen = j
                break
            if inside >= SPLIT_REST_FIRST_MIN * 60 and run.end <= window_end:
                split = True
            j += 1
        late = False
        if chosen is None:
            if window_end > t1:
                periods.append(_Period(ref, t1, ref_open))     # window still open at the end
                break
            j = i
            while j < len(runs) and not (runs[j].length >= REDUCED_DAILY_REST_MIN * 60 or runs[j].open_end):
                j += 1
            manning = _manning(team, ref, runs[j].start if j < len(runs) else t1)
            multi_end = ref + MULTI_MANNING_REST_WINDOW_MIN * 60
            # Art. 8(5) is met, or may still be: the data end before its 30 hours do.
            in_30h = multi_end > t1 or (j < len(runs) and runs[j].net_until(multi_end) >= REDUCED_DAILY_REST_MIN * 60)
            why = []
            if (transport != TRANSPORT_GOODS and drive is not None and not ref_open
                    and ref >= PASSENGER_RULES_FROM and _passenger_late_rest(runs, i, ref, drive)):
                why.append(_WHY_PASSENGER_DAILY_REST)
            if manning == _SINGLE or (manning == _MIXED and in_30h):
                assessed_rest += 1
                if manning == _MIXED:
                    why.insert(0, _WHY_CREW)
                found.append(_Raw(
                    RULE_DAILY_REST, ref, window_end, longest // 60, REDUCED_DAILY_REST_MIN, "minutes",
                    f"No daily rest of at least 9h within the 24 hours after the previous rest ended; "
                    f"the longest rest inside that window is {format_minutes(longest // 60)}.", " ".join(why)))
            elif not in_30h:
                assessed_rest += 1
                longest = max((run.net_until(multi_end) for run in runs[i:j + 1] if run.start < multi_end), default=0)
                partly = (" The card does not show whether there was a second driver all the way: it is judged "
                          "against the 30 hours, the longer window." if manning == _MIXED else "")
                found.append(_Raw(
                    RULE_DAILY_REST, ref, multi_end, longest // 60, REDUCED_DAILY_REST_MIN, "minutes",
                    f"No daily rest of at least 9h within the 30 hours after the previous rest ended "
                    f"(multi-manning, art. 8(5)); the longest rest inside that window is "
                    f"{format_minutes(longest // 60)}.{partly}", article=MULTI_MANNING_DAILY_REST[0],
                    title=MULTI_MANNING_DAILY_REST[1]))
            elif multi_end <= t1:
                assessed_rest += 1
            if j == len(runs):
                periods.append(_Period(ref, t1, ref_open))
                break
            chosen, late = j, True
        else:
            assessed_rest += 1
        run = runs[chosen]
        periods.append(_Period(ref, run.start, ref_open))
        inside = run.net_until(window_end)
        if run.length >= REDUCED_WEEKLY_REST_MIN * 60 or run.open_end:
            reduced = sure = 0
        elif not ref_open:
            # One driver: the part inside 24 h decides (art. 8(2)). Multi-manned: the
            # rest itself (art. 4(g)), taken inside the 30 h of art. 8(5).
            alone = not late and inside < REGULAR_DAILY_REST_MIN * 60 and not split
            inside_30h = run.net_until(ref + MULTI_MANNING_REST_WINDOW_MIN * 60)
            team_rest = (inside_30h >= REDUCED_DAILY_REST_MIN * 60
                         and not any(runs[k].length >= SPLIT_REST_FIRST_MIN * 60 for k in range(i, chosen)))
            team_sure = team_rest and run.length < REGULAR_DAILY_REST_MIN * 60
            team_may = team_rest and inside_30h < REGULAR_DAILY_REST_MIN * 60
            manning = _manning(team, ref, run.start)
            shown, possible = {_SINGLE: (alone, alone), _MULTI: (team_sure, team_may),
                               _MIXED: (alone and team_sure, alone or team_may)}[manning]
            if possible:
                reduced += 1
                sure += shown
                assessed_reduced += 1
                if reduced > MAX_REDUCED_DAILY_RESTS:
                    proven = shown and sure > MAX_REDUCED_DAILY_RESTS
                    number = sure if proven else reduced
                    measure = (f"{format_minutes(inside // 60)} inside its 24-hour window" if manning != _MULTI
                               else f"{format_minutes(run.length // 60)}, multi-manned")
                    found.append(_Raw(
                        RULE_REDUCED_REST_COUNT, run.start, run.end, number, MAX_REDUCED_DAILY_RESTS, "count",
                        f"Reduced daily rest ({measure}) is number {number} since the last weekly rest; "
                        f"at most {MAX_REDUCED_DAILY_RESTS} are allowed.", "" if proven else _WHY_CREW_COUNT))
        ref, ref_open, i = run.end, False, chosen + 1
        if run.open_end:
            break
    return found, periods, {RULE_DAILY_REST: assessed_rest, RULE_REDUCED_REST_COUNT: assessed_reduced}


def _daily_driving(periods, drive, zone=_UTC):
    """Art. 6(1): 9 h per daily driving period, 10 h at most twice a week."""
    found: list[_Raw] = []
    extensions: dict[int, int] = {}
    for period in periods:
        minutes = drive.between(period.start, period.end) // 60
        if minutes > DAILY_DRIVING_EXTENDED_MIN:
            found.append(_Raw(
                RULE_DAILY_DRIVING, period.start, period.end, minutes, DAILY_DRIVING_EXTENDED_MIN, "minutes",
                f"{format_minutes(minutes)} of driving between two daily rests; limit 10h00 "
                f"(9h00, extendable to 10h00 twice a week)."))
        elif minutes > DAILY_DRIVING_MIN and not period.open_start:
            week = zone.week_start(period.start)
            extensions[week] = extensions.get(week, 0) + 1
            if extensions[week] > DAILY_EXTENSIONS_PER_WEEK:
                found.append(_Raw(
                    RULE_DAILY_EXTENSIONS, period.start, period.end, extensions[week],
                    DAILY_EXTENSIONS_PER_WEEK, "count",
                    f"Daily driving of {format_minutes(minutes)} is extended day number "
                    f"{extensions[week]} above 9h00 in the week starting {zone.label(week)}; at most "
                    f"{DAILY_EXTENSIONS_PER_WEEK} are allowed."))
    weeks = {zone.week_start(p.start) for p in periods if not p.open_start}
    return found, {RULE_DAILY_DRIVING: len(periods), RULE_DAILY_EXTENSIONS: len(weeks)}


def _weeks(t0, t1, zone=_UTC):
    return zone.weeks(t0, t1)


def _weekly_driving(t0, t1, drive, zone=_UTC):
    """Art. 6(2)-(3): 56 h per fixed week, 90 h per two consecutive weeks."""
    found: list[_Raw] = []
    weeks = _weeks(t0, t1, zone)
    totals = [drive.between(w, weeks.after(k)) // 60 for k, w in enumerate(weeks)]
    full = [w >= t0 and weeks.after(k) <= t1 for k, w in enumerate(weeks)]
    for k, (week, minutes) in enumerate(zip(weeks, totals, strict=True)):
        if minutes > WEEKLY_DRIVING_MIN:
            found.append(_Raw(
                RULE_WEEKLY_DRIVING, week, weeks.after(k), minutes, WEEKLY_DRIVING_MIN, "minutes",
                f"{format_minutes(minutes)} of driving in the fixed week starting {zone.label(week)}; "
                f"limit {format_minutes(WEEKLY_DRIVING_MIN)}."))
    pairs = 0
    for k in range(len(weeks) - 1):
        minutes = totals[k] + totals[k + 1]
        pairs += full[k] and full[k + 1]
        if minutes > FORTNIGHTLY_DRIVING_MIN:
            found.append(_Raw(
                RULE_FORTNIGHTLY_DRIVING, weeks[k], weeks.after(k, 2), minutes, FORTNIGHTLY_DRIVING_MIN,
                "minutes",
                f"{format_minutes(minutes)} of driving in the two consecutive weeks starting "
                f"{zone.label(weeks[k])}; limit {format_minutes(FORTNIGHTLY_DRIVING_MIN)}."))
    return found, {RULE_WEEKLY_DRIVING: sum(full), RULE_FORTNIGHTLY_DRIVING: pairs}


def _is_regular_weekly(run):
    """A weekly rest of at least 45 h, or one cut by an edge of the data (length unknown)."""
    return run.length >= REGULAR_WEEKLY_REST_MIN * 60 or run.open_start or run.open_end


class _Weekly(NamedTuple):
    """A rest long enough to be weekly, with what the weekly rules read of it, computed once."""

    start: int
    end: int
    open_start: bool
    open_end: bool
    length: int
    #: Indices of the fixed weeks the rest touches.
    touched: tuple[int, ...]


def _weekly_runs(runs, weeks):
    """The runs of weekly length (or cut by an edge of the data), as :class:`_Weekly`."""
    out = []
    for run in runs:
        length = run.length
        if length >= REDUCED_WEEKLY_REST_MIN * 60 or run.open_start or run.open_end:
            first = max(0, weeks.locate(run.start)) if weeks else 0
            last = min(len(weeks) - 1, weeks.locate(run.end - 1)) if weeks else -1
            out.append(_Weekly(run.start, run.end, run.open_start, run.open_end, length,
                               tuple(range(first, last + 1))))
    return out


def _judged_pairs(weeks, t0, t1):
    """Pairs of weeks (by their first week) fully inside the data."""
    return [k for k in range(len(weeks) - 1) if weeks[k] >= t0 and weeks.after(k, 2) <= t1]


def _two_week_tables(weekly, weeks):
    """Art. 8(9) tables: per week (rests, regular rests); spanning rests; weeks a rest covers."""
    fixed = [[0, 0] for _ in weeks]             # per week: rests, regular rests
    spanning: dict[int, bool] = {}              # boundary k (weeks k | k+1) -> regular
    whole: set[int] = set()                     # weeks a single rest covers entirely
    for run in weekly:
        _table_add(run, weeks, fixed, spanning, whole, 1)
    return fixed, spanning, whole


def _table_add(run, weeks, fixed, spanning, whole, sign):
    """Add (``sign`` 1) or take away (-1) one weekly rest in the :func:`_two_week_tables`."""
    idx = run.touched
    if not idx:
        return
    regular = _is_regular_weekly(run)
    covered = [k for k in idx if run.start <= weeks[k] and run.end >= weeks.after(k)]
    if sign > 0:
        whole.update(covered)
    else:
        whole.difference_update(covered)        # rests do not overlap: the weeks were its own
    if len(idx) == 2:
        if sign > 0:
            spanning[idx[0]] = regular
        else:
            spanning.pop(idx[0], None)
    else:
        # One week; or a rest holding a whole week (leave), counted at both ends.
        for k in {idx[0], idx[-1]}:
            fixed[k][0] += sign
            fixed[k][1] += sign * regular


def _failing_pairs(fixed, spanning, to_judge, n, need_regular, upto=None, start=0, relief=()):
    """Pairs of weeks where no assignment of the spanning rests works (first failure first).

    A pair depends only on the pairs before it, so ``upto`` may stop the walk there.
    ``start`` may begin the walk at a pair that depends on nothing before it: no
    rest crosses the boundary before it nor the one inside it. A pair in
    ``relief`` needs no regular rest (a derogation may apply to that pair
    alone); the others need one if ``need_regular``.
    """
    failed = set()
    states = _first_states(spanning, start)
    last = n - 1 if upto is None else min(n - 1, upto + 1)
    for p in range(start, last):
        states, failing = _pair_step(fixed, spanning, p in to_judge, p, states, n,
                                     need_regular and p not in relief)
        if failing:
            failed.add(p)
    return failed


def _first_states(spanning, p):
    """:func:`_failing_pairs` states before pair ``p``: (choice at p-1 | p, at p | p+1)."""
    return {(None, here) for here in (("L", "R") if p in spanning else (None,))}


def _pair_ok(fixed, spanning, p, before, after, need_regular):
    """Whether pair ``p`` meets the rule, the spanning rests given as ``before`` (across
    weeks p-1 | p) and ``after`` (across p+1 | p+2) say."""
    count = fixed[p][0] + fixed[p + 1][0]
    regular = fixed[p][1] + fixed[p + 1][1]
    if before == "R":                           # the rest across weeks p-1 | p, given to week p
        count, regular = count + 1, regular + spanning[p - 1]
    if p in spanning:                           # across p | p+1: inside the pair either way
        count, regular = count + 1, regular + spanning[p]
    if after == "L":                            # across p+1 | p+2, given to week p+1
        count, regular = count + 1, regular + spanning[p + 1]
    return count >= WEEKLY_RESTS_PER_TWO_WEEKS and (regular >= 1 or not need_regular)


def _following(spanning, p, n):
    """The choices at the boundary p+1 | p+2 that the pair after ``p`` shares with it."""
    return (("L", "R") if p + 1 in spanning else (None,)) if p + 1 < n - 1 else (None,)


def _pair_step(fixed, spanning, judge, p, states, n, need_regular):
    """One step of :func:`_failing_pairs`: the states after pair ``p``, and whether it fails."""
    following = _following(spanning, p, n)
    reachable = {(here, after) for before, here in states for after in following
                 if not judge or _pair_ok(fixed, spanning, p, before, after, need_regular)}
    if reachable:
        return reachable, False
    return {(here, after) for _, here in states for after in following}, True


def _four_weeks_fail(weekly, weeks, t0, t1, p):
    """Art. 8(6) third subparagraph: a fully recorded four-week window around ``p`` fails."""
    n = len(weeks)
    for q in (p - 2, p - 1, p):
        if q < 0 or q + 3 >= n or weeks[q] < t0 or weeks.after(q, 4) > t1:
            continue
        start, end = weeks[q], weeks.after(q, 4)
        inside = [r for r in weekly if r.start < end and r.end > start]
        if (len(inside) < WEEKLY_RESTS_PER_FOUR_WEEKS
                or sum(map(_is_regular_weekly, inside)) < REGULAR_WEEKLY_RESTS_PER_FOUR_WEEKS):
            return True
    return False


def _postponed(weekly, t0, t1):
    """Art. 8(6a): the late weekly-rest intervals :func:`_weekly_rest` may lift by twelve days
    (transport aside): at most twelve 24-hour periods, after a regular or unknown weekly rest."""
    interval = WEEKLY_REST_INTERVAL_MIN * 60
    out = []

    def late(ref, until, previous):
        if ((until - ref) // 60 <= POSTPONED_WEEKLY_REST_INTERVAL_MIN
                and (previous is None or _is_regular_weekly(previous))):
            out.append((ref, until))

    previous = None
    for run in weekly:
        if previous is None and run.open_start:
            previous = run
            continue
        ref = t0 if previous is None else previous.end
        if run.start - ref > interval:
            late(ref, run.start, previous)
        previous = run
    ref = t0 if previous is None else previous.end
    if t1 - ref > interval:
        late(ref, t1, previous)
    return out


def _weekly_rest(runs, t0, t1, transport=None, weekly=None, zone=_UTC):
    """Art. 8(6), 8(6a), 8(9): weekly rest interval and the two-week requirement.

    ``weekly`` may give the :func:`_weekly_runs` of ``runs`` already computed.
    """
    found: list[_Raw] = []
    if weekly is None:
        weekly = _weekly_runs(runs, _weeks(t0, t1, zone))
    interval = WEEKLY_REST_INTERVAL_MIN * 60
    postponable = transport != TRANSPORT_GOODS
    postponed: list[tuple[int, int]] = []
    assessed = 0

    def late(ref, until, previous, detail):
        minutes = (until - ref) // 60
        why = ""
        # Art. 8(6a): up to twelve 24-hour periods after a regular weekly rest
        # (an unknown previous rest may have been regular).
        if (postponable and minutes <= POSTPONED_WEEKLY_REST_INTERVAL_MIN
                and (previous is None or _is_regular_weekly(previous))):
            why = _WHY_TWELVE_DAYS
            postponed.append((ref, until))
        found.append(_Raw(RULE_WEEKLY_REST_START, ref, until, minutes, WEEKLY_REST_INTERVAL_MIN, "minutes",
                          detail.format(format_minutes(minutes)), why))

    previous = None
    for run in weekly:
        if previous is None and run.open_start:
            previous = run
            continue
        ref = t0 if previous is None else previous.end
        assessed += 1
        if run.start - ref > interval:
            since = "the start of the data" if previous is None else "the end of the previous weekly rest"
            late(ref, run.start, previous,
                 f"Weekly rest started {{}} after {since}; it must start within "
                 f"six 24-hour periods ({format_minutes(WEEKLY_REST_INTERVAL_MIN)}).")
        previous = run
    ref = t0 if previous is None else previous.end
    if t1 - ref > interval:
        assessed += 1
        late(ref, t1, previous,
             f"No weekly rest started within six 24-hour periods ({format_minutes(WEEKLY_REST_INTERVAL_MIN)}); "
             f"{{}} recorded without one.")

    weeks = _weeks(t0, t1, zone)
    n = len(weeks)
    judged = _judged_pairs(weeks, t0, t1)
    fixed, spanning, whole = _two_week_tables(weekly, weeks)
    to_judge = {k for k in judged if k not in whole and k + 1 not in whole}

    def failing_pairs(need_regular):
        return _failing_pairs(fixed, spanning, to_judge, n, need_regular)

    def four_weeks_fail(p):
        return _four_weeks_fail(weekly, weeks, t0, t1, p)

    strict = failing_pairs(need_regular=True)
    relaxed = failing_pairs(need_regular=False)
    # A pair a derogation may relieve of the regular rest: not passenger transport, and
    # the four-week windows around it met (art. 8(6) third subparagraph).
    allowed = set() if transport == TRANSPORT_PASSENGER or not strict else {
        p for p in to_judge if not four_weeks_fail(p)}
    # The pairs that still fail when only those pairs are relieved: one derogation
    # cannot excuse a pair if the choices of art. 8(9) it needs fail another pair.
    relieved = _failing_pairs(fixed, spanning, to_judge, n, True, relief=allowed)
    for p in sorted(strict | relaxed | relieved):
        start, end = weeks[p], weeks.after(p, 2)
        inside = [r for r in weekly if r.start < end and r.end > start]
        regular = [r for r in inside if _is_regular_weekly(r)]
        if len(inside) >= WEEKLY_RESTS_PER_TWO_WEEKS and regular:
            detail = (f"{len(inside)} weekly rest(s), {len(regular)} of them regular (45h), touch the two "
                      f"weeks starting {zone.label(start)}, but a weekly rest that falls in two weeks counts "
                      f"in either week, not in both (art. 8(9)), and no such choice gives every pair of "
                      f"weeks two weekly rests, one of them regular.")
        else:
            detail = (f"{len(inside)} weekly rest(s), {len(regular)} of them regular (45h), in the two weeks "
                      f"starting {zone.label(start)}; at least two are required, one of them regular.")
        why = ""
        if p in allowed and p not in relieved and p not in relaxed:
            why = _WHY_TWO_REDUCED
        elif postponable and any(_overlap(s, e, start, end) for s, e in postponed):
            why = _WHY_TWELVE_DAYS
        found.append(_Raw(RULE_WEEKLY_REST_TWO_WEEKS, start, end, len(inside), WEEKLY_RESTS_PER_TWO_WEEKS,
                          "count", detail, why))
    return found, {RULE_WEEKLY_REST_START: assessed, RULE_WEEKLY_REST_TWO_WEEKS: len(judged)}


#: Art. 8(6b)-(7): the compensation of a reduced weekly rest is taken en bloc
#: before the end of the third week following the week of the reduced rest, and attached
#: to another rest of at least 9 h (art. 8(7)).
COMPENSATION_ATTACH_MIN = REDUCED_DAILY_REST_MIN
COMPENSATION_WEEKS = 3
#: Art. 8(6): the reduced rest is 24 h or more and under 45 h.
_COMPENSATION_FULL_MIN = REGULAR_WEEKLY_REST_MIN


def _share_compensation(owed, options):
    """Assign reduced rests to the rests that make them up.

    ``owed[d]`` is what reduction ``d`` is short, in seconds; ``options`` lists, in time
    order, ``(k, free, is_reduced, feasible)`` for each rest: its free seconds and the
    reductions it may make up. One rest may make up several reductions, each taken whole,
    while their sum fits its free seconds.

    The assignment leaves the fewest reductions without a rest; then it takes as few
    reduced rests as possible, then serves the earlier reductions first. A reduction's
    window starts and ends no earlier than the one before it, so only the few open at the
    same time need to be kept apart. Returns ``{d: k}``.
    """
    last_use = {}
    for n, (_, _, _, feasible) in enumerate(options):
        for d in feasible:
            last_use[d] = n
    total = len(owed)
    # served reductions still open -> (score, assignment)
    states = {frozenset(): ((0, 0, 0), ())}
    for n, (k, free, is_reduced, feasible) in enumerate(options):
        following: dict[frozenset, tuple] = {}
        for served, (score, chosen) in states.items():
            pending = [d for d in feasible if d not in served]
            subsets = [((), 0)]
            for d in pending:
                subsets += [(sub + (d,), used + owed[d]) for sub, used in subsets
                            if used + owed[d] <= free]
            for sub, _ in subsets:
                new_score = (score[0] + len(sub),
                             score[1] - (1 if sub and is_reduced else 0),
                             score[2] + sum(1 << (total - 1 - d) for d in sub))
                key = frozenset(d for d in served.union(sub) if last_use[d] > n)
                if key not in following or new_score > following[key][0]:
                    following[key] = (new_score, chosen + tuple((d, k) for d in sub))
        states = following
    return dict(max(states.values())[1])


def _compensation_hours(run):
    """Seconds of ``run`` that may make up a reduced weekly rest (infinite when open).

    A rest of at least 45 h is itself the regular weekly rest its week needs, so only
    the hours beyond 45 h are free. Any other rest gives its hours beyond the 9 h it is
    attached to.
    """
    if run.open_end:
        return float("inf")         # read as long enough (favourable reading)
    if run.length >= _COMPENSATION_FULL_MIN * 60:
        return run.length - _COMPENSATION_FULL_MIN * 60
    return run.length - COMPENSATION_ATTACH_MIN * 60


def _reduced_weekly(run):
    """A closed rest of 24 h or more and under 45 h."""
    return (not run.open_start and not run.open_end
            and REDUCED_WEEKLY_REST_MIN * 60 <= run.length < _COMPENSATION_FULL_MIN * 60)


def _next_to_reduced(runs, i, required):
    """Whether the required weekly rest ``runs[i]`` has another required reduced rest next to it.

    Two consecutive reduced weekly rests are the derogation of art. 8(6) third
    subparagraph: the card cannot prove the transport it needs, so the derogation is
    left open unless the transport is passenger transport. An additional reduced rest
    that a later weekly rest supersedes is not a weekly rest of its week and does not
    make such a pair.
    """
    for step in (-1, 1):
        j = i + step
        while 0 <= j < len(runs) and not (runs[j].open_start or runs[j].open_end
                                          or runs[j].length >= REDUCED_WEEKLY_REST_MIN * 60):
            j += step
        if (0 <= j < len(runs) and runs[j].start in required
                and _reduced_weekly(runs[j])):
            return True
    return False


#: Commission guidance on art. 8(6b): more than two reduced weekly rests in a four-week
#: period make the additional ones uncompensated (the one closest to the deadline counts).
REDUCED_WEEKLY_RESTS_PER_FOUR_WEEKS = 2


def _counted_weeks(weeks, weekly):
    """The week each weekly rest counts for, keyed by its start.

    A rest that spans two weeks counts in either, not both (art. 8(9)). It counts in the
    later one only when no weekly rest starts in that week and another one already counts
    in the earlier week. Otherwise it counts in the earlier one, as in the
    Commission example (a Sunday to Monday rest beside an additional Wednesday one).
    ``weekly`` is in time order.
    """
    def later_week(run):
        return min(len(weeks) - 1, weeks.locate(run.end - 1))

    starting = {weeks.locate(run.start) for run in weekly}
    counted: dict[int, int] = {}
    taken: set[int] = set()
    for run in weekly:
        first, later = weeks.locate(run.start), later_week(run)
        week = later
        if 0 <= first < later and (first not in taken or later in starting):
            week = first
        counted[run.start] = week
        taken.add(week)
    return counted


def _crowded(weeks, week, reduced):
    """Whether four consecutive calendar weeks holding ``week`` hold more than two reduced rests."""
    for q in range(max(0, week - 3), min(week, len(weeks) - 1) + 1):
        if sum(1 for _, w in reduced if q <= w < q + 4) > REDUCED_WEEKLY_RESTS_PER_FOUR_WEEKS:
            return True
    return False


def _compensation_demands(runs, weeks, t0):
    """The reduced weekly rests that must be made up.

    Every reduced rest must be made up, unless the four-week period around it holds more
    than two reduced weekly rests (Commission guidance on art. 8(6b)). Then one rest per
    week is the week's weekly rest and must be made up: the one closest to the six-day
    deadline from the previous week's weekly rest. The other reduced rests of that week
    are additional and do not.
    """
    weekly = _weekly_runs(runs, weeks)
    interval = WEEKLY_REST_INTERVAL_MIN * 60
    counted = _counted_weeks(weeks, weekly)
    by_week: dict[int, list] = {}
    for run in weekly:
        if _reduced_weekly(_Run(run.start, run.end, run.open_start, run.open_end)):
            by_week.setdefault(counted[run.start], []).append(run)
    reduced = [(run.start, week) for week, items in by_week.items() for run in items]
    required: set[int] = set()
    for week, items in by_week.items():
        if not _crowded(weeks, week, reduced):
            required.update(run.start for run in items)
            continue
        previous_end = max((run.end for run in weekly if counted[run.start] < week), default=t0)
        deadline = previous_end + interval
        before = [run for run in items if run.start <= deadline]
        chosen = (max(before, key=lambda run: run.start) if before
                  else min(items, key=lambda run: run.start))
        required.add(chosen.start)
    # A regular rest covers its week whether it comes before or after a shorter
    # rest that may compensate an earlier reduction.
    regular_weeks = {
        counted[run.start] for run in weekly
        if not run.open_start and not run.open_end and run.length >= _COMPENSATION_FULL_MIN * 60
    }
    by_start = {run.start: run for run in weekly}
    kept: set[int] = set()
    for start in sorted(required):
        run = by_start[start]
        week = counted[start]
        if week in regular_weeks:
            covers = False
            for earlier in sorted(kept):
                prev = by_start[earlier]
                if run.start < prev.end:
                    continue
                last = min(len(weeks) - 1, weeks.locate(prev.end - 1))
                if last >= 0 and run.end <= weeks.after(last, COMPENSATION_WEEKS + 1):
                    covers = True
                    break
            if covers:
                continue
        kept.add(start)
    return kept


def _rest_compensation(runs, t0, t1, transport=None, zone=_UTC):
    """Art. 8(6b)-(7): each reduced weekly rest of a week must be made up by one rest.

    The rest that makes it up must start after it, end before the end of the third week
    following its week (the favourable week when it spans two), and hold, beyond what its
    own week needs (45 h, or the 9 h it is attached to), the reduced rest's shortfall. One
    rest may make up several reductions: the 45 h or the 9 h count once, and each shortfall
    needs hours of its own. :func:`_share_compensation` leaves as few reductions as possible
    without a rest, whatever order they come in. Which reduced rests need compensation is
    :func:`_compensation_demands`. One whose deadline the data does not reach is not
    judged.

    Returns the findings, the units judged, and the indices of the rests that make a
    reduced rest up. A closed one of less than 45 h is no weekly rest any more: its hours
    make up the reduction, so they cannot also count as the weekly rest of its week.
    """
    weeks = _weeks(t0, t1, zone)
    weekly = _weekly_runs(runs, weeks)
    found: list[_Raw] = []
    assessed = 0
    required = _compensation_demands(runs, weeks, t0)
    demand_idx = {i for i, run in enumerate(runs) if _reduced_weekly(run) and run.start in required}
    # (index into runs, deadline, last week) of each reduced rest that is judged
    demands: list[tuple[int, int, int]] = []
    for i in sorted(demand_idx):
        last = min(len(weeks) - 1, weeks.locate(runs[i].end - 1))
        if last < 0 or last + COMPENSATION_WEEKS + 1 >= len(weeks.bounds):
            continue
        deadline = weeks.after(last, COMPENSATION_WEEKS + 1)
        if deadline > t1:
            continue
        assessed += 1
        demands.append((i, deadline, last))

    def owed(i):
        return _COMPENSATION_FULL_MIN * 60 - runs[i].length

    def pair_last_start(i):
        """Start of the last rest of the consecutive required reduced pair holding run i."""
        for step in (-1, 1):
            j = i + step
            while 0 <= j < len(runs) and not (runs[j].open_start or runs[j].open_end
                                              or runs[j].length >= REDUCED_WEEKLY_REST_MIN * 60):
                j += step
            if (0 <= j < len(runs) and runs[j].start in required
                    and _reduced_weekly(runs[j])):
                return max(runs[i].start, runs[j].start)
        return None

    def window(d):
        i, deadline, _ = demands[d]
        limit = deadline
        pair_last = None
        if (transport != TRANSPORT_PASSENGER
                and not _four_weeks_fail(weekly, weeks, t0, t1, weeks.locate(runs[i].start))):
            pair_last = pair_last_start(i)
        if pair_last is not None:
            # Art. 8(6b), second subparagraph: after two consecutive reduced weekly rests
            # the next weekly rest must be preceded by the compensation (attached to it, as
            # one block, is also preceding it: its start is the next weekly rest's start).
            next_weekly = next((w.start for w in weekly if w.start > pair_last), None)
            if next_weekly is not None:
                limit = min(limit, next_weekly)
        return [k for k in range(i + 1, len(runs))
                if runs[k].start >= runs[i].end and runs[k].end <= deadline
                and runs[k].start <= limit and k not in demand_idx]

    owed_by = [owed(i) for i, _, _ in demands]
    windows = [window(d) for d in range(len(demands))]
    options = []
    for k in sorted({k for found_here in windows for k in found_here}):
        options.append((k, _compensation_hours(runs[k]), _reduced_weekly(runs[k]),
                        [d for d, found_here in enumerate(windows) if k in found_here]))
    match = _share_compensation(owed_by, options)   # demand index -> rest that makes it up
    spent: dict[int, int] = {}              # rest -> seconds already used
    for d, k in match.items():
        spent[k] = spent.get(k, 0) + owed_by[d]
    for d, (i, deadline, last) in enumerate(demands):
        if d in match:
            continue
        run = runs[i]
        # The longest rest still free for it, counted as the 9 h plus the free hours.
        left = max((_compensation_hours(runs[k]) - spent.get(k, 0) for k in windows[d]), default=0)
        best = left + COMPENSATION_ATTACH_MIN * 60 if left > 0 else 0
        # The two-consecutive derogation is open only while the card does not contradict
        # its four-week condition (art. 8(6) third subparagraph).
        why = ""
        if (transport != TRANSPORT_PASSENGER and _next_to_reduced(runs, i, required)
                and not _four_weeks_fail(weekly, weeks, t0, t1, weeks.locate(run.start))):
            why = _WHY_TWO_REDUCED
        owed_min = owed(i) // 60
        if not windows[d]:
            tail = "None is recorded in time."
        elif any(_compensation_hours(runs[k]) > 0 for k in windows[d]):
            tail = "No rest recorded in time holds enough free hours."
        else:
            tail = "No rest recorded in time is long enough to make it up."
        detail = (f"Reduced weekly rest of {format_minutes(run.length // 60)} is {format_minutes(owed_min)} "
                  f"short of 45 h; it must be made up en bloc by a rest of at least "
                  f"{format_minutes(owed_min + COMPENSATION_ATTACH_MIN)} (a rest of 45 h or more gives only "
                  f"the hours beyond 45 h, and hours already making up another reduction do not count), "
                  f"taken before the end of the third week after the week starting "
                  f"{zone.label(weeks[last])}. {tail}")
        found.append(_Raw(RULE_REST_COMPENSATION, run.start, deadline,
                          int(best // 60), owed_min + COMPENSATION_ATTACH_MIN,
                          "minutes", detail, why))
    made_up = {k for k in spent
               if not runs[k].open_start and not runs[k].open_end
               and runs[k].length < _COMPENSATION_FULL_MIN * 60}
    return found, {RULE_REST_COMPENSATION: assessed}, made_up


#: The least activity that separates two rests in the split reading: one
#: minute. Art. 8(6) sets no minimum gap between two weekly rests (inference).
_SPLIT_GAP = 60
#: Combinations of cuts from a week before to a week after a failing pair beyond
#: which it is left undecided (the search itself goes week by week, see
#: _SplitReading._search, and also reaches further cuts).
_SPLIT_LIMIT = 4096
_SPLIT_CLEARED, _SPLIT_DEROGATION, _SPLIT_KEPT = "cleared", "derogation", "kept"
#: How many pairs before a pair the split reading checks the derogation of the
#: pairs it relieves (their four-week windows); the pairs further back are read
#: as relieved wherever that helps, which leaves more results undecided, not fewer.
_RELIEF_REACH = 2


class _SplitReading:
    """Art. 8(6) first subparagraph and 8(9): a third reading, for the two-week rule only.

    The favourable reading makes a rest of every unrecorded period, and a long
    one joins the rests around it into one weekly rest. The same time could
    also hold two weekly rests with a short activity between them: each then
    counts on its own, and each may fall in one week instead of across two.
    This reading cuts the favourable rests, only inside their unrecorded part,
    as near as the record allows to the points that matter (24 h and 45 h from
    either end of the rest or of a first cut, the week boundaries), and keeps a
    two-week failure only if every combination of cuts still fails in that
    pair of weeks.
    """

    def __init__(self, timeline, transport=None, zone=_UTC):
        segments, _, bridges = _interpret(timeline, favourable=True)
        self.t0, self.t1 = timeline.start, timeline.end
        self.transport, self.zone = transport, zone
        self.runs = _rest_runs(segments, bridges, self.t0, self.t1)
        self.weeks = _weeks(self.t0, self.t1, zone)
        self.unknown = []                       # contiguous unrecorded periods
        for s, e, k in timeline.segments:
            if k != UNKNOWN:
                continue
            if self.unknown and self.unknown[-1][1] == s:
                self.unknown[-1] = (self.unknown[-1][0], e)
            else:
                self.unknown.append((s, e))
        self.base = [tuple(_weekly_runs([run], self.weeks)) for run in self.runs]
        self._options_of: dict[int, list] = {}

    def _cut(self, run, cuts):
        """``run`` split by a ``_SPLIT_GAP`` of activity at each of ``cuts``."""
        pieces, start = [], run.start
        for k, cut in enumerate(cuts + (None,)):
            end = run.end if cut is None else cut
            if end > start:
                pieces.append(_Run(start, end, run.open_start and k == 0, run.open_end and cut is None,
                                   tuple(b for b in run.bridges if start <= b[0] and b[1] <= end)))
            if cut is not None:
                start = cut + _SPLIT_GAP
        return pieces

    def _profile(self, weekly):
        """What the two-week rule sees of a cut rest: weeks touched, regular, weeks covered."""
        return tuple((w.touched, _is_regular_weekly(w),
                      tuple(k for k in w.touched
                            if w.start <= self.weeks[k] and w.end >= self.weeks.after(k)))
                     for w in weekly)

    def _options(self, k):
        """The distinct weekly readings of run ``k`` cut inside its unrecorded part (unsplit first)."""
        if k in self._options_of:
            return self._options_of[k]
        run = self.runs[k]
        parts = [(max(s, run.start), min(e, run.end) - _SPLIT_GAP)       # where a cut may start
                 for s, e in self.unknown if s < run.end and e > run.start]
        parts = [(a, b) for a, b in parts if b >= a]
        options = [self.base[k]]
        if parts:
            def nearest(points):
                out = set()
                for p in points:
                    below = [min(p, b) for a, b in parts if a <= p]
                    above = [max(p, a) for a, b in parts if b >= p]
                    out.update(x for x in (max(below, default=None), min(above, default=None)) if x is not None)
                return out

            weekly, regular = REDUCED_WEEKLY_REST_MIN * 60, REGULAR_WEEKLY_REST_MIN * 60
            points = {run.start + weekly, run.start + regular,
                      run.end - weekly - _SPLIT_GAP, run.end - regular - _SPLIT_GAP}
            points.update(p for w in self.weeks[1:] if run.start < w < run.end for p in (w - _SPLIT_GAP, w))
            firsts = sorted(nearest(points))
            cut_sets = [(c,) for c in firsts]
            for c in firsts:
                seconds = nearest(points | {c + _SPLIT_GAP + weekly, c + _SPLIT_GAP + regular})
                cut_sets += [(c, d) for d in sorted(seconds) if d >= c + _SPLIT_GAP]
            if self.transport != TRANSPORT_GOODS:
                # The fewest weekly rests: the unrecorded part cut into pieces
                # shorter than a weekly rest. It never meets the two-week rule
                # better, but it can move a late rest into the twelve days.
                step = weekly // 2
                many = []
                for a, b in parts:
                    many += [c for c in range(a, b, step) if not many or c >= many[-1] + _SPLIT_GAP]
                    if not many or b >= many[-1] + _SPLIT_GAP:
                        many.append(b)
                cut_sets.append(tuple(many))
            seen = {self._profile(options[0])}
            for cuts in cut_sets:
                weekly_pieces = tuple(_weekly_runs(self._cut(run, cuts), self.weeks))
                key = self._profile(weekly_pieces)
                if key not in seen:
                    seen.add(key)
                    options.append(weekly_pieces)
        self._options_of[k] = options
        return options

    def _tables(self):
        if not hasattr(self, "_base_tables"):
            self._flat = [w for base in self.base for w in base]
            self._base_tables = _two_week_tables(self._flat, self.weeks)
            self._judged = _judged_pairs(self.weeks, self.t0, self.t1)
        return self._base_tables

    def _chain_start(self, p):
        """The first pair whose walk can change pair ``p``.

        Art. 8(9) gives a rest across a week boundary to one week or the other,
        and each choice bears on the pairs on both sides, so a cut far before
        the pair can still change it through a chain of such rests. The chain
        breaks at two boundaries in a row that no rest (cut or not) crosses:
        the pairs after them do not depend on anything before.
        """
        if not hasattr(self, "_crossed"):
            self._crossed = {k for k, w in enumerate(self.weeks[1:])
                             for run, base in zip(self.runs, self.base, strict=True)
                             if base and run.start < w < run.end}
        for k in range(p - 1, -1, -1):
            if k not in self._crossed and k + 1 not in self._crossed:
                return k + 1
        return 0

    def _near(self, p, reach=0):
        """Runs from two weeks before pair ``p`` (or ``reach`` pairs before it) to four weeks
        after its start: the four-week windows around the pair lie there, and so does any
        late interval of at most twelve 24-hour periods that overlaps the pair (art. 8(6a))."""
        start = self.weeks[max(p - reach - 2, 0)]
        return [k for k, run in enumerate(self.runs)
                if run.end > start and run.start < self.weeks.after(p, 4)]

    def _distinct(self, k, lo, hi):
        """Option indices of run ``k`` that differ in weeks ``lo`` to ``hi`` (the first of each)."""
        out, seen = [], set()
        for c, option in enumerate(self._options(k)):
            view = self._profile(tuple(w for w in option if any(lo <= q <= hi for q in w.touched)))
            if view not in seen:
                seen.add(view)
                out.append(c)
        return out

    def _search(self, runs, p, two_reduced=False, reach=_RELIEF_REACH):
        """Whether some combination of the cuts of ``runs`` passes pair ``p``.

        Without ``two_reduced``: the pair meets the rule, in both walks of
        :func:`_failing_pairs` (with and without the need for a regular rest),
        as :func:`_weekly_rest` judges it. With ``two_reduced``: the pair fails
        only for want of a regular rest, and the derogation that relieves it
        (art. 8(6) third subparagraph) is open to it and to every earlier pair of
        its chain that the same assignment of the spanning rests also relieves
        (their four-week windows are met); the caller knows that no combination
        meets the rule.

        The walk goes week by week while the cuts are chosen in time order: a
        pair is judged as soon as no cut left can touch its weeks, and a choice
        that leaves the same state as an earlier one is not tried again. Whether
        the windows around a relieved pair are met is known only when every cut is
        chosen: the walk keeps a guess per pair it could relieve (open or not), and
        the guesses are checked at the end.
        """
        fixed, spanning, whole = self._tables()
        n, weeks = len(self.weeks), self.weeks
        k0 = self._chain_start(p)
        reach = max(k0, p - reach)                       # the first pair whose relief is checked
        windows = [q for q in range(max(reach - 2, 0), p + 1) if q + 3 < n and weeks[q] >= self.t0
                   and weeks.after(q, 4) <= self.t1] if two_reduced else []
        position = {q: i for i, q in enumerate(windows)}

        def tally(option):
            out = []
            for q in windows:
                inside = [w for w in option if w.start < weeks.after(q, 4) and w.end > weeks[q]]
                out += [len(inside), sum(map(_is_regular_weekly, inside))]
            return out

        def met(counts, guesses_of):
            """Some set of guesses holds: a pair guessed open has every window around it met,
            one guessed closed has a window that fails."""
            def open_(q):
                return all(counts[2 * position[w]] >= WEEKLY_RESTS_PER_FOUR_WEEKS
                           and counts[2 * position[w] + 1] >= REGULAR_WEEKLY_RESTS_PER_FOUR_WEEKS
                           for w in (q - 2, q - 1, q) if w in position)
            return any(all(open_(q) == want for q, want in guesses) for guesses in guesses_of)

        runs = sorted(runs, key=lambda k: self.runs[k].start)
        lo, hi = (min(k0, reach - 2), p + 3) if two_reduced else (k0, p + 1)
        distinct = [self._distinct(k, lo, hi) for k in runs]
        first = [max(0, weeks.locate(self.runs[k].start)) for k in runs]
        delta = [{c: [a - b for a, b in zip(tally(self._options_of[k][c]), tally(self.base[k]), strict=True)]
                  for c in options} for k, options in zip(runs, distinct, strict=True)]
        tried: set[tuple] = set()

        def swap(k, c, sign):
            """Read run ``k`` as option ``c`` (``sign`` 1) or back as uncut (-1)."""
            old, new = (self.base[k], self._options_of[k][c])[::sign]
            for w in old:
                _table_add(w, weeks, fixed, spanning, whole, -1)
            for w in new:
                _table_add(w, weeks, fixed, spanning, whole, 1)

        def relief_step(judge, q, relief):
            """The walk with a derogation: per set of guesses, the states after pair ``q``.

            A pair judged is guessed open (needs no regular rest) or closed (needs one)
            where that makes a difference; a guess that fails the pair resets its walk."""
            out: dict[tuple, set] = {}
            for guesses, there in relief.items():
                opened, _ = _pair_step(fixed, spanning, judge, q, there, n, False)
                if q < reach:                               # too far back to check: relieved if it helps
                    out.setdefault(guesses, set()).update(opened)
                    continue
                closed, _ = _pair_step(fixed, spanning, judge, q, there, n, True)
                if closed == opened:
                    out.setdefault(guesses, set()).update(closed)
                else:
                    out.setdefault(guesses + ((q, False),), set()).update(closed)
                    out.setdefault(guesses + ((q, True),), set()).update(opened)
            return out

        def relieved(judge, relief):
            """The guesses that leave pair ``p`` passed (it needs the derogation if it fails strict)."""
            out = set()
            for guesses, there in relief.items():
                if not _pair_step(fixed, spanning, judge, p, there, n, True)[1]:
                    out.add(guesses)
                elif not _pair_step(fixed, spanning, judge, p, there, n, False)[1]:
                    out.add(guesses + ((p, True),))
            return out

        def walk(j, states, q, counts, passed):
            if not passed:
                stop = p if j == len(runs) else min(p, first[j] - 2)
                while q <= stop:
                    if states is None:
                        start = _first_states(spanning, q)
                        states = (start, start, {(): start} if two_reduced else None)
                    judge = q in self._judged and q not in whole and q + 1 not in whole
                    strict, failing = _pair_step(fixed, spanning, judge, q, states[0], n, True)
                    relaxed, failing_relaxed = _pair_step(fixed, spanning, judge, q, states[1], n, False)
                    if q == p:
                        if failing_relaxed or (failing and not two_reduced):
                            return False
                        passed = frozenset(relieved(judge, states[2])) if two_reduced else frozenset({()})
                        if not passed:
                            return False
                        states = None
                        break
                    states = (strict, relaxed, relief_step(judge, q, states[2]) if two_reduced else None)
                    q += 1
            if passed and (not two_reduced or j == len(runs)):
                return met(counts, passed)
            ahead = range(q - 1, first[j] + 2)
            key = (j, tuple(counts), passed or (
                q, None if states is None else (frozenset(states[0]), frozenset(states[1]),
                                                None if states[2] is None else frozenset(
                                                    (g, frozenset(s)) for g, s in states[2].items())),
                tuple(tuple(fixed[w]) for w in ahead if 0 <= w < n),
                tuple((b, spanning[b]) for b in ahead if b in spanning),
                tuple(w for w in ahead if w in whole)))
            if key in tried:
                return False
            tried.add(key)
            k = runs[j]
            for c in distinct[j]:
                if c and not passed:
                    swap(k, c, 1)
                try:
                    if walk(j + 1, states, q, [a + b for a, b in zip(counts, delta[j][c], strict=True)], passed):
                        return True
                finally:
                    if c and not passed:
                        swap(k, c, -1)
            return False

        return walk(0, None, k0, tally(self._flat), False)

    def _twelve_days_possible(self, p):
        """Whether some combination of cuts leaves a late weekly-rest interval that
        may be postponed (art. 8(6a)) over pair ``p``: :func:`_postponed` walked over
        the runs near the pair, keeping each distinct previous rest once."""
        interval, start, end = WEEKLY_REST_INTERVAL_MIN * 60, self.weeks[p], self.weeks.after(p, 2)

        def late(ref, until, previous):
            return ((until - ref) > interval and (until - ref) // 60 <= POSTPONED_WEEKLY_REST_INTERVAL_MIN
                    and (previous is None or _is_regular_weekly(previous)) and _overlap(ref, until, start, end))

        states: set = {None}                     # the previous weekly rest, None before the first
        for k in self._near(p):
            following = set()
            for option in self._options(k):
                for previous in states:
                    for run in option:
                        if previous is None and run.open_start:
                            previous = run
                            continue
                        if late(self.t0 if previous is None else previous.end, run.start, previous):
                            return True
                        previous = run
                    following.add(previous)
            states = following
        return any(late(self.t0 if previous is None else previous.end, self.t1, previous) for previous in states)

    def outcome(self, raw, need_derogation=True):
        """``(outcome, why)`` of the best combination of cuts for a two-week ``raw``.

        ``cleared``: some combination meets the rule in the pair of weeks of
        ``raw``; ``derogation``: some combination fails there only where a
        derogation may apply (``why`` names it, two reduced rests first, as
        :func:`_weekly_rest` does); ``kept``: every combination fails there.
        Only the same pair of weeks counts: a neighbouring pair that fails has
        a finding of its own, judged on its own cuts. ``need_derogation``
        False: the caller has a derogation already, so only ``cleared`` matters.
        """
        p = self.weeks.index(raw.start)
        lo, hi = self.weeks[max(p - 1, 0)], self.weeks.after(p, 3)
        window = [k for k, run in enumerate(self.runs)
                  if run.start < hi and run.end > lo and len(self._options(k)) > 1]
        # The cuts that can change the pair through art. 8(9) (see _chain_start).
        chain_lo = self.weeks[self._chain_start(p)]
        chain = [k for k, run in enumerate(self.runs)
                 if run.start < raw.end and run.end > chain_lo and len(self._options(k)) > 1]
        near = [k for k in self._near(p) if len(self._options(k)) > 1] if need_derogation else []
        every = set(window) | set(chain) | set(near)
        if not every:
            return _SPLIT_KEPT, ""
        pair = [k for k, w in enumerate(self.weeks) if raw.start <= w < raw.end]

        def in_pair(option):
            return [w for w in option if set(w.touched) & set(pair)]

        # An upper bound: the most weekly rests, and whether a regular one, any
        # cut could bring into the pair of weeks. Without two rests and a
        # regular one no cut meets the rule; only a derogation could still
        # apply: two reduced rests (goods, two rests needed) or the twelve days
        # (art. 8(6a), whatever the count).
        most = sum(len(in_pair(base)) for k, base in enumerate(self.base) if k not in every)
        most += sum(max(len(in_pair(option)) for option in self._options(k)) for k in every)
        regular = any(_is_regular_weekly(w) for k, base in enumerate(self.base) for w in in_pair(base)) or any(
            _is_regular_weekly(w) for k in every for option in self._options(k) for w in in_pair(option))
        clearable = most >= WEEKLY_RESTS_PER_TWO_WEEKS and regular
        derogable = need_derogation and (self.transport != TRANSPORT_GOODS or most >= WEEKLY_RESTS_PER_TWO_WEEKS)
        if not clearable and not derogable:
            return _SPLIT_KEPT, ""
        if prod(len(self._options(k)) for k in window) > _SPLIT_LIMIT:
            return _SPLIT_CLEARED, ""            # too many to try: left undecided
        if clearable and chain and self._search(chain, p):
            return _SPLIT_CLEARED, ""
        if not need_derogation:
            return _SPLIT_KEPT, ""
        if (self.transport != TRANSPORT_PASSENGER and most >= WEEKLY_RESTS_PER_TWO_WEEKS
                # First the pair alone (the derogation read as open to every earlier pair), then the
                # pairs just before it: the second is the stricter, so it is tried only if the first holds.
                and self._search(sorted(set(chain) | set(near)), p, two_reduced=True, reach=0)
                and self._search(sorted(set(chain) | set(near) | {k for k in self._near(p, _RELIEF_REACH)
                                                          if len(self._options(k)) > 1}), p,
                                 two_reduced=True)):
            return _SPLIT_DEROGATION, _WHY_TWO_REDUCED
        if self.transport != TRANSPORT_GOODS and self._twelve_days_possible(p):
            return _SPLIT_DEROGATION, _WHY_TWELVE_DAYS
        return _SPLIT_KEPT, ""

#: Readings of the unrecorded periods tried between two recorded weekly rests,
#: and in all for one analysis, beyond which a reduced-rest finding is left
#: undecided (see _DailySplitReading).
_DAILY_SPLIT_LIMIT = 2000
_DAILY_SPLIT_BUDGET = 20000


class _DailySplitReading:
    """Art. 8(4): a third reading of the unrecorded periods, for the reduced daily rests only.

    The two readings read every unrecorded period alike, all as rest or all as
    not rest. A reading that reads one period as rest and another as not rest,
    or puts a short activity inside one, can fall on other daily rests: a long
    rest joined to the one before it is a weekly rest and resets the count,
    and a rest of 3 h or more inside the 24 hours before a rest of 9 h makes
    that one a regular rest (art. 8(2)). A count finding stays an infringement
    only if every such reading still counts a fourth reduced rest at that rest.

    Only the time that can change the count at that rest is read again: from the
    last weekly rest before it that no reading can undo (see :meth:`_find_anchors`;
    one of 45 h or more is read as rest whole, whatever unrecorded time it holds, which
    can leave a clearing reading untried, never a false one) to a day after it.
    Each other unrecorded period in it is read as rest, as not rest, or with one
    activity of one minute inside it (or one activity from one end to a point), at the
    points where a rest reaches 3 h, 9 h, 11 h or 24 h with its neighbours. Too many
    combinations: the finding is left undecided (read as not an infringement).
    """

    _THRESHOLDS = (SPLIT_REST_FIRST_MIN * 60, REDUCED_DAILY_REST_MIN * 60,
                   REGULAR_DAILY_REST_MIN * 60, REDUCED_WEEKLY_REST_MIN * 60)

    def __init__(self, timeline, transport=None):
        self.timeline, self.transport = timeline, transport
        self.t0, self.t1 = timeline.start, timeline.end
        self._anchors = None                    # found when the first finding asks
        self._cleared: dict[tuple, bool] = {}
        self.undecided: set[tuple] = set()      # findings with too many readings to try
        self._budget = _DAILY_SPLIT_BUDGET

    def _find_anchors(self):
        """The rests of 24 h or more of the favourable reading that no reading can undo.

        A recorded one is a weekly rest in every reading. One that holds unrecorded time
        counts only from 45 h on, and is read as rest whole (:meth:`_pinned`): a regular
        weekly rest is long enough that no cut of its unrecorded time is likely to
        help, and a reset is what helps the driver most. A reduced one, joined from
        unrecorded time, is read again like any other rest.
        """
        segments, _, bridges = _interpret(self.timeline, favourable=True)
        unknown = [(s, e) for s, e, k in self.timeline.segments if k == UNKNOWN]
        starts = [s for s, _ in unknown]

        def touches(a, b):
            for k in range(max(bisect_right(starts, a) - 1, 0), len(unknown)):
                if unknown[k][0] >= b:
                    break
                if unknown[k][1] > a:
                    return True
            return False

        self._anchors = [(r.start, r.end) for r in _rest_runs(segments, bridges, self.t0, self.t1)
                         if r.length >= REDUCED_WEEKLY_REST_MIN * 60
                         and (r.length >= REGULAR_WEEKLY_REST_MIN * 60 or not touches(r.start, r.end))]
        self._anchor_starts = [s for s, _ in self._anchors]
        self._anchor_ends = [e for _, e in self._anchors]

    def _pinned(self, start, end):
        """Whether the block ``start`` to ``end`` lies in a weekly rest of the favourable reading."""
        i = bisect_right(self._anchor_starts, start) - 1
        return i >= 0 and end <= self._anchor_ends[i]

    def _options(self, segs, k, small):
        """The ways to read unrecorded segment ``k`` of ``segs``: lists of segments."""
        start, end, _ = segs[k]
        if self._pinned(start, end):
            return [[(start, end, REST)]]
        length = end - start
        before = segs[k - 1][1] - segs[k - 1][0] if k > 0 and segs[k - 1][2] == REST else 0
        after = segs[k + 1][1] - segs[k + 1][0] if k + 1 < len(segs) and segs[k + 1][2] == REST else 0
        gap = _SPLIT_GAP
        options = [[(start, end, REST)], [(start, end, WORK)]]
        left, right = set(), set()              # rest kept at the start / at the end of the block
        for t in self._THRESHOLDS:
            for slack in (0, -gap):
                left.add(t - before + slack)
                right.add(t - after + slack)
        if not small:
            hours = list(range(_HOUR, length, _HOUR))
            step = max(1, len(hours) // 10)
            left.update(hours[::step])
            right.update(hours[::step])
        left = sorted(c for c in left if 0 < c < length)
        right = sorted(c for c in right if 0 < c < length)
        if small:
            left, right = left[:2], right[:2]   # the 3 h points
        for c in left:                          # rest, one minute of activity, rest
            if c + gap < length:
                options.append([(start, start + c, REST), (start + c, start + c + gap, WORK),
                                (start + c + gap, end, REST)])
        for c in right:
            if c + gap < length:
                options.append([(start, end - c - gap, REST), (end - c - gap, end - c, WORK),
                                (end - c, end, REST)])
        for c in left:                          # rest, then activity to the end
            options.append([(start, start + c, REST), (start + c, end, WORK)])
        for c in right:                         # activity, then rest to the end
            options.append([(start, end - c, WORK), (end - c, end, REST)])
        return options

    def stretch(self, raw):
        """The time that can change the count at ``raw``: ``(start, end)``."""
        if self._anchors is None:
            self._find_anchors()
        i = bisect_right(self._anchor_ends, raw.start)
        return (self._anchors[i - 1][0] if i else self.t0), min(raw.end + _DAY, self.t1)

    def cleared(self, raw):
        """Whether some reading of the unrecorded periods in the :meth:`stretch` of ``raw``
        counts no fourth reduced rest there (or has too many readings to try)."""
        key = self.stretch(raw) + (raw.start, raw.end)
        if key not in self._cleared:
            self._cleared[key] = self._read_again(raw, *key[:2], key)
        return self._cleared[key]

    def _read_again(self, raw, lo, hi, key):
        segs = [(max(s, lo), min(e, hi), k) for s, e, k in self.timeline.segments if s < hi and e > lo]
        blocks = [k for k, (_, _, kind) in enumerate(segs) if kind == UNKNOWN]
        if not blocks:
            return False
        for small in (False, True):
            options = [self._options(segs, k, small) for k in blocks]
            if prod(len(o) for o in options) <= _DAILY_SPLIT_LIMIT:
                break
        else:
            self.undecided.add(key)
            return True                         # too many to try: left undecided
        if prod(len(o) for o in options) > self._budget:
            self.undecided.add(key)
            return True
        self._budget -= prod(len(o) for o in options)
        for combo in product(*options):
            merged, previous = [], 0
            for k, pieces in zip(blocks, combo, strict=True):
                merged += segs[previous:k] + pieces
                previous = k + 1
            merged = _merge(merged + segs[previous:])
            sub = self.timeline._replace(start=lo, end=hi, segments=tuple(merged))
            segments, _, bridges = _interpret(sub, favourable=True)
            found, _, _ = _daily(_rest_runs(segments, bridges, lo, hi), lo, hi, None, self.transport,
                                 _Team(self.timeline.crew, self.timeline.manual, _DriveIndex(segments)))
            if not any(f.rule == RULE_REDUCED_REST_COUNT and not f.why and _periods_meet(raw, f) for f in found):
                return True
        return False


def _evaluate(timeline, favourable, transport=None, zone=_UTC):
    """Every rule failure of one reading, and how many units each rule judged."""
    segments, drive_segments, bridges = _interpret(timeline, favourable)
    t0, t1 = timeline.start, timeline.end
    runs = _rest_runs(segments, bridges, t0, t1)
    drive = _DriveIndex(drive_segments)
    found: list[_Raw] = []
    assessed: dict[str, int] = {}
    compensation, counts, made_up = _rest_compensation(runs, t0, t1, transport, zone)
    found.extend(compensation)
    assessed.update(counts)
    weekly_runs = [run for k, run in enumerate(runs) if k not in made_up]
    for part, counts in (
            _breaks_rule(segments, transport, timeline.co_driver),
            _weekly_driving(t0, t1, drive, zone),
            _weekly_rest(weekly_runs, t0, t1, transport, zone=zone)):
        found.extend(part)
        assessed.update(counts)
    daily_found, periods, counts = _daily(runs, t0, t1, drive, transport,
                                          _Team(timeline.crew, timeline.manual, drive))
    found.extend(daily_found)
    assessed.update(counts)
    part, counts = _daily_driving(periods, drive, zone)
    found.extend(part)
    assessed.update(counts)
    return found, assessed


# ── The two readings combined ────────────────────────────────────────────────
_WHY_UNRECORDED = (
    "Reached only when the unrecorded periods (card not inserted, missing days) are read as not "
    "rest; the record cannot tell, so no infringement is claimed.")
_WHY_FAVOURABLE_ONLY = (
    "Reached only when the unrecorded periods are read as rest; read as not rest, the periods line "
    "up differently and this result is not reproduced, so it is left undecided.")
_WHY_CREW = (
    "The card does not show whether there was a second driver for the whole of this daily driving "
    "period: crew (multi-manning) status was recorded for part of it only, or part of it was entered "
    "by hand without the card. With a second driver (optional in the first hour, art. 4(o)) a daily "
    "rest of 9 h within 30 h is enough (art. 8(5)).")
_WHY_CREW_BREAK = (
    "A multi-manned driver may take the break, or a part of a split break, in the vehicle driven by "
    "the other driver, if not assisting (art. 7). The card shows availability in the co-driver slot "
    "that may be that break; it does not record whether the driver was assisting.")
_WHY_CREW_COUNT = (
    "At least one of the rests counted here is a reduced daily rest on one reading of the card only: "
    "the card does not show whether there was a second driver, which decides between the 24-hour "
    "window (art. 8(2)) and the 30 hours (art. 8(5)), or the rest runs past the 30th hour. So no "
    "infringement is claimed.")
_WHY_OUT_OF_SCOPE = (
    "Out-of-scope (OUT) driving recorded in this period is not driving time; whether it was other "
    "work (art. 6(5), 9(3)) or free time is not recorded, so no infringement is claimed.")
_WHY_CROSSING = (
    "A ferry/train crossing was recorded here; a rest taken on board may be interrupted at most twice, "
    "for 1 h in total (art. 9(1)), and the conditions (sleeper cabin) are not recorded.")
_WHY_PASSENGER_BREAK = (
    "In an occasional passenger service the 45 min break may be split into two breaks of at least "
    "15 min each, 45 min in total, in either order (art. 7 third paragraph, added by Regulation (EU) "
    "2024/1258, from 22 May 2024); the card does not record the kind of service.")
_WHY_PASSENGER_DAILY_REST = (
    "In a single occasional passenger service of at least six 24-hour periods the daily rest may be "
    "taken once (twice in a service of at least eight) within 25 hours when the day's driving is at most "
    "7 h (art. 8(2a), added by Regulation (EU) 2024/1258, from 22 May 2024); the card does not record the "
    "kind of service or its length.")
_WHY_TWO_REDUCED = (
    "In international transport of goods two consecutive reduced weekly rests may be taken outside "
    "the Member State of establishment, with four weekly rests, two of them regular, in any four "
    "consecutive weeks (art. 8(6) third subparagraph); the card does not record that context.")
_WHY_SPLIT_REST = (
    "Reached when the unrecorded periods (card not inserted, missing days) are read all as rest or all as "
    "not rest; read as two weekly rests with a short activity between them, they can meet the rule "
    "(art. 8(6), 8(9)). The record cannot tell, so no infringement is claimed.")
_WHY_SPLIT_DAILY_REST = (
    "Reached when the unrecorded periods (card not inserted, missing days) are read all as rest or all as "
    "not rest; read with a short activity inside an unrecorded period, the daily rests fall differently and "
    "no more than three reduced daily rests are counted between two weekly rests (art. 8(4)). The record "
    "cannot tell, so no infringement is claimed.")
_WHY_TWELVE_DAYS = (
    "In a single occasional passenger service the weekly rest may be postponed for up to twelve "
    "24-hour periods after a regular weekly rest (art. 8(6a), as amended by Regulation (EU) 2024/1258); "
    "the card does not record the kind of service.")

_WHY_PLACE_BOUNDARY = (
    "Where this daily working period starts or ends is not certain: there is unrecorded time or an edge of the data next to it, work entered by hand without the card, or more than 24 hours with no 9-hour break.")
_WHY_PLACE_ENTRY_ELSEWHERE = (
    "A country is on the card at another time of this period, or one assumed by the tachograph: it may be the one that was due.")
_WHY_PLACE_BUFFER = (
    "The card keeps only a limited number of places, the newest replacing the oldest: it may no longer hold those of these periods.")
_WHY_PLACE_UNREADABLE = (
    "The file is cut short, or holds a place record that cannot be read, which may be the one of this period.")
_WHY_PLACE_SMART = (
    "From 15 June 2019 a smart tachograph may record the position by itself, and then the driver need not enter the country; this card does not show which tachograph was used.")
_WHY_PLACE_NO_DRIVING = (
    "No driving is recorded with the card in this period, so the card does not show that a tachograph was in use.")
_WHY_PLACE_OUT = (
    "Out-of-scope (OUT) driving was recorded in this period; the obligation may not apply.")
_WHY_PLACE_CROSSING = (
    "A ferry/train crossing was recorded next to the start or end of this daily working period: where the work started or ended, and so which country was due, is not certain.")
_WHY_PLACE_OVERWRITTEN = (
    "A smart tachograph keeps the country entered at a card withdrawal only provisionally: the next end of a work day may have replaced it.")

#: The causes of :mod:`core.analysis.daily_places` -> English text.
_PLACE_WHY = {
    daily_places.DOUBT_BOUNDARY: _WHY_PLACE_BOUNDARY,
    daily_places.DOUBT_ENTRY_ELSEWHERE: _WHY_PLACE_ENTRY_ELSEWHERE,
    daily_places.DOUBT_BUFFER: _WHY_PLACE_BUFFER,
    daily_places.DOUBT_UNREADABLE: _WHY_PLACE_UNREADABLE,
    daily_places.DOUBT_SMART: _WHY_PLACE_SMART,
    daily_places.DOUBT_NO_DRIVING: _WHY_PLACE_NO_DRIVING,
    daily_places.DOUBT_OUT: _WHY_PLACE_OUT,
    daily_places.DOUBT_OVERWRITTEN: _WHY_PLACE_OVERWRITTEN,
    daily_places.DOUBT_CROSSING: _WHY_PLACE_CROSSING,
}

#: Cause codes of an indeterminate finding, in its ``reasons`` field: stable
#: names for the causes its English ``explanation`` gives, so a user interface
#: can show them in its own language.
REASON_UNRECORDED = "unrecorded"
REASON_FAVOURABLE_ONLY = "favourable_only"
REASON_CREW = "crew"
REASON_CREW_BREAK = "crew_break"
REASON_CREW_COUNT = "crew_count"
REASON_OUT_OF_SCOPE = "out_of_scope"
REASON_CROSSING = "crossing"
REASON_PASSENGER_BREAK = "passenger_break"
REASON_PASSENGER_DAILY_REST = "passenger_daily_rest"
REASON_TWO_REDUCED = "two_reduced"
REASON_TWELVE_DAYS = "twelve_days"
REASON_SPLIT_REST = "unrecorded_split"
REASON_SPLIT_DAILY_REST = "unrecorded_split_daily"
REASON_PLACE_BOUNDARY = "place_boundary"
REASON_PLACE_ENTRY_ELSEWHERE = "place_entry_elsewhere"
REASON_PLACE_BUFFER = "place_buffer"
REASON_PLACE_UNREADABLE = "place_unreadable"
REASON_PLACE_SMART = "place_smart"
REASON_PLACE_NO_DRIVING = "place_no_driving"
REASON_PLACE_OUT = "place_out_of_scope"
REASON_PLACE_OVERWRITTEN = "place_overwritten"
REASON_PLACE_CROSSING = "place_crossing"

#: ``cause code -> English text`` the explanation carries for it.
REASONS = {
    REASON_UNRECORDED: _WHY_UNRECORDED,
    REASON_FAVOURABLE_ONLY: _WHY_FAVOURABLE_ONLY,
    REASON_CREW: _WHY_CREW,
    REASON_CREW_BREAK: _WHY_CREW_BREAK,
    REASON_CREW_COUNT: _WHY_CREW_COUNT,
    REASON_OUT_OF_SCOPE: _WHY_OUT_OF_SCOPE,
    REASON_CROSSING: _WHY_CROSSING,
    REASON_PASSENGER_BREAK: _WHY_PASSENGER_BREAK,
    REASON_PASSENGER_DAILY_REST: _WHY_PASSENGER_DAILY_REST,
    REASON_TWO_REDUCED: _WHY_TWO_REDUCED,
    REASON_TWELVE_DAYS: _WHY_TWELVE_DAYS,
    REASON_SPLIT_REST: _WHY_SPLIT_REST,
    REASON_SPLIT_DAILY_REST: _WHY_SPLIT_DAILY_REST,
    REASON_PLACE_BOUNDARY: _WHY_PLACE_BOUNDARY,
    REASON_PLACE_ENTRY_ELSEWHERE: _WHY_PLACE_ENTRY_ELSEWHERE,
    REASON_PLACE_BUFFER: _WHY_PLACE_BUFFER,
    REASON_PLACE_UNREADABLE: _WHY_PLACE_UNREADABLE,
    REASON_PLACE_SMART: _WHY_PLACE_SMART,
    REASON_PLACE_NO_DRIVING: _WHY_PLACE_NO_DRIVING,
    REASON_PLACE_OUT: _WHY_PLACE_OUT,
    REASON_PLACE_OVERWRITTEN: _WHY_PLACE_OVERWRITTEN,
    REASON_PLACE_CROSSING: _WHY_PLACE_CROSSING,
}


def _reason_codes(why):
    """The cause codes of ``why`` (one cause text, or several joined), in their order there."""
    found = [(why.find(text), code) for code, text in REASONS.items() if text in why]
    return [code for _, code in sorted(found)]


def _why_uncertain(raw, timeline, default):
    """Why one reading alone produced ``raw``: the record's gaps, OUT driving, crossings.

    A derogation ``raw`` carries comes after them: the gaps still decide
    whether the reading that produced ``raw`` is the true one.
    """
    reasons = []
    if any(_overlap(s, e, raw.start, raw.end) for s, e, k in timeline.segments if k == UNKNOWN):
        reasons.append(default)
    if any(_overlap(s, e, raw.start, raw.end) for s, e, _ in timeline.out_of_scope):
        reasons.append(_WHY_OUT_OF_SCOPE)
    if any(_overlap(s - _HOUR, e + _HOUR, raw.start, raw.end) for s, e in timeline.crossings):
        reasons.append(_WHY_CROSSING)
    if raw.why:
        return " ".join(reasons + [raw.why])
    return " ".join(reasons) or default


#: The rules whose finding spans whole weeks: its ``start`` and ``end`` are week boundaries.
_WEEK_RULES = frozenset({RULE_WEEKLY_DRIVING, RULE_FORTNIGHTLY_DRIVING, RULE_WEEKLY_REST_TWO_WEEKS})


def _finding(raw, status, why, timeline, window=None, zone=_UTC):
    """``window``: the (start, end) to count the unrecorded minutes in, if not the finding's own.
    ``zone``: when it is not UTC, a finding of a :data:`_WEEK_RULES` rule also gives its week
    boundaries as ``local_start`` / ``local_end`` (Monday 00:00 in the zone, with the offset)."""
    article, title = (raw.article, raw.title) if raw.article else RULES[raw.rule]
    lo, hi = window or (raw.start, raw.end)
    unknown_s = sum(_overlap(s, e, lo, hi) for s, e, k in timeline.segments if k == UNKNOWN)
    explanation = raw.detail if not why else f"{raw.detail} {why}"
    local = {}
    if not zone.is_utc and raw.rule in _WEEK_RULES:
        local = {"local_start": zone.local_iso(raw.start), "local_end": zone.local_iso(raw.end)}
    return {
        "rule": raw.rule,
        "article": article,
        "title": title,
        "status": status,
        "start": iso_utc(raw.start),
        "end": iso_utc(raw.end),
        "measured": raw.measured,
        "limit": raw.limit,
        "unit": raw.unit,
        **local,
        "unrecorded_min": unknown_s // 60,
        "explanation": f"{explanation} {FINDING_NOTICE}",
        "reasons": _reason_codes(why),
        "indicative": True,
    }


def _combine(timeline, favourable, unfavourable, split=None, daily_split=None, zone=_UTC, within=None):
    """One finding per failure; ``split`` is the third reading of the two-week rule,
    ``daily_split`` that of the reduced daily rests. ``within``: keep only the failures
    that reach this ``(start, end)``."""
    matched: set[int] = set()
    combined: list[tuple[_Raw, str, str]] = []
    for raw in favourable:
        hits = [k for k, other in enumerate(unfavourable)
                if other.rule == raw.rule and _periods_meet(raw, other)]
        matched.update(hits)
        derogation = raw.why or next((unfavourable[k].why for k in hits if unfavourable[k].why), "")
        outcome, split_why = _SPLIT_KEPT, ""
        if hits and split is not None and raw.rule == RULE_WEEKLY_REST_TWO_WEEKS:
            outcome, split_why = split.outcome(raw, need_derogation=not derogation)
        if outcome == _SPLIT_CLEARED:
            combined.append((raw, STATUS_INDETERMINATE, " ".join(filter(None, (_WHY_SPLIT_REST, derogation)))))
        elif outcome == _SPLIT_DEROGATION and not derogation:
            combined.append((raw, STATUS_INDETERMINATE, f"{_WHY_SPLIT_REST} {split_why}"))
        elif hits and derogation:
            combined.append((raw, STATUS_INDETERMINATE, derogation))
        elif hits and daily_split is not None and raw.rule == RULE_REDUCED_REST_COUNT and daily_split.cleared(raw):
            combined.append((raw, STATUS_INDETERMINATE, _WHY_SPLIT_DAILY_REST))
        elif hits:
            combined.append((raw, STATUS_INFRINGEMENT, ""))
        else:
            combined.append((raw, STATUS_INDETERMINATE, _why_uncertain(raw, timeline, _WHY_FAVOURABLE_ONLY)))
    for k, raw in enumerate(unfavourable):
        if k not in matched:
            combined.append((raw, STATUS_INDETERMINATE, _why_uncertain(raw, timeline, _WHY_UNRECORDED)))
    out = []
    for raw, status, why in combined:
        if within is not None and not (raw.start < within[1] and raw.end > within[0]):
            continue
        # What decides a reduced daily rest count is the unrecorded time between the
        # weekly rests around it, not the (usually recorded) rest itself.
        window = daily_split.stretch(raw) if why == _WHY_SPLIT_DAILY_REST and daily_split is not None else None
        out.append(_finding(raw, status, why, timeline, window, zone))
    order = list(RULES)
    out.sort(key=lambda f: (f["start"], order.index(f["rule"]), f["end"]))
    return out


_PLACE_DETAIL = {
    daily_places.SIDE_START: (RULE_PLACE_START, "No country entered for the start of the daily working period."),
    daily_places.SIDE_END: (RULE_PLACE_END, "No country entered for the end of the daily working period."),
}


#: One result for all the periods the place buffer no longer reaches.
_PLACE_OLD_DETAIL = {
    daily_places.SIDE_START: "No country on the card for the start of these daily working periods.",
    daily_places.SIDE_END: "No country on the card for the end of these daily working periods.",
}


def _place_findings(timeline, downloads):
    """The findings of art. 34(7) Reg. 165/2014, and the periods judged."""
    missing, judged = daily_places.judge(
        timeline.segments, timeline.manual, timeline.out_of_scope, downloads,
        drive=DRIVE, work=WORK, available=AVAILABLE, unknown=UNKNOWN, rest=REST,
        bridges=_crossing_interruptions(list(timeline.segments), timeline.crossings),
        crossings=timeline.crossings)
    findings = []
    for item in missing:
        rule, detail = _PLACE_DETAIL[item.side]
        why = " ".join(_PLACE_WHY[code] for code in item.doubts)
        status = STATUS_INDETERMINATE if why else STATUS_INFRINGEMENT
        if daily_places.DOUBT_BUFFER in item.doubts:
            raw = _Raw(rule, item.start, item.end, item.periods, 0, "periods",
                       f"{_PLACE_OLD_DETAIL[item.side]} Daily working periods concerned: {item.periods}.")
        else:
            raw = _Raw(rule, item.start, item.end, 0, 1, "entries", detail)
        findings.append(_finding(raw, status, why, timeline, item.window))
    return findings, judged


#: What the report says about the periods of ``report["card_gaps"]``.
CARD_GAP_NOTE = (
    "Periods with the card out and no manual entry (art. 34(3) of Regulation (EU) No "
    "165/2014): data of the card, not an infringement. They are not counted among the "
    "results; the card does not show what the driver did, so the gap is not proof of "
    "rest or a break. Its unrecorded time is read as rest in the favourable reading, "
    "so it can turn an infringement into To be checked.")


def _card_gaps(timeline):
    """The information of art. 34(3) Reg. 165/2014: ``report["card_gaps"]``.

    Not findings: every item is a fact the card shows (``kind`` ``"gap"``).
    ``count`` is the number of periods, ``examined`` the number of gaps looked at
    (those with no manual entry left included), ``uncovered_min`` the total of
    the minutes no manual entry covers.
    """
    gaps, examined = card_gaps.examine(timeline.card_states, timeline.long_gaps)
    items = [{
        "kind": CARD_GAP_KIND,
        "article": CARD_GAP_ARTICLE,
        "start": iso_utc(gap.start),
        "end": iso_utc(gap.end),
        "card_out_min": (gap.end - gap.start) // 60,
        "uncovered_min": gap.unknown // 60,
        "coverage": gap.coverage,
    } for gap in gaps]
    return {
        "kind": CARD_GAP_KIND,
        "article": CARD_GAP_ARTICLE,
        "note": CARD_GAP_NOTE,
        "examined": examined,
        "count": len(items),
        "uncovered_min": sum(item["uncovered_min"] for item in items),
        "items": items,
    }


# ── Public API ───────────────────────────────────────────────────────────────
def _report(status, message, **extra):
    report = {
        "regulation": REGULATION,
        "status": status,
        "message": message,
        "disclaimer": DISCLAIMER,
        "not_modelled": list(NOT_MODELLED),
    }
    report.update(extra)
    return report


def analyse_days(days, conditions=None, *, generation=None, transport=None, week_timezone="UTC",
                 places=None) -> dict:
    """Analyse one driver's day records (``results["activities"]`` of a card).

    ``conditions`` are the card's SpecificConditions records
    (``results["specific_conditions"]``: out of scope, ferry/train) and
    ``generation`` the card's generation (G1 records a crossing as one time).
    ``transport`` is ``"goods"``, ``"passenger"`` or ``None`` (unknown): it
    rules out the derogations of the other sector. ``week_timezone`` is ``"UTC"``
    (the time the tachograph records) or an IANA time zone name (``"Europe/Rome"``):
    the weeks of art. 4(i) run from Monday 00:00 to Monday 00:00 in it, and
    nothing else changes (instants stay UTC). An unknown name raises ``ValueError``.

    ``summary["by_rule"][rule]["assessed"]`` counts what the favourable reading
    judged: driving stretches (art. 7), daily driving periods, weeks holding a
    daily driving period (extensions), fully covered weeks / pairs of weeks,
    24-hour rest windows, reduced daily rests found, and weekly-rest intervals.

    ``places`` is the :func:`core.analysis.daily_places.evidence` of each
    download of the driver; without it art. 34(7) of Regulation (EU) No
    165/2014 is not judged and its rules are not listed.

    A run of more than :data:`LONG_GAP_DAYS` days with no record splits the
    analysis: the report then has ``not_analysed``, one ``{"start", "end",
    "reason", "explanation"}`` per stretch left out.
    """
    if transport not in (None, TRANSPORT_GOODS, TRANSPORT_PASSENGER):
        raise ValueError(f"transport must be None, {TRANSPORT_GOODS!r} or {TRANSPORT_PASSENGER!r}")
    zone = _Zone(week_timezone)
    timeline = build_timeline(days, conditions, generation)
    if timeline is None:
        return _report("no_data", "No dated activity record to analyse.", findings=[], summary={
            "infringements": 0, "indeterminate": 0, "by_rule": {}}, week_timezone=zone.name)
    findings: list[dict] = []
    assessed: dict[str, int] = {}
    for part, recorded in _parts(timeline):
        favourable, counts = _evaluate(part, favourable=True, transport=transport, zone=zone)
        unfavourable, _ = _evaluate(part, favourable=False, transport=transport, zone=zone)
        findings += _combine(part, favourable, unfavourable, _SplitReading(part, transport, zone),
                             _DailySplitReading(part, transport), zone, within=recorded)
        for rule, count in counts.items():
            assessed[rule] = assessed.get(rule, 0) + count
    downloads = [d for d in places or () if d]
    if downloads:
        found, judged = _place_findings(timeline, downloads)
        findings += found
        order = list(RULES)
        findings.sort(key=lambda f: (f["start"], order.index(f["rule"]), f["end"]))
        assessed.update(dict.fromkeys(PLACE_RULES, judged))
    by_rule = {}
    for rule, (article, title) in RULES.items():
        if rule in PLACE_RULES and not downloads:
            continue
        by_rule[rule] = {
            "article": article,
            "title": title,
            "assessed": assessed.get(rule, 0),
            "infringement": sum(1 for f in findings if f["rule"] == rule and f["status"] == STATUS_INFRINGEMENT),
            "indeterminate": sum(1 for f in findings if f["rule"] == rule and f["status"] == STATUS_INDETERMINATE),
        }
    unknown_min = sum(e - s for s, e, k in timeline.segments if k == UNKNOWN) // 60
    summary = {
        "infringements": sum(1 for f in findings if f["status"] == STATUS_INFRINGEMENT),
        "indeterminate": sum(1 for f in findings if f["status"] == STATUS_INDETERMINATE),
        "by_rule": by_rule,
    }
    gaps = {"not_analysed": _not_analysed(timeline)} if timeline.long_gaps else {}
    return _report(
        "analysed", "Driver card activity analysed as one driver's continuous UTC timeline.", **gaps,
        period={"start": iso_utc(timeline.start), "end": iso_utc(timeline.end),
                "days_recorded": timeline.days, "days_missing": timeline.missing_days,
                "unrecorded_min": unknown_min,
                "out_of_scope_min": sum(e - s for s, e in _merge_intervals(
                    (s, e) for s, e, _ in timeline.out_of_scope)) // 60,
                "crossings": len(timeline.crossings)},
        transport=transport, summary=summary, findings=findings, card_gaps=_card_gaps(timeline),
        week_timezone=zone.name)


def analyse_result(result, *, transport=None, week_timezone="UTC") -> dict:
    """Analyse a parsed download (the dict :class:`app.engine.TachoParser` returns).

    Vehicle-unit downloads are not analysed (status ``not_applicable``): their
    activity is recorded per vehicle and card slot, and a slot can hold several
    drivers' cards in turn, so it is not one driver's timeline. ``week_timezone``: see
    :func:`analyse_days`.
    """
    zone = _Zone(week_timezone)
    meta = (result or {}).get("metadata") or {}
    if meta.get("is_vu"):
        return _report(
            "not_applicable",
            "Vehicle-unit download: activity is recorded per vehicle and card slot, not per driver, "
            "so no driving/rest-time analysis is made. Analyse the driver card download instead.",
            findings=[], summary={"infringements": 0, "indeterminate": 0, "by_rule": {}},
            week_timezone=zone.name)
    return analyse_days((result or {}).get("activities") or [],
                        (result or {}).get("specific_conditions") or [],
                        generation=meta.get("generation"), transport=transport, week_timezone=zone.name,
                        places=[daily_places.evidence(result)])


def format_report(report) -> list[str]:
    """Plain-text lines for a report from :func:`analyse_result`."""
    lines = ["=" * 60, "DRIVING AND REST TIMES - " + REGULATION.upper(), "=" * 60, report["disclaimer"]]
    if report["status"] != "analysed":
        lines += ["", report["message"], "=" * 60]
        return lines
    period = report["period"]
    summary = report["summary"]
    lines += [
        "",
        f"Period (UTC): {period['start']} to {period['end']} "
        f"({period['days_recorded']} days recorded, {period['days_missing']} missing, "
        f"{format_minutes(period['unrecorded_min'])} unrecorded, "
        f"{format_minutes(period.get('out_of_scope_min', 0))} out of scope, "
        f"{period.get('crossings', 0)} ferry/train crossing(s))",
        *(f"Not analysed (UTC): {gap['start']} to {gap['end']}. {gap['explanation']}"
          for gap in report.get("not_analysed", ())),
        f"Transport: {report.get('transport') or 'not stated (goods and passenger derogations both possible)'}",
        f"Weeks: Monday 00:00 to Sunday 24:00, time zone {report.get('week_timezone', 'UTC')}",
        f"Infringements: {summary['infringements']}   Indeterminate: {summary['indeterminate']}",
        "",
        f"{'Rule':<56}{'Assessed':>9}{'Infr.':>7}{'Indet.':>8}",
    ]
    for item in summary["by_rule"].values():
        name = f"{item['article']} {item['title']}"
        lines.append(f"{name:<56}{item['assessed']:>9}{item['infringement']:>7}{item['indeterminate']:>8}")
    if report["findings"]:
        lines.append("")
    for finding in report["findings"]:
        start = finding.get("local_start", finding["start"])
        end = finding.get("local_end", finding["end"])
        lines.append(f"[{finding['status'].upper()}] {finding['article']} {start} -> {end}")
        lines.append(f"    {finding['explanation']}")
    gaps = report.get("card_gaps") or {}
    if gaps.get("count"):
        lines += ["", f"[INFORMATION] {gaps['article']}: {gaps['count']} period(s) with the card out and "
                      f"no manual entry, {format_minutes(gaps['uncovered_min'])} not entered, in total.",
                  f"    {gaps['note']}"]
        lines += [f"    {item['start']} -> {item['end']}: card out {format_minutes(item['card_out_min'])}, "
                  f"{format_minutes(item['uncovered_min'])} not entered" for item in gaps["items"]]
    lines += ["", "Not modelled:"]
    lines += [f"  - {item}" for item in report["not_modelled"]]
    lines.append("=" * 60)
    return lines
