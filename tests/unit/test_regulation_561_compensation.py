"""Compensation of reduced weekly rests (art. 8(6b)-(7), core/analysis/regulation_561.py).

Synthetic timelines only. Weeks start on Monday 1 January 2024; offsets are in minutes
from 00:00 UTC of that Monday (``DAY`` = one day). Regular 14 h rests fill the days
between, so they never make up a reduction on their own.
"""
from core.analysis.regulation_561 import (
    RULE_REST_COMPENSATION, STATUS_INDETERMINATE, STATUS_INFRINGEMENT, analyse_days,
)
from tests.unit.test_regulation_561 import findings, make_days, schedule, statuses

DAY = 1440
#: Reduced rest of 30 h (owes 15 h) starting Wednesday 3 January, week 0.
REDUCED_30 = (2 * DAY, 30 * 60)
#: Deadline of that rest: the end of the third week after week 0, i.e. Monday 29 January.
DEADLINE_0 = "2024-01-29T00:00Z"


def _report(rests, end=35 * DAY, transport=None):
    return analyse_days(make_days(schedule(rests, end)), transport=transport)


def _comp(report, status=None):
    return findings(report, RULE_REST_COMPENSATION, status)


def _assessed(report):
    return report["summary"]["by_rule"][RULE_REST_COMPENSATION]["assessed"]


#: Commission guidance on art. 8(6b) (not binding): more than two reduced weekly rests in four
#: weeks; the additional Wednesday rest needs no compensation, the one closest to the deadline does.
_GUIDE = [
    (7 * DAY, 45 * 60),              # week 1: regular, Monday 8 January
    (13 * DAY, 24 * 60),             # Sunday 14 January: reduced, compensated by the 66 h block
    (16 * DAY, 24 * 60),             # Wednesday 17 January: reduced, additional
    (19 * DAY + 18 * 60, 27 * 60),   # Saturday 20 January 18:00: reduced, the week's rest
    (28 * DAY, 45 * 60),             # Monday 29 January: regular
    (32 * DAY, 66 * 60),             # makes up the 24 h rest (21 h beyond 45 h)
    (37 * DAY, 63 * 60),             # makes up the 27 h rest (18 h beyond 45 h)
]


