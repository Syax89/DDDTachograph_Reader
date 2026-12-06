"""Art. 8(6) first subparagraph and 8(9): unrecorded time that could hold two weekly rests.

Reading every unrecorded period as rest is not always the reading most
favourable to the driver for the two-week rule: a long unrecorded period read
as one rest counts as one weekly rest, while the same time read as two rests
with a short activity between them counts as two, each possibly inside one
week. The split reading tries those cuts; a two-week failure stays an
infringement only if every cut still fails. All data here are invented.
"""
import random
import time
from collections import Counter
from itertools import product
from math import prod

import pytest

from core.analysis import regulation_561 as r561
from core.analysis.regulation_561 import (
    RULE_WEEKLY_REST_TWO_WEEKS, STATUS_INDETERMINATE, STATUS_INFRINGEMENT, analyse_days,
)
from tests.unit.test_regulation_561 import _fill, make_days

H, D = 60, 1440
TRANSPORTS = ("goods", "passenger", None)


def _pad(blocks, days):
    """Duty days after ``blocks`` up to ``days`` days from Monday 1 January 2024."""
    return blocks + _fill(days * D - sum(b[1] for b in blocks))


#: A recorded 25 h rest in week 1; 46 h unrecorded inside week 2.
CASE_A = _pad(_fill(2 * D + 18 * H) + [("REST", 25 * H)] + _fill(8 * D + 2 * H - 25 * H)
              + [("UNKNOWN", 46 * H)], 15)
#: As A, but the unrecorded 46 h cross into week 3, which is otherwise work.
CASE_A2 = _pad(_fill(2 * D + 18 * H) + [("REST", 25 * H)] + _fill(10 * D + 2 * H - 25 * H)
               + [("UNKNOWN", 46 * H)], 21)
#: 20 h rest, 30 h unrecorded, 25 h rest: one 75 h rest, or 45 h + 29 h.
CASE_C = _pad(_fill(9 * D) + [("REST", 20 * H), ("UNKNOWN", 30 * H), ("REST", 25 * H)], 15)
#: C with the unrecorded 30 h written as 25 h rest, one minute of work, then rest.
CASE_C_MIXED = _pad(_fill(9 * D) + [("REST", 45 * H), ("WORK", 1), ("REST", 29 * H - 1)], 15)
#: Week 1 without rests; 50 h unrecorded in week 2: at most two reduced rests.
CASE_CE1 = _pad(_fill(9 * D) + [("UNKNOWN", 50 * H)], 15)
#: Four weeks: 45 h, 25 h, nothing, 50 h unrecorded: one regular rest in four weeks.
CASE_CE3 = _pad(_fill(2 * D) + [("REST", 45 * H)] + _fill(7 * D - 45 * H) + [("REST", 25 * H)]
                + _fill(14 * D - 25 * H) + [("UNKNOWN", 50 * H)], 29)
#: Four weeks: a 25 h rest in week 1, 72 h unrecorded across weeks 2 | 3 (the only
#: weekly rest of that pair), a 45 h rest in week 4. Read as one rest, art. 8(9)
#: gives it to one week only; cut into 45 h + 27 h, each week has its own.
CASE_SPAN = _pad(_fill(2 * D) + [("REST", 25 * H)] + _fill(10 * D - 25 * H) + [("UNKNOWN", 72 * H)]
                 + _fill(11 * D - 72 * H) + [("REST", 45 * H)], 29)

#: Four weeks of duty days without a weekly rest, except 72 h unrecorded in week 2
#: (Wednesday to Saturday): cut into 45 h + 27 h, week 2 holds both rests.
CASE_LONE_GAP = _pad(_fill(9 * D) + [("UNKNOWN", 72 * H)], 28)
#: The same one week later, in five weeks.
CASE_LONE_GAP_LATER = _pad(_fill(16 * D) + [("UNKNOWN", 72 * H)], 35)


