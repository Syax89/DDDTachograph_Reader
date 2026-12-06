"""Art. 8(4) and unrecorded time; art. 8(6) third subparagraph and one pair of weeks at a time.

1. Reduced daily rests: three are allowed between two weekly rests. Reading every
   unrecorded period alike (all rest, all not rest) can count a fourth where
   a mixed reading, or a minute of activity inside an unrecorded period, counts
   none: the fourth is then left undecided (code ``unrecorded_split_daily``).
2. A derogation that lifts the regular rest of a pair of weeks must be open to
   every pair it relieves, not only to the one reported. All data are invented.
"""
import random
import time
from itertools import product

import pytest

from core.analysis import regulation_561 as r561
from core.analysis.regulation_561 import (
    RULE_REDUCED_REST_COUNT, RULE_WEEKLY_REST_TWO_WEEKS, STATUS_INDETERMINATE, STATUS_INFRINGEMENT, analyse_days,
)
from tests.unit.test_regulation_561 import make_days, schedule

H, D = 60, 1440
TRANSPORTS = ("goods", "passenger", None)
DUTY = [("DRIVE", 255), ("REST", 45), ("DRIVE", 225)]            # 8 h 45 min of duty


def _reduced(blocks, transport):
    report = analyse_days(make_days(blocks, pad="WORK"), transport=transport)
    return [f for f in report["findings"] if f["rule"] == RULE_REDUCED_REST_COUNT]


def _case(first=1200, second=180):
    """Three reduced daily rests, then ``first`` minutes unrecorded after a duty day,
    and ``second`` minutes unrecorded inside another: a fourth reduced rest, read
    all as rest or all as not rest."""
    return ([("WORK", 60), ("REST", 2880)] + DUTY + [("REST", 540)] + DUTY + [("REST", 540)] + DUTY
            + [("UNKNOWN", first)] + DUTY + [("REST", 540)]
            + [("DRIVE", 255), ("UNKNOWN", second), ("DRIVE", 225), ("REST", 540)]
            + DUTY + [("REST", 540)] + DUTY + [("REST", 2880), ("REST", 270)])


#: The same with 16 h of the 20 h read as rest, a minute of work, then rest; the 3 h as rest.
CASE_MIXED = ([("WORK", 60), ("REST", 2880)] + DUTY + [("REST", 540)] + DUTY + [("REST", 540)] + DUTY
              + [("REST", 960), ("WORK", 1), ("REST", 239)] + DUTY + [("REST", 540)]
              + [("DRIVE", 255), ("REST", 180), ("DRIVE", 225), ("REST", 540)]
              + DUTY + [("REST", 540)] + DUTY + [("REST", 2880), ("REST", 270)])


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_a_fourth_reduced_rest_that_a_mixed_reading_avoids_is_left_undecided(transport):
    (found,) = _reduced(_case(), transport)
    assert (found["status"], found["reasons"]) == (STATUS_INDETERMINATE, [r561.REASON_SPLIT_DAILY_REST])
    assert r561.REASONS[r561.REASON_SPLIT_DAILY_REST] in found["explanation"]
    assert found["measured"] == 4


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_the_unrecorded_time_of_a_left_undecided_finding_is_that_between_the_weekly_rests(transport):
    (found,) = _reduced(_case(), transport)
    assert found["unrecorded_min"] == 1200 + 180                 # not 0, the rest itself is recorded
    (infringement,) = _reduced([b for b in _case() if b[0] != "UNKNOWN"], transport)
    assert (infringement["status"], infringement["unrecorded_min"]) == (STATUS_INFRINGEMENT, 0)


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_the_mixed_reading_counts_no_fourth_reduced_rest(transport):
    assert _reduced(CASE_MIXED, transport) == []


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_a_fourth_reduced_rest_without_unrecorded_time_is_an_infringement(transport):
    blocks = [("WORK", 60), ("REST", 2880)] + (DUTY + [("REST", 540)]) * 4 + DUTY + [("REST", 2880), ("REST", 270)]
    (found,) = _reduced(blocks, transport)
    assert (found["status"], found["reasons"]) == (STATUS_INFRINGEMENT, [])


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_unrecorded_time_that_no_reading_can_use_leaves_the_infringement(transport):
    # Four recorded reduced rests; an hour unrecorded inside a duty day changes nothing.
    blocks = ([("WORK", 60), ("REST", 2880)] + (DUTY + [("REST", 540)]) * 2
              + [("DRIVE", 255), ("UNKNOWN", 60), ("DRIVE", 225), ("REST", 540)]
              + DUTY + [("REST", 540)] + DUTY + [("REST", 2880), ("REST", 270)])
    (found,) = _reduced(blocks, transport)
    assert (found["status"], found["reasons"]) == (STATUS_INFRINGEMENT, [])