class TestCompensation:
    def test_a_unrecovered_reduction_is_an_infringement(self):
        (finding,) = _comp(_report([REDUCED_30]))
        assert finding["status"] == STATUS_INFRINGEMENT
        assert (finding["start"], finding["end"]) == ("2024-01-03T00:00Z", DEADLINE_0)
        # 15 h owed; the making-up rest must hold 15 h plus the 9 h it is attached to.
        assert finding["limit"] == 24 * 60

    def test_b_a_reduced_weekly_rest_cannot_make_up_another(self):
        # The 24 h rest of week 1 is that week's own weekly rest: its hours cannot also
        # make up the reduction of week 0 (the same hours do not count twice).
        report = _report([REDUCED_30, (10 * DAY, 24 * 60)])
        # Both reductions are unmatched: the 30 h one, and the 24 h one, which needs its own rest.
        assert [f["start"] for f in _comp(report, STATUS_INFRINGEMENT)] == [
            "2024-01-03T00:00Z", "2024-01-11T00:00Z"]
        assert _assessed(report) == 2

    def test_c_a_60_hour_rest_makes_it_up_with_its_hours_beyond_45(self):
        assert _comp(_report([REDUCED_30, (10 * DAY, 60 * 60)])) == []

    def test_d_recovery_split_into_8_and_7_hours_is_an_infringement(self):
        report = _report([REDUCED_30, (10 * DAY, 8 * 60), (10 * DAY + 14 * 60, 7 * 60)])
        (finding,) = _comp(report)
        assert finding["status"] == STATUS_INFRINGEMENT

    def test_e_recovery_ending_after_the_deadline_is_an_infringement(self):
        (finding,) = _comp(_report([REDUCED_30, (29 * DAY, 60 * 60)]))
        assert finding["status"] == STATUS_INFRINGEMENT
        assert finding["end"] == DEADLINE_0

    def test_f_data_ending_before_the_deadline_is_not_judged(self):
        report = _report([REDUCED_30], end=20 * DAY)
        assert _comp(report) == []
        assert _assessed(report) == 0

    def test_f_data_ending_exactly_on_the_deadline_is_judged(self):
        (finding,) = _comp(_report([REDUCED_30], end=28 * DAY))
        assert finding["status"] == STATUS_INFRINGEMENT

    def test_g_recovery_only_in_an_unrecorded_period_is_indeterminate(self):
        # The 24 h block right after the reduction is card-not-inserted: it may or may not be rest.
        blocks = schedule([], 2 * DAY) + [("REST", 30 * 60), ("UNKNOWN", 24 * 60)] \
            + schedule([], 35 * DAY - 2 * DAY - 30 * 60 - 24 * 60)
        report = analyse_days(make_days(blocks))
        assert statuses(report, RULE_REST_COMPENSATION) == [STATUS_INDETERMINATE]
        assert _comp(report, STATUS_INFRINGEMENT) == []

    def test_h_two_reduced_rests_in_four_weeks_each_need_a_rest(self):
        # Two reduced rests within four weeks: not more than two, so both count and both
        # need compensation (Commission guidance on art. 8(6b)). The 60 h block in week 1
        # gives 15 h beyond 45 h: it makes up the first one, the second is still owed.
        second = (5 * DAY, 30 * 60)                  # Saturday 6 January, also 30 h
        report = _report([REDUCED_30, second, (10 * DAY, 60 * 60)])
        (finding,) = _comp(report, STATUS_INFRINGEMENT)
        assert finding["start"] == "2024-01-06T00:00Z"
        assert _assessed(report) == 2

    def test_i_two_reduced_rests_beside_a_regular_rest_are_both_counted(self):
        # Week 0: a 24 h reduced rest, then a 45 h regular rest in week 1. Week 2: a 27 h
        # reduced rest (owes 18 h), made up by the 63 h block of week 3 (18 h beyond 45 h).
        # Two reduced rests in four weeks is not more than two, so the 24 h rest owes 21 h
        # and nothing in the record makes it up.
        report = _report([(0, 45 * 60), (2 * DAY, 24 * 60), (7 * DAY, 45 * 60),
                          (14 * DAY, 27 * 60), (20 * DAY, 63 * 60),
                          (28 * DAY, 45 * 60), (35 * DAY, 45 * 60)], end=44 * DAY)
        (finding,) = _comp(report, STATUS_INFRINGEMENT)
        assert finding["start"] == "2024-01-03T00:00Z"
        assert _assessed(report) == 2

    def test_regular_rests_only_assess_nothing(self):
        report = _report([(2 * DAY, 45 * 60)])
        assert _comp(report) == []
        assert _assessed(report) == 0

    def test_j_two_reduced_rests_without_compensation_are_infringements_when_the_four_weeks_fail(self):
        # Two reduced rests in week 0 and nothing else: both need compensation, and the
        # four-week condition of the two-consecutive-reduced derogation fails, so the card
        # contradicts the derogation and both are infringements, not indeterminate.
        second = (5 * DAY, 30 * 60)
        report = _report([REDUCED_30, second])
        assert [(f["start"], f["status"]) for f in _comp(report)] == [
            ("2024-01-03T00:00Z", STATUS_INFRINGEMENT), ("2024-01-06T00:00Z", STATUS_INFRINGEMENT)]

    def test_a_rest_spanning_two_weeks_takes_the_later_week_deadline(self):
        # Sunday 7 January 20:00 for 30 h: ends Tuesday 9 January, in week 1.
        # The later week gives the deadline Monday 5 February, not 29 January.
        spanning = (6 * DAY + 20 * 60, 30 * 60)
        assert _comp(_report([spanning, (31 * DAY, 60 * 60)], end=40 * DAY)) == []

    def test_a_spanning_rest_is_an_infringement_at_its_later_deadline(self):
        spanning = (6 * DAY + 20 * 60, 30 * 60)
        (finding,) = _comp(_report([spanning], end=40 * DAY))
        assert finding["status"] == STATUS_INFRINGEMENT
        assert finding["end"] == "2024-02-05T00:00Z"

    def test_a_60_hour_rest_after_the_deadline_does_not_make_it_up(self):
        (finding,) = _comp(_report([REDUCED_30, (29 * DAY, 60 * 60)]))
        assert finding["status"] == STATUS_INFRINGEMENT

    def test_one_minute_short_of_the_attached_hours_is_an_infringement(self):
        # 23 h 59 min is not a reduced weekly rest itself, so no derogation can lift the finding.
        (finding,) = _comp(_report([REDUCED_30, (10 * DAY, 24 * 60 - 1)]))
        assert finding["status"] == STATUS_INFRINGEMENT

    def test_a_regular_rest_of_exactly_45_hours_makes_up_nothing(self):
        (finding,) = _comp(_report([REDUCED_30, (10 * DAY, 45 * 60)]))
        assert finding["status"] == STATUS_INFRINGEMENT

    def test_n1_a_compensation_rest_after_the_regular_rest_makes_up_an_earlier_reduction(self):
        # Week 0: 24 h reduced (owes 21 h). Week 1: regular 45 h (Mon 8 Jan), then a 30 h
        # rest (Thu 11 Jan): 9 h attached plus 21 h free, the compensation of the reduction.
        rests = [(2 * DAY, 24 * 60), (7 * DAY, 45 * 60), (10 * DAY, 30 * 60),
                 (14 * DAY, 45 * 60), (21 * DAY, 45 * 60), (28 * DAY, 45 * 60)]
        for transport in (None, "goods"):
            report = _report(rests, end=42 * DAY, transport=transport)
            assert _comp(report) == []
            assert _assessed(report) == 1
        # Without the 30 h rest the reduction is an infringement; a 66 h rest covers it too.
        without = [rests[0], rests[1], rests[3], rests[4], rests[5]]
        (finding,) = _comp(_report(without, end=42 * DAY))
        assert finding["start"] == "2024-01-03T00:00Z"
        longer = [rests[0], rests[1], (10 * DAY, 66 * 60), (18 * DAY, 45 * 60),
                  (25 * DAY, 45 * 60), (32 * DAY, 45 * 60)]
        assert _comp(_report(longer, end=42 * DAY)) == []

    def test_n1_compensation_can_precede_the_regular_rest_in_the_same_week(self):
        rests = [(2 * DAY, 24 * 60), (7 * DAY, 30 * 60), (11 * DAY, 45 * 60)]
        report = _report(rests, end=42 * DAY)
        assert _comp(report) == []
        assert _assessed(report) == 1

    def test_c1_a_shorter_block_before_the_regular_rest_can_cover_both_reductions(self):
        # The 30 h block has 21 h free for the two 9 h debts. The 45 h rest covers week 2.
        rests = [(DAY + 360, 36 * 60), (8 * DAY + 360, 36 * 60),
                 (14 * DAY, 30 * 60), (15 * DAY + 720, 45 * 60),
                 (21 * DAY, 45 * 60), (28 * DAY, 45 * 60)]
        report = _report(rests, end=42 * DAY, transport="goods")
        assert _comp(report) == []
        assert _assessed(report) == 2

    def test_n1_the_message_says_when_a_rest_exists_but_is_too_short(self):
        # 30 h reduced (owes 15 h); a 20 h rest in its window gives 11 h beyond 9 h: too little.
        report = _report([REDUCED_30, (10 * DAY, 20 * 60)])
        (finding,) = _comp(report)
        assert finding["status"] == STATUS_INFRINGEMENT
        assert "None is recorded in time." not in finding["explanation"]
        assert "No rest recorded in time holds enough free hours." in finding["explanation"]

    def test_c1_two_consecutive_reduced_rests_need_compensation_before_the_next_weekly_rest(self):
        # Two consecutive reduced rests (36 h each, 9 h owed each): the next weekly rest
        # (Mon 15 Jan) must be preceded by the compensation. Before it: compliant. After it
        # (63 h on 18 Jan): too late.
        base = [(1 * DAY, 36 * 60), (8 * DAY, 36 * 60)]
        before = base + [(10 * DAY, 63 * 60), (14 * DAY, 45 * 60), (21 * DAY, 45 * 60), (28 * DAY, 45 * 60)]
        after = base + [(14 * DAY, 45 * 60), (17 * DAY, 63 * 60), (21 * DAY, 45 * 60), (28 * DAY, 45 * 60)]
        for transport in ("goods", None):
            assert _comp(_report(before, end=42 * DAY, transport=transport)) == []
            report = _report(after, end=42 * DAY, transport=transport)
            assert statuses(report, RULE_REST_COMPENSATION) == [
                STATUS_INDETERMINATE, STATUS_INDETERMINATE]
            assert _comp(report, STATUS_INFRINGEMENT) == []


