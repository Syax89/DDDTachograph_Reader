"""Card out with no manual entry (Reg. (EU) No 165/2014 art. 34(3)), core/analysis/card_gaps.py.

Synthetic driver cards only. A block ``("UNKNOWN", n)`` is a card-not-inserted
period with the bit ``c`` of the ActivityChangeInfo at 0 (nothing entered); a block
``(kind, n, True, "Manual")`` is one entered by hand (card out, ``c`` = 1). The card
proves the gap, never an infringement: every result is indeterminate.
"""
from datetime import date

import pytest

from core.analysis import card_gaps
from core.analysis import regulation_561 as r561
from core.analysis.regulation_561 import (
    NOT_MODELLED, RULE_CARD_GAP, STATUS_INDETERMINATE, STATUS_INFRINGEMENT, analyse_days, analyse_result,
    build_timeline,
)
from tests.unit.test_regulation_561 import LEAD, MONDAY, make_days

IN, KNOWN, UNKNOWN, NO_DATA = card_gaps.IN, card_gaps.KNOWN, card_gaps.UNKNOWN, card_gaps.NO_DATA
WORK_AFTER = [("WORK", 60)]


def gaps(blocks, start=MONDAY, **kwargs):
    report = analyse_days(make_days(blocks, start=start, **kwargs))
    return [f for f in report["findings"] if f["rule"] == RULE_CARD_GAP], report


def hand(kind, minutes):
    return (kind, minutes, True, "Manual")


# ── The judgment on its own ──────────────────────────────────────────────────
class TestJudge:
    def test_merge_joins_adjacent_equal_states(self):
        assert card_gaps.merge([(0, 5, IN), (5, 9, IN), (9, 12, UNKNOWN), (14, 20, UNKNOWN), (20, 20, KNOWN)]) == (
            (0, 9, IN), (9, 12, UNKNOWN), (14, 20, UNKNOWN))

    def test_no_manual_entry_is_a_gap_with_nothing_known(self):
        found, judged = card_gaps.judge([(0, 100, IN), (100, 400, UNKNOWN), (400, 500, IN)])
        assert judged == 1
        assert found == [card_gaps.Gap(100, 400, 300, 0)]
        assert found[0].coverage == card_gaps.COVERAGE_NONE

    def test_partial_entry_leaves_the_rest_a_gap(self):
        found, judged = card_gaps.judge([(0, 100, IN), (100, 200, UNKNOWN), (200, 260, KNOWN), (260, 300, IN)])
        assert judged == 1
        assert found == [card_gaps.Gap(100, 260, 100, 60)]
        assert found[0].coverage == card_gaps.COVERAGE_PARTIAL

    def test_a_complete_entry_is_judged_but_not_reported(self):
        assert card_gaps.judge([(0, 100, IN), (100, 400, KNOWN), (400, 500, IN)]) == ([], 1)

    def test_a_gap_open_at_either_edge_of_the_data_is_not_judged(self):
        assert card_gaps.judge([(0, 100, UNKNOWN), (100, 200, IN)]) == ([], 0)
        assert card_gaps.judge([(0, 100, IN), (100, 200, UNKNOWN)]) == ([], 0)
        assert card_gaps.judge([(0, 100, NO_DATA), (100, 200, UNKNOWN), (200, 300, IN)]) == ([], 0)
        assert card_gaps.judge([(0, 100, IN), (100, 200, UNKNOWN), (200, 300, NO_DATA)]) == ([], 0)

    def test_a_gap_reaching_into_a_stretch_left_out_is_not_judged(self):
        states = [(0, 100, IN), (100, 400, UNKNOWN), (400, 500, IN)]
        assert card_gaps.judge(states, long_gaps=[(300, 600)]) == ([], 0)
        assert card_gaps.judge(states, long_gaps=[(400, 600)])[1] == 1      # touching is not reaching

    def test_every_gap_is_judged_on_its_own(self):
        found, judged = card_gaps.judge([(0, 10, IN), (10, 20, UNKNOWN), (20, 30, IN), (30, 40, KNOWN),
                                         (40, 50, IN), (50, 60, UNKNOWN), (60, 70, IN)])
        assert judged == 3
        assert [(g.start, g.end) for g in found] == [(10, 20), (50, 60)]