#: Found by an independent review. A reduced weekly rest joined from 11 h recorded and 13 h
#: unrecorded: read as 9 h 59 min of work and 3 h 1 min of rest, it makes the 9 h rest after
#: it a regular one (3 h + 9 h), and no fourth reduced rest is counted.
CASE_JOINED_WEEKLY_REST = ([("WORK", 60), ("REST", 2880)] + DUTY
                           + [("REST", 660), ("UNKNOWN", 780), ("DRIVE", 60), ("REST", 540)]
                           + (DUTY + [("REST", 540)]) * 3 + DUTY + [("REST", 2880), ("REST", 270)])


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_a_reduced_weekly_rest_joined_from_unrecorded_time_is_read_again(transport):
    (found,) = _reduced(CASE_JOINED_WEEKLY_REST, transport)
    assert (found["status"], found["reasons"]) == (STATUS_INDETERMINATE, [r561.REASON_SPLIT_DAILY_REST])


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_unrecorded_time_after_a_recorded_weekly_rest_does_not_count(transport):
    """The count between two recorded weekly rests depends on nothing outside them."""
    blocks = ([("WORK", 60), ("REST", 2880)] + (DUTY + [("REST", 540)]) * 4 + DUTY + [("REST", 2880)]
              + DUTY + [("UNKNOWN", 1200)] + DUTY + [("REST", 2880), ("REST", 270)])
    found = _reduced(blocks, transport)
    assert [(f["status"], f["reasons"]) for f in found] == [(STATUS_INFRINGEMENT, [])]


def test_too_many_combinations_are_left_undecided(monkeypatch):
    monkeypatch.setattr(r561, "_DAILY_SPLIT_LIMIT", 0)
    blocks = ([("WORK", 60), ("REST", 2880)] + (DUTY + [("REST", 540)]) * 4 + DUTY + [("REST", 2880)]
              + DUTY + [("UNKNOWN", 1200)] + DUTY + [("REST", 2880), ("REST", 270)])
    (found,) = _reduced(blocks[:], "goods")
    assert found["status"] == STATUS_INFRINGEMENT                 # no unrecorded time in its stretch
    (found,) = _reduced(_case(), "goods")
    assert (found["status"], found["reasons"]) == (STATUS_INDETERMINATE, [r561.REASON_SPLIT_DAILY_REST])


def test_the_budget_of_one_analysis_is_limited(monkeypatch):
    monkeypatch.setattr(r561, "_DAILY_SPLIT_BUDGET", 0)
    (found,) = _reduced(_case(), "goods")
    assert found["status"] == STATUS_INDETERMINATE


def test_a_finding_is_judged_once():
    timeline = r561.build_timeline(make_days(_case(), pad="WORK"))
    split = r561._DailySplitReading(timeline, "goods")
    raws = [raw for raw in r561._evaluate(timeline, True, "goods")[0] if raw.rule == RULE_REDUCED_REST_COUNT]
    assert raws and all(split.cleared(raw) for raw in raws)
    assert len(split._cleared) == len(raws)
    assert all(split.cleared(raw) for raw in raws) and len(split._cleared) == len(raws)


# ── Another reading found by an independent search ──────────────────────────
def _mutated(seed):
    rnd = random.Random(seed)
    blocks = [list(b) for b in _case(rnd.choice([1200, 900, 720, 1500]), rnd.choice([180, 240, 300, 120]))]
    for _ in range(rnd.randint(0, 3)):
        k = rnd.randrange(len(blocks))
        if blocks[k][0] == "REST" and blocks[k][1] < 1000:
            blocks[k][1] = rnd.choice([540, 540, 600, 660, 570, 500])
        elif blocks[k][0] in ("DRIVE", "WORK") and rnd.random() < 0.5:
            blocks.insert(k, ["UNKNOWN", rnd.choice([60, 120, 180])])
    return [tuple(b) for b in blocks]


def _grid_clears(timeline, raw, transport):
    """Whether some reading of the unrecorded blocks of the stretch around ``raw``, from
    a grid of hourly cuts (searched here, not by the module), counts no fourth reduced rest."""
    split = r561._DailySplitReading(timeline, transport)
    lo, hi = split.stretch(raw)
    segs = [(max(s, lo), min(e, hi), k) for s, e, k in timeline.segments if s < hi and e > lo]
    blocks = [k for k, seg in enumerate(segs) if seg[2] == r561.UNKNOWN]

    def readings(s, e):
        out = [[(s, e, r561.REST)]]
        if split._pinned(s, e):
            return out
        out.append([(s, e, r561.WORK)])
        for c in range(H * 60, e - s, H * 60):
            out.append([(s, s + c, r561.REST), (s + c, min(e, s + c + 60), r561.WORK)]
                       + ([(s + c + 60, e, r561.REST)] if s + c + 60 < e else []))
            out.append([(s, s + c, r561.REST), (s + c, e, r561.WORK)])
            out.append([(s, e - c, r561.WORK), (e - c, e, r561.REST)])
        return out

    for combo in product(*(readings(*segs[k][:2]) for k in blocks)):
        merged, previous = [], 0
        for k, pieces in zip(blocks, combo, strict=True):
            merged += segs[previous:k] + pieces
            previous = k + 1
        sub = timeline._replace(start=lo, end=hi, segments=tuple(r561._merge(merged + segs[previous:])))
        segments, _, bridges = r561._interpret(sub, favourable=True)
        found, _, _ = r561._daily(r561._rest_runs(segments, bridges, lo, hi), lo, hi, None, transport)
        if not any(f.rule == RULE_REDUCED_REST_COUNT and r561._periods_meet(raw, f) for f in found):
            return True
    return False