def _two_weeks(blocks, transport):
    report = analyse_days(make_days(blocks, pad="WORK"), transport=transport)
    return [f for f in report["findings"] if f["rule"] == RULE_WEEKLY_REST_TWO_WEEKS]


@pytest.mark.parametrize("transport", TRANSPORTS)
@pytest.mark.parametrize(("blocks", "gap_week"), [(CASE_LONE_GAP, 1), (CASE_LONE_GAP_LATER, 2)])
def test_a_failing_neighbouring_pair_does_not_keep_the_infringement(blocks, gap_week, transport):
    """Each pair of weeks is judged on its own cuts: the pairs around the gap
    are left undecided, while a pair without the gap stays an infringement
    in its own finding."""
    found = {f["start"][:10]: f for f in _two_weeks(blocks, transport)}
    weeks = ["2024-01-01", "2024-01-08", "2024-01-15", "2024-01-22"][:len(found)]
    assert list(found) == weeks
    for k, start in enumerate(weeks):
        f = found[start]
        if k in (gap_week - 1, gap_week):
            assert f["status"] == STATUS_INDETERMINATE and f["reasons"][0] == r561.REASON_SPLIT_REST, start
        else:
            assert (f["status"], f["reasons"]) == (STATUS_INFRINGEMENT, []), start


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_c_is_left_undecided_because_the_gap_can_hold_two_rests(transport):
    found = _two_weeks(CASE_C, transport)
    assert [f["status"] for f in found] == [STATUS_INDETERMINATE]
    assert found[0]["reasons"][0] == r561.REASON_SPLIT_REST
    assert r561.REASONS[r561.REASON_SPLIT_REST] in found[0]["explanation"]


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_the_split_reading_of_c_meets_the_rule(transport):
    assert _two_weeks(CASE_C_MIXED, transport) == []


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_a_stays_unrecorded(transport):
    found = _two_weeks(CASE_A, transport)
    assert [(f["status"], f["reasons"]) for f in found] == [(STATUS_INDETERMINATE, [r561.REASON_UNRECORDED])]


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_a2_is_not_lifted_by_the_split_reading(transport):
    found = _two_weeks(CASE_A2, transport)
    assert found and all(r561.REASON_SPLIT_REST not in f["reasons"] for f in found)
    if transport == "goods":
        assert [f["status"] for f in found] == [STATUS_INFRINGEMENT]


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_ce1_split_gives_two_reduced_rests_only(transport):
    found = _two_weeks(CASE_CE1, transport)
    assert [f["status"] for f in found] == [STATUS_INDETERMINATE]
    if transport == "goods":
        # Cut into 25 h + 25 h: two consecutive reduced weekly rests, which
        # international goods transport may take (art. 8(6) third
        # subparagraph) - the same result the recorded 25 h + 25 h give.
        assert found[0]["reasons"] == [r561.REASON_SPLIT_REST, r561.REASON_TWO_REDUCED]
        recorded = _pad(_fill(9 * D) + [("REST", 25 * H), ("WORK", 1), ("REST", 25 * H - 1)], 15)
        assert [f["reasons"] for f in _two_weeks(recorded, transport)] == [[r561.REASON_TWO_REDUCED]]
    else:
        assert r561.REASON_SPLIT_REST not in found[0]["reasons"]


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_ce3_stays_an_infringement(transport):
    found = _two_weeks(CASE_CE3, transport)
    assert found and all(f["status"] == STATUS_INFRINGEMENT and f["reasons"] == [] for f in found)


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_a_long_gap_across_a_week_boundary_is_cut_into_two_rests(transport):
    found = _two_weeks(CASE_SPAN, transport)
    assert found and all(f["status"] == STATUS_INDETERMINATE for f in found)
    assert all(f["reasons"][0] == r561.REASON_SPLIT_REST for f in found)
    cut = _pad(_fill(2 * D) + [("REST", 25 * H)] + _fill(10 * D - 25 * H) + [("REST", 45 * H), ("WORK", 1)]
               + [("REST", 27 * H - 1)] + _fill(11 * D - 72 * H) + [("REST", 45 * H)], 29)
    assert _two_weeks(cut, transport) == []


