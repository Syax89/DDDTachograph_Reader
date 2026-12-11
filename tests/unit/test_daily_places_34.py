"""Country at the start and end of the daily working period (Reg. 165/2014 art. 34(7)).

Synthetic driver cards only. Every scenario puts the period under test between
two dummy periods whose countries are on the card, so that the edges of the
data do not touch it:

    dummy period (day 0) | rest | PERIOD UNDER TEST (from day 1, 06:00) | 11 h rest | dummy period

Minutes count from 00:00 UTC of the first day.
"""
import struct
from datetime import date, datetime, timedelta, timezone

import pytest

from core.analysis import daily_places
from core.analysis.period_report import build_period_report
from core.analysis.regulation_561 import (
    NOT_MODELLED, PLACE_RULES, RULE_PLACE_END, RULE_PLACE_START, STATUS_INDETERMINATE,
    STATUS_INFRINGEMENT, analyse_result,
)
from core.decoders.card_ef import parse_g1_places, parse_g1_vehicles_used
from tests.unit.test_regulation_561 import make_days

#: A Monday before the first smart tachograph (15 June 2019).
MONDAY = date(2017, 1, 2)
#: A Monday after it.
SMART_ERA = date(2023, 1, 2)
#: Start of the period under test: day 1, 06:00.
T = 1440 + 360
BEGIN, END, BEGIN_ASSUMED, END_ASSUMED, BEGIN_GNSS = 0, 1, 4, 5, 6
HEAD = [("WORK", 60), ("REST", T - 60)]
DAY_SHIFT = [("DRIVE", 240), ("REST", 45), ("DRIVE", 240)]          # 525 min

INFRINGEMENT: tuple[str, list[str]] = (STATUS_INFRINGEMENT, [])
BOTH_PROVEN = {RULE_PLACE_START: INFRINGEMENT, RULE_PLACE_END: INFRINGEMENT}


def doubt(*reasons):
    return STATUS_INDETERMINATE, list(reasons)


def both(*reasons):
    return {RULE_PLACE_START: doubt(*reasons), RULE_PLACE_END: doubt(*reasons)}


def iso(minute, start=MONDAY):
    when = datetime(start.year, start.month, start.day, tzinfo=timezone.utc) + timedelta(minutes=minute)
    return when.isoformat()


def entry(minute, type_code, start=MONDAY, **extra):
    return {"timestamp": iso(minute, start), "type_code": type_code, **extra}


def card(blocks, entries, start=MONDAY, *, recorded_until=None, coverage=None, generation="G1",
         conditions=(), **extra):
    """A parsed card download. ``entries`` are ``(minute, type_code)`` pairs."""
    return {
        "metadata": {"generation": generation},
        "driver": {"card_number": "SYNTHETIC0000001", "surname": "TEST", "firstname": "DRIVER"},
        "activities": make_days(blocks, start, recorded_until=recorded_until),
        "places": [entry(m, code, start) for m, code in entries],
        "places_coverage": coverage if coverage is not None else
        [{"application": "G1", "slots": 112, "empty_slots": 50, "oldest_entry": iso(0, start), "unreadable": []}],
        "specific_conditions": list(conditions),
        **extra,
    }


def framed(period, entries=(), start=MONDAY, **kwargs):
    """``period`` (blocks from day 1, 06:00) between the two dummy periods, which have their countries."""
    length = sum(block[1] for block in period)
    tail = T + length + 660
    dummies = [(0, BEGIN), (60, END), (tail, BEGIN), (tail + 60, END)]
    return card(HEAD + period + [("REST", 660), ("WORK", 60)], dummies + list(entries), start,
                recorded_until=_clock(tail + 60), **kwargs)


def _clock(minute):
    return f"{minute % 1440 // 60:02d}:{minute % 1440 % 60:02d}" if minute % 1440 else "24:00"


def overwritten():
    """A provisional end entry (Annex IC requirement 59): a later located end, no begin in between."""
    use = [{"start": iso(0, SMART_ERA), "end": iso(60, SMART_ERA)}]
    sessions = use + [{"start": iso(T, SMART_ERA), "end": iso(T + 2000, SMART_ERA)}]
    later = T + 525 + 660 + 30
    result = framed(DAY_SHIFT, [(T, BEGIN)], start=SMART_ERA, generation="G2",
                    g2_vehicle_use=use, vehicle_sessions=sessions,
                    coverage=[{"application": "G2", "empty_slots": 50, "oldest_entry": iso(0, SMART_ERA),
                               "unreadable": []}])
    result["places"] = [p for p in result["places"] if p["timestamp"] != iso(T + 1185, SMART_ERA)]
    result["places"].append(entry(later + 30, END, SMART_ERA, latitude=52.0, longitude=21.0))
    return result


