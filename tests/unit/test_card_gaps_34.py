"""Card out with no manual entry (Reg. (EU) No 165/2014 art. 34(3)), core/analysis/card_gaps.py.

Synthetic driver cards only. The gaps are information, ``report["card_gaps"]``:
never a finding, in no count and with no effect on the verdict. A block ``("UNKNOWN", n)`` is a card-not-inserted
period with the bit ``c`` of the ActivityChangeInfo at 0 (nothing entered); a block
``(kind, n, True, "Manual")`` is one entered by hand (card out, ``c`` = 1). The card
proves the gap, never an infringement.
"""
from datetime import date

from core.analysis import card_gaps
from core.analysis import regulation_561 as r561
from core.analysis.regulation_561 import (
    CARD_GAP_ARTICLE, CARD_GAP_KIND, NOT_MODELLED, STATUS_INDETERMINATE, STATUS_INFRINGEMENT, analyse_days,
    analyse_result, build_timeline,
)
from tests.unit.test_regulation_561 import LEAD, MONDAY, make_days

IN, KNOWN, UNKNOWN, NO_DATA = card_gaps.IN, card_gaps.KNOWN, card_gaps.UNKNOWN, card_gaps.NO_DATA
WORK_AFTER = [("WORK", 60)]


def gaps(blocks, start=MONDAY, **kwargs):
    """``(items of report["card_gaps"], report)``."""
    report = analyse_days(make_days(blocks, start=start, **kwargs))
    return report["card_gaps"]["items"], report


def without_gaps(report):
    """What the analysis says of everything but the card-out periods."""
    return {key: value for key, value in report.items() if key != "card_gaps"}


def hand(kind, minutes):
    return (kind, minutes, True, "Manual")


# ── The judgment on its own ──────────────────────────────────────────────────
class TestJudge:
    def test_merge_joins_adjacent_equal_states(self):
        assert card_gaps.merge([(0, 5, IN), (5, 9, IN), (9, 12, UNKNOWN), (14, 20, UNKNOWN), (20, 20, KNOWN)]) == (
            (0, 9, IN), (9, 12, UNKNOWN), (14, 20, UNKNOWN))

    def test_no_manual_entry_is_a_gap_with_nothing_known(self):
        found, examined = card_gaps.examine([(0, 100, IN), (100, 400, UNKNOWN), (400, 500, IN)])
        assert examined == 1
        assert found == [card_gaps.Gap(100, 400, 300, 0)]
        assert found[0].coverage == card_gaps.COVERAGE_NONE

    def test_partial_entry_leaves_the_rest_a_gap(self):
        found, examined = card_gaps.examine([(0, 100, IN), (100, 200, UNKNOWN), (200, 260, KNOWN), (260, 300, IN)])
        assert examined == 1
        assert found == [card_gaps.Gap(100, 260, 100, 60)]
        assert found[0].coverage == card_gaps.COVERAGE_PARTIAL

    def test_a_complete_entry_is_examined_but_not_reported(self):
        assert card_gaps.examine([(0, 100, IN), (100, 400, KNOWN), (400, 500, IN)]) == ([], 1)

    def test_a_gap_open_at_either_edge_of_the_data_is_not_examined(self):
        assert card_gaps.examine([(0, 100, UNKNOWN), (100, 200, IN)]) == ([], 0)
        assert card_gaps.examine([(0, 100, IN), (100, 200, UNKNOWN)]) == ([], 0)
        assert card_gaps.examine([(0, 100, NO_DATA), (100, 200, UNKNOWN), (200, 300, IN)]) == ([], 0)
        assert card_gaps.examine([(0, 100, IN), (100, 200, UNKNOWN), (200, 300, NO_DATA)]) == ([], 0)

    def test_a_gap_reaching_into_a_stretch_left_out_is_not_examined(self):
        states = [(0, 100, IN), (100, 400, UNKNOWN), (400, 500, IN)]
        assert card_gaps.examine(states, long_gaps=[(300, 600)]) == ([], 0)
        assert card_gaps.examine(states, long_gaps=[(400, 600)])[1] == 1      # touching is not reaching

    def test_every_gap_is_examined_on_its_own(self):
        found, examined = card_gaps.examine([(0, 10, IN), (10, 20, UNKNOWN), (20, 30, IN), (30, 40, KNOWN),
                                         (40, 50, IN), (50, 60, UNKNOWN), (60, 70, IN)])
        assert examined == 3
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
        found, examined = card_gaps.examine(timeline.card_states)
        assert examined == 1
        assert found[0].unknown == found[0].end - found[0].start