class TestCompensationMatching:
    def test_n1_week_covered_by_a_later_extended_rest_needs_no_second_reduction(self):
        # The 24 h rest can cover the first debt. The same week also holds a 66 h rest.
        for extra in ([], [(17 * DAY, 20 * 60)]):
            report = _report([(2 * DAY, 36 * 60), (9 * DAY, 24 * 60), (11 * DAY, 66 * 60)] + extra)
            assert _comp(report) == []
            assert _assessed(report) == 1

    def test_i_the_order_of_rests_does_not_decide_which_reduction_is_made_up(self):
        # A (36 h, owes 9 h) comes first; B (24 h, owes 21 h) is the second reduction.
        # Keep X in week 2 so B is the only weekly rest of week 1.
        # X (66 h, gives 21 h) is the first rest A could take; Y (20 h, gives 11 h) fits
        # A only. Taking X for A leaves B short; the matching gives Y to A and X to B.
        report = _report([(2 * DAY, 36 * 60), (9 * DAY, 24 * 60), (14 * DAY, 66 * 60), (17 * DAY, 20 * 60)])
        assert _comp(report) == []
        assert _assessed(report) == 2

    def test_i_an_unmatched_reduction_is_still_reported_when_there_are_too_few_rests(self):
        report = _report([(2 * DAY, 36 * 60), (9 * DAY, 24 * 60), (14 * DAY, 66 * 60)])
        (finding,) = _comp(report, STATUS_INFRINGEMENT)
        assert finding["start"] == "2024-01-10T00:00Z"

    def test_k_two_reduced_rests_with_a_failing_four_week_condition_are_infringements(self):
        # Only two weekly rests in four weeks, both reduced: the card contradicts the
        # condition of the two-consecutive-reduced derogation (art. 8(6) third subparagraph).
        report = _report([(2 * DAY, 24 * 60), (9 * DAY, 24 * 60)])
        assert statuses(report, RULE_REST_COMPENSATION) == [STATUS_INFRINGEMENT, STATUS_INFRINGEMENT]

    def test_k_two_reduced_rests_with_the_four_week_condition_met_stay_indeterminate(self):
        report = _report([(2 * DAY, 24 * 60), (9 * DAY, 24 * 60), (14 * DAY, 45 * 60), (21 * DAY, 45 * 60)])
        assert statuses(report, RULE_REST_COMPENSATION) == [STATUS_INDETERMINATE, STATUS_INDETERMINATE]