def places(result):
    return [f for f in analyse_result(result)["findings"] if f["rule"] in PLACE_RULES]


def outcome(result):
    """``{rule: (status, reasons)}``; fails on two findings of one rule."""
    found = places(result)
    out = {f["rule"]: (f["status"], f["reasons"]) for f in found}
    assert len(out) == len(found), found
    return out


def assessed(result):
    return analyse_result(result)["summary"]["by_rule"][RULE_PLACE_START]["assessed"]


# ── The rule ─────────────────────────────────────────────────────────────────
class TestRule:
    def test_no_country_at_all_is_an_infringement_on_both_sides(self):
        start, end = places(framed(DAY_SHIFT))
        assert (start["rule"], end["rule"]) == (RULE_PLACE_START, RULE_PLACE_END)
        for f in (start, end):
            assert f["status"] == STATUS_INFRINGEMENT
            assert f["article"] == "Art. 34(7) Reg. 165/2014"
            assert (f["measured"], f["limit"], f["unit"], f["reasons"]) == (0, 1, "entries", [])
            assert (f["start"], f["end"]) == ("2017-01-03T06:00Z", "2017-01-03T14:45Z")
            assert "gravity" not in f
        assert assessed(framed(DAY_SHIFT)) == 3

    def test_both_countries_entered(self):
        assert outcome(framed(DAY_SHIFT, [(T, BEGIN), (T + 525, END)])) == {}

    def test_manual_menu_entries_count(self):
        assert outcome(framed(DAY_SHIFT, [(T, 2), (T + 525, 3)])) == {}

    @pytest.mark.parametrize("given, missing", [(BEGIN, RULE_PLACE_END), (END, RULE_PLACE_START)])
    def test_one_side_only(self, given, missing):
        at = T if given == BEGIN else T + 525
        assert outcome(framed(DAY_SHIFT, [(at, given)])) == {missing: INFRINGEMENT}

    def test_entry_up_to_an_hour_inside_the_period_counts(self):
        assert outcome(framed(DAY_SHIFT, [(T + 60, BEGIN), (T + 465, END)])) == {}

    def test_entry_further_inside_the_period_is_a_doubt(self):
        assert outcome(framed(DAY_SHIFT, [(T + 61, BEGIN), (T + 464, END)])) == both("place_entry_elsewhere")

    def test_entry_during_the_rest_around_the_period_counts(self):
        assert outcome(framed(DAY_SHIFT, [(T - 300, BEGIN), (T + 525 + 300, END)])) == {}

    def test_entry_assumed_by_the_tachograph_is_a_doubt(self):
        found = outcome(framed(DAY_SHIFT, [(T, BEGIN_ASSUMED), (T + 525, END_ASSUMED)]))
        assert found == both("place_entry_elsewhere")

    def test_end_entry_of_the_next_period_is_not_borrowed(self):
        # The next period lasts 30 minutes: its end entry is within an hour of its start.
        blocks = HEAD + DAY_SHIFT + [("REST", 660), ("WORK", 30)]
        next_start = T + 1185
        entries = [(0, BEGIN), (60, END), (T, BEGIN), (next_start, BEGIN), (next_start + 30, END)]
        result = card(blocks, entries, recorded_until=_clock(next_start + 30))
        assert outcome(result) == {RULE_PLACE_END: INFRINGEMENT}

    def test_nothing_judged_before_2_march_2015(self):
        result = framed(DAY_SHIFT, start=date(2014, 1, 6))
        assert outcome(result) == {} and assessed(result) == 0

    def test_file_without_a_place_buffer_lists_no_rule(self):
        result = framed(DAY_SHIFT)
        del result["places_coverage"]
        report = analyse_result(result)
        assert not set(PLACE_RULES) & set(report["summary"]["by_rule"])
        assert not [f for f in report["findings"] if f["rule"] in PLACE_RULES]

    def test_rest_only_card_is_not_judged(self):
        assert assessed(card([("REST", 4320)], [])) == 0

    def test_border_crossings_are_declared_not_checked(self):
        assert any("after crossing a border" in item.replace("  ", " ") for item in NOT_MODELLED)