# ── The withdrawal record and a manual entry written over it ─────────────────
class TestWithdrawalOverwritten:
    """The withdrawal is written with ``c`` = 0 (UNKNOWN); an entry by hand can then replace it.

    A record at the same minute as the withdrawal, written later, owns the
    segment: the parser reads each record by its own ``c``.
    """

    BLOCKS = LEAD + [("DRIVE", 120), ("UNKNOWN", 600), ("WORK", 60)]

    def overwrite(self, *, at_minute=None):
        days = make_days(self.BLOCKS)
        changes = days[0]["changes"]
        withdrawal = next(c for c in changes if c["card_inserted"] is False)
        minute = withdrawal["time"] if at_minute is None else at_minute
        entry = {"time": minute, "activity": "WORK", "slot": "First", "crew": True, "card_inserted": False}
        changes.insert(changes.index(withdrawal) + 1, entry)
        return days

    def test_the_withdrawal_alone_is_a_gap(self):
        report = analyse_days(make_days(self.BLOCKS))
        (item,) = report["card_gaps"]["items"]
        assert item["card_out_min"] == 600 and item["uncovered_min"] == 600 and item["coverage"] == "none"

    def test_an_entry_by_hand_written_over_the_withdrawal_leaves_no_gap(self):
        days = self.overwrite()
        timeline = build_timeline(days)
        assert [state for _s, _e, state in timeline.card_states if state != NO_DATA][:3] == [IN, KNOWN, IN]
        report = analyse_days(days)
        assert report["card_gaps"]["items"] == [] and report["card_gaps"]["examined"] == 1

    def test_an_entry_by_hand_that_starts_later_leaves_the_time_before_it_a_gap(self):
        days = self.overwrite()
        withdrawal = next(c for c in days[0]["changes"] if c["card_inserted"] is False)
        hour, minute = map(int, withdrawal["time"].split(":"))
        entry = next(c for c in days[0]["changes"] if c["crew"] and c["card_inserted"] is False)
        entry["time"] = f"{hour + 1:02d}:{minute:02d}"
        (item,) = analyse_days(days)["card_gaps"]["items"]
        assert item["coverage"] == "partial" and item["uncovered_min"] == 60 and item["card_out_min"] == 600