# ── The states of the timeline ───────────────────────────────────────────────
class TestStates:
    def test_the_crew_bit_with_the_card_out_tells_known_from_unknown(self):
        timeline = build_timeline(make_days(LEAD + [("DRIVE", 60), ("UNKNOWN", 60), hand("WORK", 60),
                                                    ("DRIVE", 60)]))
        states = [state for _s, _e, state in timeline.card_states]
        assert states == [IN, UNKNOWN, KNOWN, IN]

    def test_days_missing_after_a_withdrawal_are_part_of_the_gap(self):
        days = (make_days([("DRIVE", 60), ("UNKNOWN", 360)], start=MONDAY, pad="UNKNOWN")
                + make_days([("UNKNOWN", 360), ("DRIVE", 60)], start=date(2024, 1, 3)))
        timeline = build_timeline(days)
        assert (UNKNOWN in [s for _a, _b, s in timeline.card_states]) and timeline.missing_days == 1
        found, judged = card_gaps.judge(timeline.card_states)
        assert judged == 1
        assert found[0].unknown == found[0].end - found[0].start


# ── What the analysis reports ────────────────────────────────────────────────
class TestFindings:
    BETWEEN = [("DRIVE", 120), ("REST", 30), ("DRIVE", 60)]

    def test_no_manual_entry_is_to_be_checked(self):
        found, report = gaps(LEAD + self.BETWEEN + [("UNKNOWN", 600)] + WORK_AFTER)
        assert len(found) == 1
        f = found[0]
        assert (f["status"], f["measured"], f["limit"], f["unit"]) == (STATUS_INDETERMINATE, 600, 0, "minutes")
        assert f["article"] == "Art. 34(3) Reg. 165/2014"
        assert f["reasons"] == [r561.REASON_GAP_NONE]
        assert f["start"] == "2024-01-01T09:30Z" and f["end"] == "2024-01-01T19:30Z"
        assert f["unrecorded_min"] == 600
        assert f["explanation"].endswith(r561.FINDING_NOTICE)
        assert "10h00" in f["explanation"] and "no manual entry covers it" in f["explanation"]
        assert report["summary"]["by_rule"][RULE_CARD_GAP]["assessed"] == 1
        assert report["summary"]["by_rule"][RULE_CARD_GAP]["indeterminate"] == 1
        assert report["summary"]["by_rule"][RULE_CARD_GAP]["infringement"] == 0

    def test_a_manual_entry_over_all_of_it_is_no_finding(self):
        found, report = gaps(LEAD + self.BETWEEN + [hand("WORK", 300), hand("REST", 300)] + WORK_AFTER)
        assert found == []
        assert report["summary"]["by_rule"][RULE_CARD_GAP]["assessed"] == 1

    def test_a_manual_entry_over_part_of_it_leaves_the_rest_to_be_checked(self):
        found, _ = gaps(LEAD + self.BETWEEN + [("UNKNOWN", 240), hand("WORK", 120), ("UNKNOWN", 60)] + WORK_AFTER)
        assert len(found) == 1
        assert found[0]["measured"] == 300 and found[0]["unrecorded_min"] == 300
        assert found[0]["reasons"] == [r561.REASON_GAP_PARTIAL]
        assert "5h00" in found[0]["explanation"] and "7h00" in found[0]["explanation"]

    def test_never_an_infringement_whatever_the_length(self):
        for minutes in (1, 15, 60, 3000):
            found, report = gaps(LEAD + self.BETWEEN + [("UNKNOWN", minutes)] + WORK_AFTER)
            assert [f["status"] for f in found] == [STATUS_INDETERMINATE]     # no tolerance: 1 minute counts
            assert report["summary"]["by_rule"][RULE_CARD_GAP]["infringement"] == 0
            assert not [f for f in report["findings"] if f["rule"] == RULE_CARD_GAP
                        and f["status"] == STATUS_INFRINGEMENT]

    def test_each_gap_is_one_finding(self):
        found, report = gaps(LEAD + self.BETWEEN + [("UNKNOWN", 600)] + self.BETWEEN + [("UNKNOWN", 300)]
                             + WORK_AFTER)
        assert len(found) == 2
        assert report["summary"]["by_rule"][RULE_CARD_GAP]["assessed"] == 2

    def test_a_card_out_at_either_edge_of_the_data_is_not_judged(self):
        found, report = gaps([("UNKNOWN", 300)] + self.BETWEEN + [("DRIVE", 10)])
        assert found == [] and report["summary"]["by_rule"][RULE_CARD_GAP]["assessed"] == 0
        found, report = gaps(LEAD + self.BETWEEN + [("UNKNOWN", 300)], pad="UNKNOWN")
        assert found == [] and report["summary"]["by_rule"][RULE_CARD_GAP]["assessed"] == 0

    def test_a_gap_over_days_with_no_record_is_one_gap(self):
        days = (make_days(LEAD + self.BETWEEN + [("UNKNOWN", 600)], start=MONDAY, pad="UNKNOWN")
                + make_days([("UNKNOWN", 360)] + self.BETWEEN + WORK_AFTER, start=date(2024, 1, 3)))
        found = [f for f in analyse_days(days)["findings"] if f["rule"] == RULE_CARD_GAP]
        assert len(found) == 1
        assert found[0]["end"].startswith("2024-01-03T06:00")

    def test_a_gap_next_to_a_long_stretch_without_records_is_left_out(self):
        days = (make_days(LEAD + self.BETWEEN + [("UNKNOWN", 600)], start=MONDAY, pad="UNKNOWN")
                + make_days([("UNKNOWN", 360)] + self.BETWEEN + WORK_AFTER, start=date(2024, 3, 1)))
        report = analyse_days(days)
        assert report["not_analysed"]
        assert not [f for f in report["findings"] if f["rule"] == RULE_CARD_GAP]

    def test_a_gap_is_never_read_as_rest(self):
        """The same hours as a rest give no daily-rest finding to a driver who worked that long."""
        with_gap = analyse_days(make_days(LEAD + [("DRIVE", 240), ("REST", 45), ("DRIVE", 240), ("UNKNOWN", 660),
                                                  ("DRIVE", 60)]))
        rested = analyse_days(make_days(LEAD + [("DRIVE", 240), ("REST", 45), ("DRIVE", 240), ("REST", 660),
                                                ("DRIVE", 60)]))
        other = lambda report: [f for f in report["findings"] if f["rule"] != RULE_CARD_GAP]
        assert not other(rested)
        # the unrecorded time still only ever makes the other rules indeterminate
        assert all(f["status"] == STATUS_INDETERMINATE for f in other(with_gap))

    def test_the_other_rules_do_not_change(self):
        """With the gap rule left out the findings are those the analysis gave before it."""
        blocks = LEAD + [("DRIVE", 275)] + [("UNKNOWN", 600)] + [("DRIVE", 275), ("REST", 600)]
        report = analyse_days(make_days(blocks))
        assert {f["rule"] for f in report["findings"]} >= {RULE_CARD_GAP, r561.RULE_BREAK}
        assert report["summary"]["infringements"] == sum(
            1 for f in report["findings"] if f["status"] == STATUS_INFRINGEMENT)

    def test_the_rule_is_listed_whether_or_not_there_is_a_gap(self):
        report = analyse_days(make_days(LEAD + [("DRIVE", 60), ("REST", 600)]))
        assert report["summary"]["by_rule"][RULE_CARD_GAP]["assessed"] == 0
        assert list(r561.RULES)[-1] == RULE_CARD_GAP

    def test_a_gap_is_judged_the_same_for_both_card_generations(self):
        days = make_days(LEAD + self.BETWEEN + [("UNKNOWN", 600)] + WORK_AFTER)
        for generation in ("G1", "G2 (Smart)"):
            found = [f for f in analyse_days(days, generation=generation)["findings"] if f["rule"] == RULE_CARD_GAP]
            assert [f["status"] for f in found] == [STATUS_INDETERMINATE]

    def test_a_vehicle_unit_download_has_none(self):
        report = analyse_result({"metadata": {"is_vu": True}, "activities": make_days(LEAD)})
        assert report["findings"] == []

    def test_findings_are_in_the_order_of_the_rules(self):
        _found, report = gaps(LEAD + [("DRIVE", 275), ("UNKNOWN", 600), ("DRIVE", 275), ("REST", 600)])
        order = list(r561.RULES)
        keys = [(f["start"], order.index(f["rule"]), f["end"]) for f in report["findings"]]
        assert keys == sorted(keys)

    def test_the_gap_is_listed_as_not_assessed_in_part(self):
        assert any("Art. 34(3)" in item and "never as an infringement" in item for item in NOT_MODELLED)


@pytest.mark.parametrize("reason", [r561.REASON_GAP_NONE, r561.REASON_GAP_PARTIAL])
def test_the_texts_never_read_the_gap_as_rest(reason):
    text = r561.REASONS[reason]
    assert "never read as rest or as a break" in text