def test_the_third_reading_matches_a_grid_of_cuts():
    """On variations of the case (fixed seeds): a count left undecided has a reading on the
    grid that counts none, and an infringement has none."""
    seen = {STATUS_INFRINGEMENT: 0, STATUS_INDETERMINATE: 0}
    for seed in range(120):
        blocks = _mutated(seed)
        days = make_days(blocks, pad="WORK")
        timeline = r561.build_timeline(days)
        report = analyse_days(days, transport="goods")
        favourable = [raw for raw in r561._evaluate(timeline, True, "goods")[0] if raw.rule == RULE_REDUCED_REST_COUNT]
        for finding in (f for f in report["findings"] if f["rule"] == RULE_REDUCED_REST_COUNT):
            if finding["reasons"] not in ([], [r561.REASON_SPLIT_DAILY_REST]):
                continue                                    # one reading alone: no third reading asked
            raw = next(raw for raw in favourable if r561.iso_utc(raw.start) == finding["start"])
            cleared = _grid_clears(timeline, raw, "goods")
            assert cleared == (finding["status"] == STATUS_INDETERMINATE), (seed, finding["start"])
            seen[finding["status"]] += 1
    assert min(seen.values()) >= 5, seen


@pytest.mark.parametrize("transport", TRANSPORTS)
def test_many_unrecorded_blocks_in_one_stretch_are_analysed_quickly(transport):
    # A week of reduced rests, every other rest and duty day with an unrecorded piece.
    blocks = [("WORK", 60), ("REST", 2880)]
    for k in range(12):
        blocks += DUTY + [("UNKNOWN", 180 + 60 * k) if k % 2 else ("REST", 540)]
    blocks += DUTY + [("REST", 2880), ("REST", 270)]
    started = time.perf_counter()
    analyse_days(make_days(blocks, pad="WORK"), transport=transport)
    assert time.perf_counter() - started < 2.0


# ── Art. 8(6) third subparagraph: relief for one pair at a time ─────────────
#: Five weeks: 25 h rests in weeks 1, 2 and 3, a 50 h rest across the week boundary
#: and a 50 h rest in week 5. Pair 22 January - 5 February fails for want of a
#: regular rest unless the 50 h rest crossing 21 | 22 January is counted in week 4; that
#: gives pair 8-22 January two reduced rests, which the four-week condition does not
#: lift (the window 1-29 January has three rests and one regular).
PAIR_RELIEF = schedule([(4320, 1800), (13140, 1500), (20160, 1500), (29940, 3000), (41400, 3000)], 35 * D)


def _two_weeks(blocks, transport):
    report = analyse_days(make_days(blocks, pad="WORK"), transport=transport)
    return {f["start"][:10]: f for f in report["findings"] if f["rule"] == RULE_WEEKLY_REST_TWO_WEEKS}


@pytest.mark.parametrize("transport", ("goods", None))
def test_a_derogation_is_not_borrowed_from_a_pair_it_does_not_cover(transport):
    found = _two_weeks(PAIR_RELIEF, transport)
    assert (found["2024-01-22"]["status"], found["2024-01-22"]["reasons"]) == (STATUS_INFRINGEMENT, [])
    assert found["2024-01-01"]["status"] == STATUS_INFRINGEMENT


def _feasible(fixed, spanning, judged, n, relief):
    """Some assignment of every spanning rest to the week before or after its boundary
    gives each judged pair two rests, one regular unless the pair is in ``relief``."""
    boundaries = sorted(spanning)
    for choice in product("LR", repeat=len(boundaries)):
        count = [w[0] for w in fixed]
        regular = [w[1] for w in fixed]
        for b, side in zip(boundaries, choice, strict=True):
            week = b if side == "L" else b + 1
            count[week] += 1
            regular[week] += spanning[b]
        if all(count[p] + count[p + 1] >= 2 and (regular[p] + regular[p + 1] >= 1 or p in relief)
               for p in judged):
            return True
    return False


def test_the_relief_walk_matches_trying_every_assignment():
    rnd = random.Random(5)
    seen = set()
    for _ in range(400):
        n = rnd.randint(4, 7)
        fixed = [[rnd.choice([0, 0, 1]), 0] for _ in range(n)]
        for w in fixed:
            w[1] = rnd.choice([0, 1]) if w[0] else 0
        spanning = {b: rnd.random() < 0.5 for b in range(n - 1) if rnd.random() < 0.6}
        judged = set(range(n - 1))
        relief = {p for p in judged if rnd.random() < 0.4}
        got = r561._failing_pairs(fixed, spanning, judged, n, True, relief=relief)
        expected = _feasible(fixed, spanning, judged, n, relief)
        assert (not got) == expected, (fixed, spanning, relief)
        seen.add(expected)
    assert seen == {True, False}