def test_cuts_fall_only_inside_the_unrecorded_part():
    timeline = r561.build_timeline(make_days(CASE_C, pad="WORK"))
    split = r561._SplitReading(timeline, "goods")
    gap = r561._SPLIT_GAP

    def unrecorded(a, b):
        return any(s <= a and b <= e for s, e in split.unknown)

    tried = 0
    for k, run in enumerate(split.runs):
        for option in split._options(k)[1:]:
            tried += 1
            for piece in option:
                assert piece.start == run.start or unrecorded(piece.start - gap, piece.start)
                assert piece.end == run.end or unrecorded(piece.end, piece.end + gap)
    assert tried

#: Four weeks: 25 h rest in week 1, 46 h unrecorded across weeks 2 | 3 (too short
#: for two weekly rests), 45 h rest in week 4. Art. 8(9) cannot give the 46 h to
#: both pairs that need them, and no cut helps.
CASE_CONFLICT = _pad(_fill(2 * D) + [("REST", 25 * H)] + _fill(10 * D + 20 * H - 25 * H) + [("UNKNOWN", 46 * H)]
                     + _fill(9 * D - 18 * H) + [("REST", 45 * H)], 29)


def test_a_conflict_no_cut_resolves_stays_an_infringement():
    found = {f["start"][:10]: f for f in _two_weeks(CASE_CONFLICT, "goods")}
    assert (found["2024-01-15"]["status"], found["2024-01-15"]["reasons"]) == (STATUS_INFRINGEMENT, [])


def test_too_many_combinations_are_left_undecided(monkeypatch):
    monkeypatch.setattr(r561, "_SPLIT_LIMIT", 0)
    found = {f["start"][:10]: f for f in _two_weeks(CASE_CONFLICT, "goods")}
    assert found["2024-01-15"]["status"] == STATUS_INDETERMINATE
    assert found["2024-01-15"]["reasons"] == [r561.REASON_SPLIT_REST]


def test_a_pair_no_cut_can_fill_is_decided_without_trying_combinations(monkeypatch):
    monkeypatch.setattr(r561, "_SPLIT_LIMIT", 0)
    # Weeks 3 and 4 hold no rest, and the unrecorded 72 h nearby lie in week 2.
    found = {f["start"][:10]: f for f in _two_weeks(CASE_LONE_GAP, "goods")}
    assert found["2024-01-15"]["status"] == STATUS_INFRINGEMENT


def test_a_finding_of_one_reading_keeps_the_gap_next_to_a_derogation():
    raw = r561._Raw(RULE_WEEKLY_REST_TWO_WEEKS, 0, 10, 1, 2, "count", "d", r561._WHY_TWELVE_DAYS)
    timeline = r561.build_timeline(make_days(CASE_C, pad="WORK"))
    raw = raw._replace(start=timeline.start, end=timeline.end)
    why = r561._why_uncertain(raw, timeline, r561._WHY_UNRECORDED)
    assert r561._reason_codes(why) == [r561.REASON_UNRECORDED, r561.REASON_TWELVE_DAYS]


#: Six weeks of duty days; the only rest is 144 h unrecorded from Friday of week 3
#: to Thursday of week 4. Cut at the week boundary it gives two regular weekly
#: rests, one in each week, with no derogation; the pairs around it fail.
CASE_SIX_DAYS = _pad(_fill(18 * D) + [("UNKNOWN", 144 * H)], 42)


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_six_days_unrecorded_across_a_week_boundary_hold_two_regular_rests(transport):
    found = {f["start"][:10]: f for f in _two_weeks(CASE_SIX_DAYS, transport)}
    pair = found["2024-01-15"]
    assert pair["status"] == STATUS_INDETERMINATE
    assert pair["reasons"][0] == r561.REASON_SPLIT_REST
    cut = _pad(_fill(18 * D) + [("REST", 72 * H), ("WORK", 1), ("REST", 72 * H - 1)], 42)
    assert "2024-01-15" not in {f["start"][:10] for f in _two_weeks(cut, transport)}