class TestCommissionGuidance:
    def test_l_more_than_two_reduced_rests_in_four_weeks_compensate_only_the_closest(self):
        report = _report(_GUIDE, end=43 * DAY)
        assert _comp(report) == []
        # The 24 h and 27 h rests are judged; the additional 24 h rest is not.
        assert _assessed(report) == 2

    def test_m_the_closest_reduced_rest_stays_owed_when_nothing_makes_it_up(self):
        # Without the 63 h block the 27 h rest of Saturday 20 January is still owed.
        report = _report(_GUIDE[:-1], end=43 * DAY)
        (finding,) = _comp(report)
        assert finding["start"] == "2024-01-20T18:00Z"
        assert finding["status"] == STATUS_INFRINGEMENT

    def test_n_a_late_reduced_rest_makes_the_extra_rests_of_its_week_additional(self):
        # A regular rest in week 0, a late 24 h rest (A), an extra 24 h rest (B) in the
        # same week, and another 24 h rest (C) in a later week. Three reduced rests in
        # four weeks: only the one closest to the deadline of each week is made up, so A
        # and C are judged and B, an extra rest of A's week, is not.
        report = _report([(0, 45 * 60), (8 * DAY + 12 * 60, 24 * 60), (10 * DAY, 24 * 60),
                          (22 * DAY, 24 * 60)], end=60 * DAY)
        assert [(f["start"], f["status"]) for f in _comp(report)] == [
            ("2024-01-09T12:00Z", STATUS_INFRINGEMENT),
            ("2024-01-23T00:00Z", STATUS_INFRINGEMENT)]
        assert _assessed(report) == 2

    def test_o_the_four_week_window_counts_calendar_weeks(self):
        # A on Sunday 14 January, B on Tuesday 6 February, C on Thursday 8 February: no
        # four consecutive calendar weeks hold all three (week 5 holds B and C, week 1
        # holds A), so B is still made up. A rolling 28-day window would wrongly see
        # three and exempt B.
        report = _report([(13 * DAY, 24 * 60), (31 * DAY, 45 * 60),
                          (36 * DAY + 12 * 60, 24 * 60), (38 * DAY, 24 * 60)], end=70 * DAY)
        assert [(f["start"], f["status"]) for f in _comp(report)] == [
            ("2024-01-14T00:00Z", STATUS_INFRINGEMENT),
            ("2024-02-06T12:00Z", STATUS_INFRINGEMENT),
            ("2024-02-08T00:00Z", STATUS_INFRINGEMENT)]
        assert _assessed(report) == 3

    def test_p_a_rest_spanning_two_weeks_counts_for_the_week_that_has_no_other(self):
        # S (Sunday 7 January 20:00, 30 h) is the only weekly rest of week 0, so it counts
        # there and not beside R in week 1 (art. 8(9)). Three reduced rests, one a week:
        # none is additional, so all three are judged. The filler rests are too short to
        # make up S, and R is a required rest, so S and R stay owed.
        report = _report([(6 * DAY + 20 * 60, 30 * 60), (12 * DAY, 24 * 60), (19 * DAY, 24 * 60)],
                         end=70 * DAY)
        assert _assessed(report) == 3
        assert [f["start"] for f in _comp(report)] == [
            "2024-01-07T20:00Z", "2024-01-13T00:00Z", "2024-01-20T00:00Z"]