class TestDoubts:
    def test_period_without_driving(self):
        assert outcome(framed([("WORK", 300)])) == both("place_no_driving")

    def test_period_with_only_availability(self):
        result = framed([("AVAILABLE", 300)])
        assert outcome(result) == both("place_no_driving")
        assert assessed(result) == 3
        assert outcome(framed([("AVAILABLE", 300)], [(T, BEGIN), (T + 300, END)])) == {}

    @pytest.mark.parametrize("start", [MONDAY, SMART_ERA])
    def test_availability_without_a_country_is_never_an_infringement(self, start):
        for period in ([("AVAILABLE", 1)], [("AVAILABLE", 1500)], [("AVAILABLE", 100), ("REST", 30), ("AVAILABLE", 100)]):
            found = places(framed(period, start=start))
            assert [f["status"] for f in found] == [STATUS_INDETERMINATE] * 2, period

    def test_out_of_scope_driving(self):
        conditions = [{"timestamp": iso(T + 10), "type_code": 1}, {"timestamp": iso(T + 200), "type_code": 2}]
        assert outcome(framed(DAY_SHIFT, conditions=conditions)) == both("place_out_of_scope")

    def test_unrecorded_time_before_the_period(self):
        blocks = [("WORK", 60), ("REST", 600), ("UNKNOWN", T - 660)] + DAY_SHIFT + [("REST", 660), ("WORK", 60)]
        result = card(blocks, [(0, BEGIN), (60, END), (T + 1185, BEGIN), (T + 1245, END)],
                      recorded_until=_clock(T + 1245))
        assert outcome(result) == {RULE_PLACE_START: doubt("place_boundary"), RULE_PLACE_END: INFRINGEMENT}

    def test_work_entered_by_hand_at_the_start(self):
        period = [("WORK", 30, False, "Manual")] + DAY_SHIFT
        assert outcome(framed(period)) == {RULE_PLACE_START: doubt("place_boundary"), RULE_PLACE_END: INFRINGEMENT}

    def test_more_than_24_hours_without_a_9_hour_rest(self):
        period = DAY_SHIFT + [("REST", 500)] + DAY_SHIFT + [("REST", 500)] + DAY_SHIFT
        assert outcome(framed(period)) == both("place_boundary")

    def test_unreadable_place_record_of_the_period(self):
        coverage = [{"empty_slots": 50, "oldest_entry": iso(0), "unreadable": [iso(T + 5)]}]
        assert outcome(framed(DAY_SHIFT, coverage=coverage)) == both("place_unreadable")

    def test_unreadable_record_of_another_day_changes_nothing(self):
        coverage = [{"empty_slots": 50, "oldest_entry": iso(0), "unreadable": [iso(30)]}]
        assert outcome(framed(DAY_SHIFT, coverage=coverage)) == BOTH_PROVEN

    @pytest.mark.parametrize("coverage", [[{"unreadable_ef": True}], [{"empty_slots": 0, "oldest_entry": None}]])
    def test_unreadable_place_file(self, coverage):
        assert outcome(framed(DAY_SHIFT, coverage=coverage)) == both("place_unreadable")

    def test_cut_file(self):
        assert outcome(framed(DAY_SHIFT, is_partial=True)) == both("place_unreadable")

    def test_periods_older_than_the_buffer_give_one_result_per_side(self):
        # Three working days without countries; the full buffer starts after them.
        day = DAY_SHIFT + [("REST", 915)]
        blocks = day * 4
        oldest = 3 * 1440 - 200
        coverage = [{"empty_slots": 0, "oldest_entry": iso(oldest), "unreadable": []}]
        found = places(card(blocks, [(3 * 1440, BEGIN), (3 * 1440 + 525, END)], coverage=coverage))
        assert [(f["rule"], f["status"], f["reasons"], f["measured"], f["unit"]) for f in found] == [
            (RULE_PLACE_START, STATUS_INDETERMINATE, ["place_buffer"], 3, "periods"),
            (RULE_PLACE_END, STATUS_INDETERMINATE, ["place_buffer"], 3, "periods")]
        assert found[0]["start"] == "2017-01-02T00:00Z" and found[0]["end"] == "2017-01-04T08:45Z"
        assert "Daily working periods concerned: 3." in found[0]["explanation"]