# ── What the analysis reports ────────────────────────────────────────────────
class TestReport:
    BETWEEN = [("DRIVE", 120), ("REST", 30), ("DRIVE", 60)]

    def test_no_manual_entry_is_one_period_of_information(self):
        items, report = gaps(LEAD + self.BETWEEN + [("UNKNOWN", 600)] + WORK_AFTER)
        (item,) = items
        assert item == {"kind": CARD_GAP_KIND, "article": CARD_GAP_ARTICLE, "start": "2024-01-01T09:30Z",
                        "end": "2024-01-01T19:30Z", "card_out_min": 600, "uncovered_min": 600, "coverage": "none"}
        info = report["card_gaps"]
        assert (info["kind"], info["article"], info["count"], info["examined"], info["uncovered_min"]) == (
            "gap", "Art. 34(3) Reg. 165/2014", 1, 1, 600)
        assert info["note"] == r561.CARD_GAP_NOTE and "not an infringement" in info["note"]

    def test_a_manual_entry_over_all_of_it_is_no_period(self):
        items, report = gaps(LEAD + self.BETWEEN + [hand("WORK", 300), hand("REST", 300)] + WORK_AFTER)
        assert items == [] and report["card_gaps"]["count"] == 0 and report["card_gaps"]["examined"] == 1

    def test_a_manual_entry_over_part_of_it_leaves_the_rest(self):
        items, report = gaps(LEAD + self.BETWEEN + [("UNKNOWN", 240), hand("WORK", 120), ("UNKNOWN", 60)] + WORK_AFTER)
        (item,) = items
        assert (item["coverage"], item["card_out_min"], item["uncovered_min"]) == ("partial", 420, 300)
        assert report["card_gaps"]["uncovered_min"] == 300

    def test_it_is_in_no_count_and_no_finding(self):
        """Not a finding, not a rule, not a count: the verdict is the one the analysis gives without it."""
        for minutes in (1, 15, 60, 3000):
            items, report = gaps(LEAD + self.BETWEEN + [("UNKNOWN", minutes)] + WORK_AFTER)
            assert len(items) == 1                                       # no tolerance: 1 minute counts
            assert not [f for f in report["findings"] if f.get("article") == CARD_GAP_ARTICLE]
            assert CARD_GAP_ARTICLE not in [v["article"] for v in report["summary"]["by_rule"].values()]
            assert not [f for f in report["findings"] if "card out" in f["explanation"].lower()
                        and f["status"] == STATUS_INFRINGEMENT]

    def test_the_summary_and_the_findings_are_those_of_the_card_without_the_gap(self):
        """A card out with nothing entered changes no count: only ``card_gaps`` is new."""
        blocks = LEAD + [("DRIVE", 275)] + [("UNKNOWN", 600)] + [("DRIVE", 275), ("REST", 600)]
        report = analyse_days(make_days(blocks))
        assert report["card_gaps"]["count"] == 1
        assert report["summary"]["infringements"] == sum(
            1 for f in report["findings"] if f["status"] == STATUS_INFRINGEMENT)
        assert report["summary"]["indeterminate"] == sum(
            1 for f in report["findings"] if f["status"] == STATUS_INDETERMINATE)
        assert "card_gap_not_entered" not in r561.RULES
        assert sum(v["indeterminate"] for v in report["summary"]["by_rule"].values()) == report["summary"][
            "indeterminate"]

    def test_the_same_card_with_and_without_the_gap_gives_the_same_counts(self):
        """A card out for the night, entered or not: the results are the same."""
        entered = analyse_days(make_days(LEAD + [("DRIVE", 240), ("REST", 45), ("DRIVE", 240), hand("REST", 660),
                                                 ("DRIVE", 60)]))
        left = analyse_days(make_days(LEAD + [("DRIVE", 240), ("REST", 45), ("DRIVE", 240), ("UNKNOWN", 660),
                                              ("DRIVE", 60)]))
        assert entered["card_gaps"]["count"] == 0 and left["card_gaps"]["count"] == 1
        # unrecorded time still makes the other rules indeterminate, as before this entry existed
        assert all(f["status"] == STATUS_INDETERMINATE for f in left["findings"])

    def test_each_period_is_one_item_in_time_order(self):
        items, report = gaps(LEAD + self.BETWEEN + [("UNKNOWN", 600)] + self.BETWEEN + [("UNKNOWN", 300)]
                             + WORK_AFTER)
        assert [i["card_out_min"] for i in items] == [600, 300]
        assert [i["start"] for i in items] == sorted(i["start"] for i in items)
        assert report["card_gaps"]["count"] == 2 and report["card_gaps"]["examined"] == 2

    def test_a_card_out_at_either_edge_of_the_data_is_not_examined(self):
        items, report = gaps([("UNKNOWN", 300)] + self.BETWEEN + [("DRIVE", 10)])
        assert items == [] and report["card_gaps"]["examined"] == 0
        items, report = gaps(LEAD + self.BETWEEN + [("UNKNOWN", 300)], pad="UNKNOWN")
        assert items == [] and report["card_gaps"]["examined"] == 0

    def test_a_gap_over_days_with_no_record_is_one_period(self):
        days = (make_days(LEAD + self.BETWEEN + [("UNKNOWN", 600)], start=MONDAY, pad="UNKNOWN")
                + make_days([("UNKNOWN", 360)] + self.BETWEEN + WORK_AFTER, start=date(2024, 1, 3)))
        (item,) = analyse_days(days)["card_gaps"]["items"]
        assert item["end"].startswith("2024-01-03T06:00")

    def test_a_gap_next_to_a_long_stretch_without_records_is_left_out(self):
        days = (make_days(LEAD + self.BETWEEN + [("UNKNOWN", 600)], start=MONDAY, pad="UNKNOWN")
                + make_days([("UNKNOWN", 360)] + self.BETWEEN + WORK_AFTER, start=date(2024, 3, 1)))
        report = analyse_days(days)
        assert report["not_analysed"]
        assert report["card_gaps"]["items"] == []

    def test_a_gap_is_never_read_as_rest(self):
        """The same hours as a rest give a daily-rest finding that a rest of that length does not."""
        with_gap = analyse_days(make_days(LEAD + [("DRIVE", 240), ("REST", 45), ("DRIVE", 240), ("UNKNOWN", 660),
                                                  ("DRIVE", 60)]))
        rested = analyse_days(make_days(LEAD + [("DRIVE", 240), ("REST", 45), ("DRIVE", 240), ("REST", 660),
                                                ("DRIVE", 60)]))
        assert not rested["findings"] and rested["card_gaps"]["count"] == 0
        assert all(f["status"] == STATUS_INDETERMINATE for f in with_gap["findings"])
        assert with_gap["card_gaps"]["count"] == 1

    def test_a_gap_is_examined_the_same_for_both_card_generations(self):
        days = make_days(LEAD + self.BETWEEN + [("UNKNOWN", 600)] + WORK_AFTER)
        for generation in ("G1", "G2 (Smart)"):
            report = analyse_days(days, generation=generation)
            assert report["card_gaps"]["count"] == 1
            assert without_gaps(report)["summary"]["infringements"] == 0

    def test_a_vehicle_unit_download_has_none(self):
        report = analyse_result({"metadata": {"is_vu": True}, "activities": make_days(LEAD)})
        assert report["findings"] == [] and "card_gaps" not in report

    def test_the_text_report_lists_them_apart_from_the_results(self):
        report = analyse_result({"metadata": {}, "activities": make_days(
            LEAD + self.BETWEEN + [("UNKNOWN", 600)] + WORK_AFTER)})
        text = "\n".join(r561.format_report(report))
        assert "[INFORMATION] Art. 34(3) Reg. 165/2014: 1 period(s)" in text
        assert "2024-01-01T09:30Z -> 2024-01-01T19:30Z: card out 10h00, 10h00 not entered" in text
        assert "[INDETERMINATE] Art. 34(3)" not in text and "[INFRINGEMENT] Art. 34(3)" not in text
        assert "Indeterminate: 0" in text

    def test_the_text_report_is_silent_with_no_period(self):
        report = analyse_result({"metadata": {}, "activities": make_days(LEAD + [("DRIVE", 60), ("REST", 600)])})
        assert "[INFORMATION]" not in "\n".join(r561.format_report(report))

    def test_the_gap_is_listed_as_not_assessed_in_part(self):
        item = next(i for i in NOT_MODELLED if "Art. 34(3)" in i)
        assert "not a finding" in item and "not proof of rest or break" in item
        assert "The authorisation for a withdrawal" in item and "the withdrawal itself is" in item
        assert "authorised to make" not in item


def test_the_note_never_reads_the_gap_as_rest():
    assert "not an infringement" in r561.CARD_GAP_NOTE
    assert "not proof of rest or a break" in r561.CARD_GAP_NOTE
    assert "read as rest in the favourable reading" in r561.CARD_GAP_NOTE