#: Duty days of 8 h 45 min, each followed by its rest: minutes of recorded rest, or
#: the blocks given. Then a 48 h rest and work to the end of four weeks. Pair
#: 15-29 January fails; the 24 h unrecorded on 1-2 January can be cut so that
#: week 1 fails instead, which frees the 36 h unrecorded across weeks 3 | 4 for
#: pair 15-29 January (art. 8(9)): a cut three weeks earlier changes the pair.
_W0_RESTS = ([("REST", 720), ("UNKNOWN", 1440)], 540, 660, 660, 540, 660, 540, 660, 660, 540, 540, 540, 540,
             660, [("UNKNOWN", 2160)], 660, 660, 660, 540, 540, 660, 540, 540, 660, 540, [("REST", 2880)])
CASE_W0_CHAIN = [block for rest in _W0_RESTS
                 for block in [("DRIVE", 240), ("REST", 45), ("DRIVE", 240), ("WORK", 60)]
                 + (rest if isinstance(rest, list) else [("REST", rest)])] + [("WORK", 4170)]
#: Four weeks: 72 h unrecorded in week 1, a 45 h rest in week 3 and 25 h
#: unrecorded across weeks 3 | 4; no other rest.
CASE_DISTANT_W0 = [("WORK", D), ("UNKNOWN", 72 * H), ("WORK", 13200), ("REST", 45 * H), ("WORK", D),
                   ("UNKNOWN", 25 * H), ("WORK", 15720)]


@pytest.mark.parametrize("transport", TRANSPORTS)
@pytest.mark.parametrize("blocks", [CASE_W0_CHAIN, CASE_DISTANT_W0], ids=["w0-chain", "distant-w0"])
def test_a_cut_weeks_before_the_pair_is_tried(blocks, transport):
    """Found by an independent review: the pair 15-29 January was kept as an
    infringement because only cuts from one week before the pair were tried."""
    assert sum(b[1] for b in blocks) == 28 * D
    found = {f["start"][:10]: f for f in _two_weeks(blocks, transport)}
    assert found["2024-01-15"]["status"] == STATUS_INDETERMINATE
    assert found["2024-01-15"]["reasons"][0] == r561.REASON_SPLIT_REST


def _oracle(split, p):
    """Every combination of cuts of every rest, each judged by the whole weekly rest
    rule: ``cleared`` if one meets the rule in pair ``p``; else the derogations found."""
    cut = [k for k in range(len(split.runs)) if len(split._options(k)) > 1]
    whys = set()
    for combo in product(*(range(len(split._options(k))) for k in cut)):
        chosen = dict(zip(cut, combo, strict=True))
        weekly = [w for k, base in enumerate(split.base)
                  for w in (split._options(k)[chosen[k]] if k in chosen else base)]
        found, _ = r561._weekly_rest((), split.t0, split.t1, split.transport, weekly=weekly, zone=split.zone)
        own = [f for f in found if f.rule == RULE_WEEKLY_REST_TWO_WEEKS and f.start == split.weeks[p]]
        if not own:
            return r561._SPLIT_CLEARED, set()
        whys.add(own[0].why)
    whys.discard("")
    return (r561._SPLIT_DEROGATION if whys else r561._SPLIT_KEPT), whys


