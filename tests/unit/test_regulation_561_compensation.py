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

    def test_h_an_extra_reduced_rest_in_the_same_week_is_not_compensated(self):
        # Two reduced rests in week 0: the one closest to the six-day deadline
        # (Saturday) is the week's weekly rest; the earlier one is additional and
        # needs no compensation (Commission Q&A on art. 8(6)). The 60 h block in
        # week 1 gives 15 h beyond 45 h, exactly what the Saturday rest owes.
        second = (5 * DAY, 30 * 60)                  # Saturday 6 January, also 30 h
        report = _report([REDUCED_30, second, (10 * DAY, 60 * 60)])
        assert _comp(report) == []
        assert _assessed(report) == 1

    def test_i_extra_reduced_rest_beside_a_regular_rest_needs_no_compensation(self):
        # Week 0: a 45 h regular rest and an additional 24 h rest before the next
        # regular rest. Week 1: a 45 h regular rest. Week 2: a 27 h reduced rest
        # (owes 18 h). Week 3: a 63 h block, whose 18 h beyond 45 h make up the
        # week-2 reduction. The additional 24 h rest is not a reduction of the
        # week's weekly rest and must not be reported (Commission Q&A on art. 8(6)).
        report = _report([(0, 45 * 60), (2 * DAY, 24 * 60), (7 * DAY, 45 * 60),
                          (14 * DAY, 27 * 60), (20 * DAY, 63 * 60),
                          (28 * DAY, 45 * 60), (35 * DAY, 45 * 60)], end=44 * DAY)
        assert _comp(report) == []
        assert _assessed(report) == 1

    def test_regular_rests_only_assess_nothing(self):
        report = _report([(2 * DAY, 45 * 60)])
        assert _comp(report) == []
        assert _assessed(report) == 0

    def test_j_an_extra_reduced_rest_does_not_make_a_derogation_pair(self):
        # Two reduced rests in week 0, no compensation. Only the later one counts;
        # the earlier is additional, so this is not "two consecutive reduced weekly
        # rests" of art. 8(6) and the finding is an infringement, not indeterminate.
        second = (5 * DAY, 30 * 60)
        report = _report([REDUCED_30, second])
        (finding,) = _comp(report)
        assert finding["status"] == STATUS_INFRINGEMENT
        assert finding["start"] == "2024-01-06T00:00Z"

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


class TestCompensationMatching:
    def test_i_the_order_of_rests_does_not_decide_which_reduction_is_made_up(self):
        # A (36 h, owes 9 h) comes first; B (24 h, owes 21 h) is the second reduction.
        # X (66 h, gives 21 h) is the first rest A could take; Y (20 h, gives 11 h) fits
        # A only. Taking X for A leaves B short; the matching gives Y to A and X to B.
        report = _report([(2 * DAY, 36 * 60), (9 * DAY, 24 * 60), (11 * DAY, 66 * 60), (17 * DAY, 20 * 60)])
        assert _comp(report) == []
        assert _assessed(report) == 2

    def test_i_an_unmatched_reduction_is_still_reported_when_there_are_too_few_rests(self):
        report = _report([(2 * DAY, 36 * 60), (9 * DAY, 24 * 60), (11 * DAY, 66 * 60)])
        (finding,) = _comp(report, STATUS_INFRINGEMENT)
        assert finding["start"] == "2024-01-10T00:00Z"

    def test_j_a_rest_that_makes_up_a_reduction_is_not_counted_as_a_weekly_rest(self):
        # The 24 h rest on Friday 5 January makes up the 30 h reduction (15 h owed). It is no
        # weekly rest any more, so the two weeks from 1 January have one weekly rest left.
        report = _report([REDUCED_30, (4 * DAY, 24 * 60), (5 * DAY + 12 * 60, 45 * 60)])
        assert _comp(report) == []
        two_weeks = {f["start"]: f["measured"] for f in findings(report, "weekly_rests_two_weeks",
                                                                  STATUS_INFRINGEMENT)}
        # With the 24 h rest counted, the two weeks from 8 January would have had two.
        assert two_weeks["2024-01-08T00:00Z"] == 1

    def test_k_two_reduced_rests_with_a_failing_four_week_condition_are_infringements(self):
        # Only two weekly rests in four weeks, both reduced: the card contradicts the
        # condition of the two-consecutive-reduced derogation (art. 8(6) third subparagraph).
        report = _report([(2 * DAY, 24 * 60), (9 * DAY, 24 * 60)])
        assert statuses(report, RULE_REST_COMPENSATION) == [STATUS_INFRINGEMENT, STATUS_INFRINGEMENT]

    def test_k_two_reduced_rests_with_the_four_week_condition_met_stay_indeterminate(self):
        report = _report([(2 * DAY, 24 * 60), (9 * DAY, 24 * 60), (14 * DAY, 45 * 60), (21 * DAY, 45 * 60)])
        assert statuses(report, RULE_REST_COMPENSATION) == [STATUS_INDETERMINATE, STATUS_INDETERMINATE]