# ── Satellite positions and smart tachographs (last subparagraph) ───────────
class TestAutomaticPosition:
    def test_satellite_position_in_the_period_exempts_it(self):
        result = framed(DAY_SHIFT, gnss_ad_records=[
            {"timestamp": iso(T + 180), "latitude": 52.0, "longitude": 21.0}])
        assert outcome(result) == {}

    def test_satellite_based_place_entry_exempts_it(self):
        assert outcome(framed(DAY_SHIFT, [(T + 180, BEGIN_GNSS)])) == {}

    def test_smart_tachograph_use_exempts_it(self):
        use = [{"start": iso(T, SMART_ERA), "end": iso(T + 525, SMART_ERA)}]
        result = framed(DAY_SHIFT, start=SMART_ERA, generation="G2", g2_vehicle_use=use)
        assert outcome(result) == {}

    def test_after_june_2019_a_first_generation_card_cannot_prove_it(self):
        assert outcome(framed(DAY_SHIFT, start=SMART_ERA)) == both("place_smart")

    def test_second_generation_card_shows_an_older_tachograph(self):
        # The card knows a smart tachograph from another day; the driving under
        # test sits in a vehicle only the first application recorded.
        other = [{"start": iso(0, SMART_ERA), "end": iso(60, SMART_ERA)}]
        sessions = other + [{"start": iso(T, SMART_ERA), "end": iso(T + 525, SMART_ERA)}]
        result = framed(DAY_SHIFT, start=SMART_ERA, generation="G2",
                        g2_vehicle_use=other, vehicle_sessions=sessions)
        assert outcome(result) == BOTH_PROVEN

    def test_provisional_end_entry_may_have_been_overwritten(self):
        assert outcome(overwritten())[RULE_PLACE_END] == doubt("place_overwritten")


