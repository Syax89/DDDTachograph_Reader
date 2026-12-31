"""Time with the card out and no manual entry (Reg. (EU) No 165/2014 art. 34(3)).

When a driver is away from the vehicle and cannot use its tachograph, the
periods of other work, availability and break or rest are entered with the
manual entry facility when the card is next inserted (art. 34(3)(b); not the
driving, which the tachograph records). Art. 34 applies from 2 March 2015
(art. 48).

What the card proves is the **gap**, not an infringement. A driver card writes,
for the time between a withdrawal and the next insertion, one ActivityChangeInfo
word per change (Annex IC §2.1 of Implementing Regulation (EU) 2016/799; Annex IB,
Appendix 1 (data dictionary), §2.1 of Regulation (EC) No 1360/2002 for generation 1,
same bits): with ``p`` = 1
(card not inserted) the bit ``c`` is ``0`` = UNKNOWN, ``1`` = KNOWN (manually
entered). UNKNOWN is what no manual entry covers (Annex IC chapter 1, note 2 to
the definitions of continuous driving time and cumulative break); the cardholder
is allowed by the device to leave any part of the time between the last
withdrawal and the insertion undeclared (Annex IC requirement 61: what the
device permits, not a right under art. 34(3)(b)). So the card cannot show that
an entry was missed; whether it had to be made is a question of art. 34(3)(b)
that the card does not answer. So the time between a withdrawal and the
next insertion is

* **covered**: no UNKNOWN part is left; nothing is reported;
* **partly covered**: both KNOWN and UNKNOWN parts: the UNKNOWN part is reported;
* **not covered**: nothing KNOWN: the whole of it is reported.

What the driver did in an UNKNOWN part is not on the card: the gap is not proof
of rest or of a break, and there is no infringement of art. 34(3) to prove. The
gap itself is information, not a result: the analysis gives it apart
(``report["card_gaps"]``) and it is in no count of infringements or of results
to be checked. The unrecorded time is read like any UNKNOWN period of Regulation
(EC) No 561/2006: the favourable reading takes it as rest, so the gap can turn
an infringement into a result to be checked, never into an infringement. The
regulations give no tolerance for such a gap: none is made up. The authorisation for a
withdrawal (art. 34(1)) is not on the card; the withdrawal itself is.

The withdrawal record is written with ``c`` = 0, and an entry by hand can be
written over it (the record order of the card, as the parser reads it; not a rule
of the Regulation): each record is read by its own
``c``. Only a gap whose withdrawal **and** next insertion are both on the card is
listed: a card out since before the first record, or when the records end, is
not. Neither is a gap that reaches into a stretch left out of the analysis
because no day is recorded for too long
(``regulation_561.LONG_GAP_DAYS``). The country at the start and end of the
daily working period (art. 34(7)) is :mod:`core.analysis.daily_places`'s: this
module does not look at it. Vehicle-unit data and driving without a card are not
modelled.
"""
from __future__ import annotations

from typing import Iterable, NamedTuple

#: The card is inserted (``p`` = 0).
IN = "in"
#: Card out, ``c`` = 1: the time was entered by hand.
KNOWN = "known"
#: Card out, ``c`` = 0, or no day recorded after a withdrawal: nothing entered.
UNKNOWN = "unknown"
#: No state on record (a day's record that does not say at 00:00, or a day missing after an insertion).
NO_DATA = "no_data"

#: The coverage of a gap by manual entries.
COVERAGE_PARTIAL = "partial"
COVERAGE_NONE = "none"


class Gap(NamedTuple):
    """The time between one withdrawal and the next insertion, not fully entered by hand."""

    start: int
    end: int
    #: Seconds in it that no manual entry covers.
    unknown: int
    #: Seconds in it that were entered by hand.
    known: int

    @property
    def coverage(self):
        return COVERAGE_PARTIAL if self.known else COVERAGE_NONE


def merge(states: Iterable[tuple[int, int, str]]) -> tuple[tuple[int, int, str], ...]:
    """``states`` in order, adjacent items of one state joined."""
    out: list[tuple[int, int, str]] = []
    for start, end, state in states:
        if end <= start:
            continue
        if out and out[-1][2] == state and out[-1][1] == start:
            out[-1] = (out[-1][0], end, state)
        else:
            out.append((start, end, state))
    return tuple(out)


def examine(states, long_gaps=()):
    """``(gaps, examined)``: the gaps with something not entered, and how many gaps were looked at.

    ``states`` are the ``(start, end, state)`` of the card's timeline in order
    (:data:`IN`, :data:`KNOWN`, :data:`UNKNOWN`, :data:`NO_DATA`);
    ``long_gaps`` the ``(start, end)`` stretches no day is recorded for.
    """
    gaps: list[Gap] = []
    examined = 0
    run = None            # [start, end, unknown, known, preceded_by_an_insertion]
    previous = None
    for start, end, state in states:
        if state in (UNKNOWN, KNOWN):
            if run is None:
                run = [start, start, 0, 0, previous == IN]
            run[1] = end
            run[2 if state == UNKNOWN else 3] += end - start
        else:
            if run is not None and run[4] and state == IN:
                if not any(lo < run[1] and hi > run[0] for lo, hi in long_gaps):
                    examined += 1
                    if run[2]:
                        gaps.append(Gap(run[0], run[1], run[2], run[3]))
            run = None
        previous = state
    return gaps, examined