def test_the_split_reading_matches_trying_every_combination():
    """On random synthetic timelines (fixed seeds), the outcome of each two-week
    failure equals that of trying every combination of cuts of every rest."""
    seen = Counter()
    for seed in range(100):
        rnd = random.Random(seed)
        days = make_days(_long_rests(seed, days=rnd.choice([28, 35, 42]), share=rnd.choice([0.1, 0.2]),
                                     hours=(26, 30, 48, 60, 80, 100), pieces=(120, 300, 600, 1200)), pad="WORK")
        timeline = r561.build_timeline(days)
        # Weeks in UTC, and in zones whose weeks start at other hours (and 167 or 169 h long at a clock change).
        zone = r561._Zone(("UTC", "UTC", "Europe/Rome", "Pacific/Auckland")[seed % 4])
        for transport in TRANSPORTS:
            split = r561._SplitReading(timeline, transport, zone)
            if prod(len(split._options(k)) for k in range(len(split.runs))) > 1000:
                continue
            for raw in r561._evaluate(timeline, True, transport, zone)[0]:
                if raw.rule != RULE_WEEKLY_REST_TWO_WEEKS:
                    continue
                p = split.weeks.index(raw.start)
                got, why = split.outcome(raw, need_derogation=not raw.why)
                expected, whys = _oracle(split, p)
                if raw.why and expected != r561._SPLIT_CLEARED:
                    expected = r561._SPLIT_KEPT      # a derogation is known: only clearing is asked
                assert got == expected, (seed, transport, zone.name, r561.iso_utc(raw.start))
                assert got != r561._SPLIT_DEROGATION or why in whys, (seed, transport, r561.iso_utc(raw.start))
                seen[got] += 1
    assert min(seen[k] for k in (r561._SPLIT_CLEARED, r561._SPLIT_DEROGATION, r561._SPLIT_KEPT)) >= 10, seen


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_the_fewest_rests_reading_is_tried_only_where_the_twelve_days_may_apply(transport):
    # Cut into pieces shorter than 24 h, 50 h unrecorded hold no weekly rest: that
    # never meets the two-week rule better, but it can put a late weekly rest
    # inside the twelve 24-hour periods of art. 8(6a) (occasional passenger service).
    split = r561._SplitReading(r561.build_timeline(make_days(CASE_CE1, pad="WORK")), transport)
    (gap,) = [k for k, base in enumerate(split.base) if base]
    assert (() in split._options(gap)) == (transport != "goods")


def _long_rests(seed, days=365, share=0.3, hours=(26, 30, 40, 50, 60, 70, 80), pieces=(30, 60, 120, 240, 300)):
    """Duty days; about ``share`` of the rests are long rests made of recorded and
    unrecorded pieces, so there are many unrecorded blocks to cut."""
    rnd, blocks = random.Random(seed), []
    while sum(b[1] for b in blocks) < days * D:
        blocks += [("DRIVE", 270), ("REST", 45), ("DRIVE", 180), ("WORK", 60)]
        if rnd.random() < share:
            total = rnd.choice(hours) * H
            while total > 0:
                piece = min(total, rnd.choice(pieces))
                blocks.append((rnd.choice(["REST", "UNKNOWN"]), piece))
                total -= piece
        else:
            blocks.append(("REST", rnd.choice([9, 11]) * H))
    return blocks


#: A year, about one long rest in three.
LONG_YEAR = _long_rests(11)
#: Half a year where every other rest is a reduced weekly rest (26-44 h) mixed
#: with unrecorded blocks: no regular rest is near, so a pair fails and many
#: cuts lie close together. It took over 2 s before the search went week by week.
DENSE_REDUCED = _long_rests(1, days=180, share=0.5, hours=(26, 30, 36, 40, 44))


@pytest.mark.parametrize("transport", TRANSPORTS)
@pytest.mark.parametrize("blocks", [LONG_YEAR, DENSE_REDUCED], ids=["year", "dense-reduced"])
def test_many_unrecorded_blocks_are_analysed_quickly(blocks, transport):
    # Measured 0.1-0.3 s; the limit leaves room for slow machines.
    days = make_days(blocks, pad="WORK")
    started = time.perf_counter()
    report = analyse_days(days, transport=transport)
    assert time.perf_counter() - started < 2.0
    # The two-week rule fails and the split reading has many rests to cut.
    assert any(f["rule"] == RULE_WEEKLY_REST_TWO_WEEKS and f["status"] == STATUS_INFRINGEMENT
               for f in report["findings"])
    split = r561._SplitReading(r561.build_timeline(days), transport)
    assert sum(len(split._options(k)) > 1 for k in range(len(split.runs))) > 50
