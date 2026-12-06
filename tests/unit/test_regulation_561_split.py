"""Art. 8(6) first subparagraph and 8(9): unrecorded time that could hold two weekly rests.

Reading every unrecorded period as rest is not always the reading most
favourable to the driver for the two-week rule: a long unrecorded period read
as one rest counts as one weekly rest, while the same time read as two rests
with a short activity between them counts as two, each possibly inside one
week. The split reading tries those cuts; a two-week failure stays an
infringement only if every cut still fails. All data here are invented.
"""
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


def _two_weeks(blocks, transport):
    report = analyse_days(make_days(blocks, pad="WORK"), transport=transport)
    return [f for f in report["findings"] if f["rule"] == RULE_WEEKLY_REST_TWO_WEEKS]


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
    days = make_days(CASE_C, pad="WORK")
    timeline = r561.build_timeline(days)
    split = r561._SplitReading(timeline, "goods")
    unknown = split.unknown
    for run in split.runs:
        for pieces in split._options(run)[1:]:
            for before, after in zip(pieces, pieces[1:], strict=False):
                assert any(s <= before.end and after.start <= e for s, e in unknown)


def test_too_many_combinations_are_left_undecided(monkeypatch):
    monkeypatch.setattr(r561, "_SPLIT_LIMIT", 0)
    found = _two_weeks(CASE_CE3, "goods")
    assert found and all(f["status"] == STATUS_INDETERMINATE for f in found)


def test_a_finding_of_one_reading_keeps_the_gap_next_to_a_derogation():
    raw = r561._Raw(RULE_WEEKLY_REST_TWO_WEEKS, 0, 10, 1, 2, "count", "d", r561._WHY_TWELVE_DAYS)
    timeline = r561.build_timeline(make_days(CASE_C, pad="WORK"))
    raw = raw._replace(start=timeline.start, end=timeline.end)
    why = r561._why_uncertain(raw, timeline, r561._WHY_UNRECORDED)
    assert r561._reason_codes(why) == [r561.REASON_UNRECORDED, r561.REASON_TWELVE_DAYS]