# ── Midnight ─────────────────────────────────────────────────────────────────
class TestAcrossMidnight:
    #: Work from day 1 20:00 to day 2 05:00.
    NIGHT = [("REST", 840), ("DRIVE", 240), ("REST", 45), ("DRIVE", 255)]
    A, B = T + 840, T + 840 + 540

    def test_night_shift_with_both_countries(self):
        assert self.A < 2 * 1440 < self.B
        assert outcome(framed(self.NIGHT, [(self.A, BEGIN), (self.B, END)])) == {}

    def test_night_shift_without_countries_is_one_period(self):
        found = places(framed(self.NIGHT))
        assert [(f["rule"], f["start"], f["end"], f["status"]) for f in found] == [
            (RULE_PLACE_START, "2017-01-03T20:00Z", "2017-01-04T05:00Z", STATUS_INFRINGEMENT),
            (RULE_PLACE_END, "2017-01-03T20:00Z", "2017-01-04T05:00Z", STATUS_INFRINGEMENT)]
        assert assessed(framed(self.NIGHT)) == 3                  # the change of day adds none

    def test_night_shift_with_the_start_only(self):
        assert outcome(framed(self.NIGHT, [(self.A, BEGIN)])) == {RULE_PLACE_END: INFRINGEMENT}

    def test_night_shift_with_the_end_only(self):
        assert outcome(framed(self.NIGHT, [(self.B, END)])) == {RULE_PLACE_START: INFRINGEMENT}

    def test_begin_entered_before_midnight_for_work_after_it(self):
        period = [("REST", 1100), ("DRIVE", 200)]                 # work from day 2 00:20
        entries = [(2 * 1440 - 10, BEGIN), (T + 1300, END)]
        assert outcome(framed(period, entries)) == {}

    def test_end_entered_after_midnight_for_work_before_it(self):
        period = [("REST", 870), ("DRIVE", 200)]                  # day 1 20:30 to 23:50
        entries = [(T + 870, BEGIN), (2 * 1440 + 10, END)]
        assert outcome(framed(period, entries)) == {}

    def test_begin_more_than_an_hour_late_on_the_next_day(self):
        period = [("REST", 1050), ("DRIVE", 200)]                 # from day 1 23:30
        entries = [(2 * 1440 + 40, BEGIN), (T + 1250, END)]       # 70 minutes later
        assert outcome(framed(period, entries)) == {RULE_PLACE_START: doubt("place_entry_elsewhere")}

    def test_end_entered_two_hours_early_on_the_day_before(self):
        entries = [(self.A, BEGIN), (2 * 1440 - 30, END)]         # work goes on until 05:00
        assert outcome(framed(self.NIGHT, entries)) == {RULE_PLACE_END: doubt("place_entry_elsewhere")}

    # Ferry/train: work ends day 1 18:00, rest on board interrupted from 23:45
    # to 00:15, next period from day 2 08:00.
    ON_BOARD = [("DRIVE", 240), ("REST", 45), ("DRIVE", 435),                       # 06:00-18:00
                ("REST", 345), ("DRIVE", 30), ("REST", 465),                         # 18:00-08:00
                ("DRIVE", 240)]                                                      # 08:00-12:00
    FIRST_END, SECOND_START, SECOND_END = T + 720, T + 1560, T + 1800
    ALL_FOUR = [(T, BEGIN), (FIRST_END, END), (SECOND_START, BEGIN), (SECOND_END, END)]
    CROSSINGS = [
        [{"timestamp": iso(2 * 1440 - 20), "type_code": 3, "generation": "G1"}],
        [{"timestamp": iso(2 * 1440 - 20), "type_code": 3, "generation": "G2"},
         {"timestamp": iso(2 * 1440 + 20), "type_code": 4, "generation": "G2"}],
    ]

    @pytest.mark.parametrize("crossing", CROSSINGS)
    def test_interrupted_rest_over_midnight_asks_no_extra_country(self, crossing):
        result = framed(self.ON_BOARD, self.ALL_FOUR, conditions=crossing)
        assert outcome(result) == {}
        assert assessed(result) == 4                  # the interruption is not a period

    #: The period after the rest ends at 12:00: still inside the 24 h a
    #: generation 1 record may stand for, past a closed generation 2 crossing.
    @pytest.mark.parametrize("crossing, last_status",
                             [(CROSSINGS[0], STATUS_INDETERMINATE), (CROSSINGS[1], STATUS_INFRINGEMENT)])
    def test_missing_countries_next_to_a_crossing_are_doubts(self, crossing, last_status):
        found = places(framed(self.ON_BOARD, conditions=crossing))
        assert [(f["rule"], f["start"], f["status"]) for f in found] == [
            (RULE_PLACE_START, "2017-01-03T06:00Z", STATUS_INFRINGEMENT),
            (RULE_PLACE_END, "2017-01-03T06:00Z", STATUS_INDETERMINATE),
            (RULE_PLACE_START, "2017-01-04T08:00Z", STATUS_INDETERMINATE),
            (RULE_PLACE_END, "2017-01-04T08:00Z", last_status)]
        assert all("place_crossing" in f["reasons"] for f in found[1:3])

    def test_the_same_rest_without_a_recorded_crossing_is_not_joined(self):
        # Neither part reaches 9 h: one long period, nothing asked inside it.
        found = places(framed(self.ON_BOARD))
        assert [f["rule"] for f in found] == [RULE_PLACE_START, RULE_PLACE_END]
        assert all(f["status"] == STATUS_INDETERMINATE for f in found)

    def test_reduced_rest_interrupted_on_board_does_not_split_the_period(self):
        # 10 h of rest net: art. 9(1) does not cover it, and neither part is 9 h.
        period = [("DRIVE", 240), ("REST", 45), ("DRIVE", 435), ("REST", 345), ("DRIVE", 30), ("REST", 255),
                  ("DRIVE", 240)]
        entries = [(T, BEGIN), (T + 1590, END)]
        result = framed(period, entries, conditions=self.CROSSINGS[1])
        assert outcome(result) == {} and assessed(result) == 3


class TestEdgesOfTheData:
    def test_work_open_when_the_data_ends(self):
        blocks = [("WORK", 60), ("REST", T - 60), ("DRIVE", 200)]
        result = card(blocks, [(0, BEGIN), (60, END)], recorded_until=_clock(T + 200))
        assert outcome(result) == {RULE_PLACE_START: INFRINGEMENT, RULE_PLACE_END: doubt("place_boundary")}

    def test_night_shift_cut_by_the_end_of_the_data(self):
        blocks = [("WORK", 60), ("REST", 2 * 1440 - 180), ("DRIVE", 240)]       # day 1 22:00 to day 2 02:00
        result = card(blocks, [(0, BEGIN), (60, END)], recorded_until="02:00")
        assert outcome(result) == {RULE_PLACE_START: INFRINGEMENT, RULE_PLACE_END: doubt("place_boundary")}

    def test_data_ending_in_a_long_rest(self):
        blocks = [("WORK", 60), ("REST", T - 60), ("DRIVE", 200), ("REST", 600)]
        result = card(blocks, [(0, BEGIN), (60, END)], recorded_until=_clock(T + 800))
        assert outcome(result) == {RULE_PLACE_START: INFRINGEMENT, RULE_PLACE_END: doubt("place_boundary")}

    def test_data_opening_with_work(self):
        blocks = [("DRIVE", 240), ("REST", 660), ("WORK", 60)]
        result = card(blocks, [(900, BEGIN), (960, END)], recorded_until=_clock(960))
        assert outcome(result) == {RULE_PLACE_START: doubt("place_boundary"), RULE_PLACE_END: INFRINGEMENT}

    def test_data_opening_with_a_long_rest(self):
        blocks = [("REST", 600), ("DRIVE", 240), ("REST", 660), ("WORK", 60)]
        result = card(blocks, [(1500, BEGIN), (1560, END)], recorded_until=_clock(1560))
        assert outcome(result) == {RULE_PLACE_START: doubt("place_boundary"), RULE_PLACE_END: INFRINGEMENT}

    def test_countries_present_at_both_edges(self):
        blocks = [("DRIVE", 240)]
        assert outcome(card(blocks, [(0, BEGIN), (240, END)], recorded_until="04:00")) == {}


