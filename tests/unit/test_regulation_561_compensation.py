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

    def test_b_a_24_hour_rest_before_the_deadline_makes_it_up(self):
        report = _report([REDUCED_30, (10 * DAY, 24 * 60)])
        assert _comp(report) == []
        assert _assessed(report) == 1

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

    def test_h_two_reductions_and_one_sufficient_block_is_one_infringement_in_passenger_transport(self):
        second = (5 * DAY, 30 * 60)                  # Saturday 6 January, also 30 h
        report = _report([REDUCED_30, second, (10 * DAY, 60 * 60)], transport="passenger")
        (finding,) = _comp(report)
        assert finding["status"] == STATUS_INFRINGEMENT
        assert finding["start"] == "2024-01-06T00:00Z"

    def test_h_two_consecutive_reductions_without_transport_are_indeterminate(self):
        second = (5 * DAY, 30 * 60)
        report = _report([REDUCED_30, second, (10 * DAY, 60 * 60)])
        assert statuses(report, RULE_REST_COMPENSATION) == [STATUS_INDETERMINATE]
        assert _comp(report, STATUS_INFRINGEMENT) == []

    def test_regular_rests_only_assess_nothing(self):
        report = _report([(2 * DAY, 45 * 60)])
        assert _comp(report) == []
        assert _assessed(report) == 0

    def test_a_rest_spanning_two_weeks_takes_the_later_week_deadline(self):
        # Sunday 7 January 20:00 for 30 h: ends Tuesday 9 January, in week 1.
        # The later week gives the deadline Monday 5 February, not 29 January.
        spanning = (6 * DAY + 20 * 60, 30 * 60)
        assert _comp(_report([spanning, (31 * DAY, 24 * 60)], end=40 * DAY)) == []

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