#: Two reduced rests of 24 h and 27 h (21 h and 18 h short) before the rest that makes them up.
_TWO_REDUCED = [(5 * DAY, 45 * 60), (13 * DAY, 24 * 60), (20 * DAY, 27 * 60)]
_AFTER = [(30 * DAY, 45 * 60), (37 * DAY, 45 * 60), (44 * DAY, 45 * 60), (51 * DAY, 45 * 60)]


class TestOneRestForSeveralReductions:
    def test_q_the_commission_example_one_block_for_two_reductions(self):
        # Weeks 2 and 3 are compensated en bloc in week 4: 21 + 18 + 45 = 84 h. Week 3 also
        # holds an additional Wednesday rest.
        report = _report([(5 * DAY, 45 * 60), (13 * DAY, 24 * 60), (16 * DAY, 24 * 60),
                          (20 * DAY, 27 * 60), (25 * DAY, 84 * 60), (32 * DAY, 45 * 60),
                          (39 * DAY, 45 * 60), (46 * DAY, 45 * 60), (53 * DAY, 45 * 60),
                          (60 * DAY, 45 * 60)], end=70 * DAY)
        assert _comp(report) == []
        assert _assessed(report) == 2

    def test_q_two_reductions_and_one_84_hour_rest(self):
        report = _report(_TWO_REDUCED + [(22 * DAY, 84 * 60)] + _AFTER, end=60 * DAY)
        assert _comp(report) == []
        assert _assessed(report) == 2

    def test_r_a_block_that_holds_only_one_reduction_leaves_the_other(self):
        # 83 h gives 38 h beyond 45 h: one hour short of 21 + 18.
        rests = _TWO_REDUCED + [(22 * DAY, 83 * 60)] + _AFTER
        (finding,) = _comp(_report(rests, end=60 * DAY, transport="passenger"))
        assert finding["status"] == STATUS_INFRINGEMENT
        assert finding["start"] == "2024-01-21T00:00Z"      # the later of the two
        assert finding["limit"] == 27 * 60                  # 18 h missing plus 9 h
        assert finding["measured"] == 26 * 60               # 17 h left plus 9 h
        # Without a stated transport the two-consecutive-reduced derogation stays open.
        assert statuses(_report(rests, end=60 * DAY), RULE_REST_COMPENSATION) == [STATUS_INDETERMINATE]

    def test_s_the_nine_hours_count_once(self):
        # Two rests of 38 h are 7 h short each, more than a 14 h daily rest holds beyond
        # 9 h. A 23 h rest holds 14 h beyond 9 h: both.
        reduced = [(5 * DAY, 45 * 60), (13 * DAY, 38 * 60), (20 * DAY, 38 * 60)]
        assert _comp(_report(reduced + [(23 * DAY, 23 * 60)] + _AFTER, end=60 * DAY)) == []
        # 22 h holds 13 h beyond 9 h: only one of the two, and 6 h are left.
        (finding,) = _comp(_report(reduced + [(23 * DAY, 22 * 60)] + _AFTER, end=60 * DAY))
        assert (finding["measured"], finding["limit"]) == (15 * 60, 16 * 60)