# ── Several copies, several downloads, the period report ─────────────────────
class TestCopies:
    def test_both_applications_of_one_card_give_one_result(self):
        coverage = [{"application": a, "empty_slots": 50, "oldest_entry": iso(0), "unreadable": []}
                    for a in ("G1", "G2")]
        result = framed(DAY_SHIFT, coverage=coverage, generation="G2")
        assert outcome(result) == BOTH_PROVEN

    def test_two_downloads_of_one_card_count_once(self):
        result = framed(DAY_SHIFT)
        rows = build_period_report([("a", result), ("b", result)])
        assert rows[0]["infringements_561"] == build_period_report([("a", result)])[0]["infringements_561"]
        assert rows[0]["infringements_561"] == 2

    def test_a_country_in_either_download_counts(self):
        with_places = framed(DAY_SHIFT, [(T, BEGIN), (T + 525, END)])
        rows = build_period_report([("a", framed(DAY_SHIFT)), ("b", with_places)])
        assert rows[0]["infringements_561"] == 0

    def test_a_vehicle_unit_has_no_evidence(self):
        assert daily_places.evidence({"places": [entry(0, BEGIN)]}) is None


# ── Decoder ──────────────────────────────────────────────────────────────────
def _g1_place(ts, type_code=0, nation=0x1A):
    return struct.pack(">IBBB", ts, type_code, nation, 0) + (1000).to_bytes(3, "big")


class TestCoverageDecoding:
    TS = 1_483_315_200                                     # 2017-01-02T00:00Z

    def parse(self, val):
        results = {"places": [], "metadata": {"generation": "G1"}}
        parse_g1_places(val, results)
        return results["places_coverage"]

    def test_buffer_with_empty_slots(self):
        val = b"\x01" + _g1_place(self.TS) + _g1_place(self.TS + 3600, 1) + bytes(20)
        (cover,) = self.parse(val)
        assert (cover["slots"], cover["empty_slots"], cover["unreadable"]) == (4, 2, [])
        assert cover["oldest_entry"] == "2017-01-02T00:00:00+00:00"

    def test_full_buffer_and_an_unreadable_slot(self):
        val = b"\x01" + _g1_place(self.TS + 3600) + _g1_place(self.TS) + _g1_place(self.TS + 7200, nation=0x80)
        (cover,) = self.parse(val)
        assert (cover["empty_slots"], cover["unreadable"]) == (0, ["2017-01-02T02:00:00+00:00"])
        assert cover["oldest_entry"] == "2017-01-02T00:00:00+00:00"

    @pytest.mark.parametrize("val", [bytes(5), b"\x01" + bytes(13)])
    def test_unreadable_file(self, val):
        assert self.parse(val) == [{"unreadable_ef": True}]

    @pytest.mark.parametrize("with_vin, expected", [(True, 1), (False, 0)])
    def test_only_the_second_application_marks_smart_use(self, with_vin, expected):
        record = ((100).to_bytes(3, "big") + (200).to_bytes(3, "big")
                  + struct.pack(">II", self.TS, self.TS + 3600) + bytes([0x1A, 0x01]) + b"AB12345      "
                  + bytes(2) + (b"SYNTHETICVIN00001" if with_vin else b""))
        results = {"vehicle_sessions": []}
        parse_g1_vehicles_used(bytes(2) + record, results)
        assert len(results.get("g2_vehicle_use", [])) == expected
