"""Indicative Regulation (EC) No 561/2006 analysis (core/analysis/regulation_561.py).

Every scenario is a synthetic driver-card timeline written as consecutive
``(activity, minutes)`` blocks from 00:00 UTC of a start date, turned into the
day records the parser produces (``{"date", "changes", "recorded_until"?}``).
``UNKNOWN`` blocks are written the way a card records them: a card-not-inserted
period (``card_inserted`` and ``crew`` both False), which the shared day
segmentation reads as UNKNOWN.
"""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from core.analysis import regulation_561 as r561
from core.analysis.regulation_561 import (
    FINDING_NOTICE, RULE_BREAK, RULE_DAILY_DRIVING, RULE_DAILY_EXTENSIONS, RULE_DAILY_REST,
    RULE_FORTNIGHTLY_DRIVING, RULE_REDUCED_REST_COUNT, RULE_WEEKLY_DRIVING, RULE_WEEKLY_REST_START,
    RULE_WEEKLY_REST_TWO_WEEKS, STATUS_INDETERMINATE, STATUS_INFRINGEMENT, analyse_days, analyse_result,
    build_timeline, format_report,
)

MONDAY = date(2024, 1, 1)          # a Monday: fixed weeks start here
#: A Monday after 22 May 2024, when Regulation (EU) 2024/1258 began to apply.
MONDAY_2024_1258 = date(2024, 6, 3)
SUNDAY_BEFORE = date(2023, 12, 31)


# ── Builders ─────────────────────────────────────────────────────────────────
def make_days(blocks, start=MONDAY, *, pad="REST", recorded_until=None):
    """Day records for consecutive ``(kind, minutes[, crew[, slot]])`` blocks.

    The slot "Manual" is an entry made by hand, without the card.

    The last day is filled up to 24:00 with ``pad`` unless ``recorded_until``
    ("HH:MM", on the last day) ends the recording first.
    """
    events = []
    t = 0
    for block in blocks:
        kind, minutes = block[0], block[1]
        crew = block[2] if len(block) > 2 else False
        slot = block[3] if len(block) > 3 else "First"
        events.append((t, kind, crew, slot))
        t += minutes
    n_days = max(1, -(-t // 1440))
    if t < n_days * 1440 and recorded_until is None:
        events.append((t, pad, False, "First"))

    def change(minute_of_day, kind, crew, slot):
        unknown = kind == "UNKNOWN"
        return {
            "time": f"{minute_of_day // 60:02d}:{minute_of_day % 60:02d}",
            "activity": "REST" if unknown else kind,
            "slot": "First" if slot == "Manual" else slot,
            "crew": False if unknown else crew,
            "card_inserted": not unknown and slot != "Manual",
        }

    days = []
    for d in range(n_days):
        lo, hi = d * 1440, (d + 1) * 1440
        ongoing = [e for e in events if e[0] <= lo][-1]
        changes = [change(0, *ongoing[1:])]
        changes += [change(e[0] - lo, *e[1:]) for e in events if lo < e[0] < hi]
        record = {"date": (start + timedelta(days=d)).strftime("%d/%m/%Y"), "changes": changes}
        days.append(record)
    if recorded_until is not None:
        days[-1]["recorded_until"] = recorded_until
    return days


def duty(drive_min, extra_work=0):
    """A duty: driving in 4h30 chunks with 45 min breaks, then optional WORK."""
    blocks = []
    left = drive_min
    while left > 0:
        chunk = min(270, left)
        blocks.append(("DRIVE", chunk))
        left -= chunk
        if left > 0:
            blocks.append(("REST", 45))
    if extra_work:
        blocks.append(("WORK", extra_work))
    return blocks


def length(blocks):
    return sum(b[1] for b in blocks)


def cycle(drive_min, rest_min, extra_work=0):
    """A duty followed by a rest."""
    return duty(drive_min, extra_work) + [("REST", rest_min)]


def day_cycle(drive_min, extra_work=0):
    """A duty plus the rest that completes 24 h (start to start)."""
    work = duty(drive_min, extra_work)
    return work + [("REST", 1440 - length(work))]


def _fill(minutes):
    """Duty days of 10 h WORK / 14 h REST, ending in WORK (never a 24 h rest)."""
    out, left, k = [], minutes, 0
    while left > 0:
        piece = min(left, 600 if k % 2 == 0 else 840)
        out.append(("WORK" if k % 2 == 0 else "REST", piece))
        left -= piece
        k += 1
    if out and out[-1][0] == "REST":
        out[-1] = ("WORK", out[-1][1])
    return out


def schedule(rests, end):
    """Blocks with the given ``(start_minute, minutes)`` rests and duty days between, up to ``end``."""
    blocks, t = [], 0
    for at, minutes in rests:
        blocks += _fill(at - t) + [("REST", minutes)]
        t = at + minutes
    return blocks + _fill(end - t)


def condition(minute, code, start=MONDAY):
    """A SpecificConditions record ``minute`` minutes after 00:00 UTC of ``start``."""
    when = datetime(start.year, start.month, start.day, tzinfo=timezone.utc) + timedelta(minutes=minute)
    return {"timestamp": when.isoformat(), "type_code": code}


def findings(report, rule=None, status=None):
    return [f for f in report["findings"]
            if (rule is None or f["rule"] == rule) and (status is None or f["status"] == status)]


def statuses(report, rule):
    return [f["status"] for f in findings(report, rule)]


#: Data opens at 00:00 inside a rest, so the first daily period starts at 06:00.
LEAD = [("REST", 360)]


# ── Timeline ─────────────────────────────────────────────────────────────────
class TestTimeline:
    def test_days_are_concatenated_in_date_order(self):
        days = make_days(LEAD + [("DRIVE", 1440)])          # crosses midnight
        timeline = build_timeline(list(reversed(days)))
        assert timeline.start == r561._day_start(MONDAY)
        assert timeline.end == timeline.start + 2 * 86400
        drive = [(s, e) for s, e, k in timeline.segments if k == "DRIVE"]
        assert drive == [(timeline.start + 6 * 3600, timeline.start + 30 * 3600)]

    def test_missing_day_is_unknown(self):
        days = make_days(LEAD + day_cycle(540) * 3)
        del days[1]
        timeline = build_timeline(days)
        assert timeline.missing_days == 1
        base = r561._day_start(MONDAY) + 86400
        assert (base, base + 86400, "UNKNOWN") in timeline.segments

    def test_recorded_until_ends_the_data(self):
        days = make_days(LEAD + [("DRIVE", 240)], recorded_until="10:00")
        timeline = build_timeline(days)
        assert timeline.end == r561._day_start(MONDAY) + 10 * 3600
        assert timeline.segments[-1][2] == "DRIVE"

    def test_card_slots_fold_into_one_timeline(self):
        day = {"date": "01/01/2024", "changes": [
            {"time": "00:00", "activity": "REST", "slot": "First", "crew": False, "card_inserted": True},
            {"time": "06:00", "activity": "DRIVE", "slot": "Second", "crew": False, "card_inserted": True},
            {"time": "10:31", "activity": "REST", "slot": "First", "crew": False, "card_inserted": True},
        ]}
        report = analyse_days([day])
        assert [(f["status"], f["measured"]) for f in findings(report, RULE_BREAK)] == \
            [(STATUS_INFRINGEMENT, 271)]

    def test_crew_intervals_are_kept(self):
        timeline = build_timeline(make_days(LEAD + [("DRIVE", 120, True)]))
        start = r561._day_start(MONDAY)
        assert timeline.crew == ((start + 6 * 3600, start + 8 * 3600),)

    def test_no_dated_records_is_no_data(self):
        assert analyse_days([])["status"] == "no_data"
        assert analyse_days([{"date": "garbage", "changes": []}])["status"] == "no_data"


# ── Art. 7: breaks ───────────────────────────────────────────────────────────
class TestBreaks:
    def test_exactly_four_and_a_half_hours_is_compliant(self):
        report = analyse_days(make_days(LEAD + [("DRIVE", 270)]))
        assert findings(report, RULE_BREAK) == []
        assert report["summary"]["by_rule"][RULE_BREAK]["assessed"] == 1

    def test_one_minute_more_is_an_infringement(self):
        report = analyse_days(make_days(LEAD + [("DRIVE", 271)]))
        (finding,) = findings(report, RULE_BREAK)
        assert finding["status"] == STATUS_INFRINGEMENT
        assert (finding["measured"], finding["limit"], finding["unit"]) == (271, 270, "minutes")
        assert finding["article"] == "Art. 7"
        assert (finding["start"], finding["end"]) == ("2024-01-01T06:00Z", "2024-01-01T10:31Z")

    def test_45_minute_break_resets(self):
        report = analyse_days(make_days(LEAD + [("DRIVE", 135), ("REST", 45), ("DRIVE", 270)]))
        assert findings(report, RULE_BREAK) == []

    def test_44_minute_break_does_not_reset(self):
        report = analyse_days(make_days(LEAD + [("DRIVE", 135), ("REST", 44), ("DRIVE", 136)]))
        assert [f["measured"] for f in findings(report, RULE_BREAK, STATUS_INFRINGEMENT)] == [271]

    def test_split_15_then_30_resets(self):
        blocks = LEAD + [("DRIVE", 120), ("REST", 15), ("DRIVE", 150), ("REST", 30), ("DRIVE", 270)]
        assert findings(analyse_days(make_days(blocks)), RULE_BREAK) == []

    def test_split_30_then_15_does_not_reset_in_goods_transport(self):
        blocks = LEAD + [("DRIVE", 120), ("REST", 30), ("DRIVE", 120), ("REST", 15), ("DRIVE", 31)]
        report = analyse_days(make_days(blocks), transport="goods")
        assert [f["measured"] for f in findings(report, RULE_BREAK, STATUS_INFRINGEMENT)] == [271]

    @pytest.mark.parametrize("first, second", [(30, 15), (20, 25)])
    def test_passenger_split_reaching_45_minutes_is_indeterminate_when_the_service_is_unknown(
            self, first, second):
        # Art. 7 third paragraph (Reg. 2024/1258): two breaks >= 15 min, 45 min in total.
        blocks = LEAD + [("DRIVE", 120), ("REST", first), ("DRIVE", 120), ("REST", second), ("DRIVE", 31)]
        (finding,) = findings(analyse_days(make_days(blocks, start=MONDAY_2024_1258)), RULE_BREAK)
        assert finding["status"] == STATUS_INDETERMINATE
        assert "2024/1258" in finding["explanation"]
        report = analyse_days(make_days(blocks, start=MONDAY_2024_1258), transport="passenger")
        assert statuses(report, RULE_BREAK) == [STATUS_INDETERMINATE]   # regular or occasional: unknown
        report = analyse_days(make_days(blocks, start=MONDAY_2024_1258), transport="goods")
        assert statuses(report, RULE_BREAK) == [STATUS_INFRINGEMENT]

    def test_passenger_split_before_22_may_2024_is_an_infringement(self):
        blocks = LEAD + [("DRIVE", 120), ("REST", 30), ("DRIVE", 120), ("REST", 15), ("DRIVE", 31)]
        assert statuses(analyse_days(make_days(blocks, start=date(2024, 5, 20))), RULE_BREAK) \
            == [STATUS_INFRINGEMENT]

    def test_split_15_then_15_is_always_an_infringement(self):
        # 30 min in total: below the 45 min minimum of art. 7 in every sector.
        blocks = LEAD + [("DRIVE", 135), ("REST", 15), ("DRIVE", 135), ("REST", 15), ("DRIVE", 135)]
        for transport in (None, "goods", "passenger"):
            report = analyse_days(make_days(blocks, start=MONDAY_2024_1258), transport=transport)
            assert statuses(report, RULE_BREAK) == [STATUS_INFRINGEMENT]

    def test_split_first_part_below_15_minutes_does_not_count(self):
        blocks = LEAD + [("DRIVE", 120), ("REST", 14), ("DRIVE", 120), ("REST", 30), ("DRIVE", 31)]
        report = analyse_days(make_days(blocks))
        assert [f["measured"] for f in findings(report, RULE_BREAK, STATUS_INFRINGEMENT)] == [271]

    @pytest.mark.parametrize("kind", ["WORK", "AVAILABLE"])
    def test_work_or_availability_is_not_a_break(self, kind):
        report = analyse_days(make_days(LEAD + [("DRIVE", 135), (kind, 60), ("DRIVE", 136)]))
        assert [f["measured"] for f in findings(report, RULE_BREAK, STATUS_INFRINGEMENT)] == [271]

    def test_unknown_gap_makes_it_indeterminate(self):
        report = analyse_days(make_days(LEAD + [("DRIVE", 135), ("UNKNOWN", 60), ("DRIVE", 136)]))
        (finding,) = findings(report, RULE_BREAK)
        assert finding["status"] == STATUS_INDETERMINATE
        assert finding["unrecorded_min"] == 60
        assert report["summary"]["infringements"] == 0

    def test_driving_over_midnight_accumulates(self):
        blocks = [("REST", 22 * 60), ("DRIVE", 271)]          # 22:00 → 02:31
        report = analyse_days(make_days(blocks))
        (finding,) = findings(report, RULE_BREAK, STATUS_INFRINGEMENT)
        assert (finding["start"], finding["end"]) == ("2024-01-01T22:00Z", "2024-01-02T02:31Z")

    def test_crew_driving_without_a_break_is_an_infringement(self):
        report = analyse_days(make_days(LEAD + [("DRIVE", 300, True)]))
        (finding,) = findings(report, RULE_BREAK)
        assert (finding["status"], finding["measured"]) == (STATUS_INFRINGEMENT, 300)


# ── Multi-manning: art. 4(o), art. 7 fourth paragraph, art. 8(5) ─────────────
#: 21 h from the 06:00 the first daily period starts at: 9 h of driving with its break, then work.
TEAM_21H = [("DRIVE", 270), ("REST", 45), ("DRIVE", 270), ("WORK", 675)]


def crewed(blocks):
    """The blocks in crew status; availability is spent in the co-driver slot."""
    return [(kind, minutes, True, "Second" if kind == "AVAILABLE" else "First") for kind, minutes, *_ in blocks]


def daily(report):
    return [(f["status"], f["article"], f["measured"], f["end"], f["reasons"])
            for f in findings(report, RULE_DAILY_REST)]


class TestMultiManningDailyRest:
    def test_nine_hours_within_thirty_is_compliant(self):
        report = analyse_days(make_days(LEAD + crewed(TEAM_21H + [("REST", 540)])))
        assert report["findings"] == []
        assert report["summary"]["by_rule"][RULE_DAILY_REST]["assessed"] >= 1

    def test_the_same_card_of_a_single_driver_is_judged_as_before(self):
        report = analyse_days(make_days(LEAD + TEAM_21H + [("REST", 540)]))
        assert daily(report) == [
            (STATUS_INFRINGEMENT, "Art. 8(1)-(2)", 180, "2024-01-02T06:00Z", [])]

    def test_less_than_nine_hours_within_thirty_is_an_infringement(self):
        report = analyse_days(make_days(LEAD + crewed(TEAM_21H + [("REST", 539), ("WORK", 60)])))
        assert daily(report) == [(STATUS_INFRINGEMENT, "Art. 8(5)", 539, "2024-01-02T12:00Z", [])]
        (finding,) = findings(report, RULE_DAILY_REST)
        assert finding["title"] == "Daily rest within 30 hours (multi-manning)"
        assert report["summary"]["infringements"] == 1

    def test_nine_hours_ending_after_the_thirtieth_hour_is_an_infringement(self):
        report = analyse_days(make_days(LEAD + crewed(TEAM_21H + [("WORK", 30), ("REST", 540)])))
        assert daily(report) == [(STATUS_INFRINGEMENT, "Art. 8(5)", 510, "2024-01-02T12:00Z", [])]

    @pytest.mark.parametrize("alone, status", [(60, None), (61, STATUS_INDETERMINATE)])
    def test_the_second_driver_is_optional_in_the_first_hour(self, alone, status):
        blocks = [("WORK", alone)] + crewed([("WORK", 1260 - alone), ("REST", 540)])
        report = analyse_days(make_days(LEAD + blocks))
        assert statuses(report, RULE_DAILY_REST) == ([status] if status else [])

    def test_a_partly_crewed_period_is_to_be_checked(self):
        blocks = [("WORK", 600)] + crewed([("WORK", 660), ("REST", 540)])
        report = analyse_days(make_days(LEAD + blocks))
        assert daily(report) == [
            (STATUS_INDETERMINATE, "Art. 8(1)-(2)", 180, "2024-01-02T06:00Z", ["crew"])]

    def test_a_partly_crewed_period_failing_both_windows_is_an_infringement(self):
        blocks = [("WORK", 600)] + crewed([("WORK", 660), ("REST", 480), ("WORK", 60)])
        report = analyse_days(make_days(LEAD + blocks))
        assert daily(report) == [(STATUS_INFRINGEMENT, "Art. 8(5)", 480, "2024-01-02T12:00Z", [])]
        assert "second driver all the way" in findings(report, RULE_DAILY_REST)[0]["explanation"]

    @pytest.mark.parametrize("blocks, expected", [
        (crewed([("WORK", 1500)]), []),                                       # may still rest in time
        ([("WORK", 600)] + crewed([("WORK", 900)]), [STATUS_INDETERMINATE]),
        ([("WORK", 1500)], [STATUS_INFRINGEMENT]),
    ])
    def test_data_ending_between_the_24th_and_the_30th_hour(self, blocks, expected):
        days = make_days(LEAD + blocks, recorded_until="07:00")
        assert statuses(analyse_days(days), RULE_DAILY_REST) == expected

    @pytest.mark.parametrize("gap", [
        [],
        [("UNKNOWN", 2)],              # the card is out while the drivers change seats
        [("WORK", 30, False)],         # a stop with one card in
        [("DRIVE", 5, False)],         # driving with one card in
    ])
    def test_any_time_without_crew_status_leaves_the_24_hour_result_open(self, gap):
        used = sum(block[1] for block in gap)
        blocks = (crewed([("DRIVE", 270), ("WORK", 330)]) + gap
                  + crewed([("WORK", 660 - used), ("REST", 540)]))
        report = analyse_days(make_days(LEAD + blocks))
        assert statuses(report, RULE_DAILY_REST) == ([STATUS_INDETERMINATE] if gap else [])

    @pytest.mark.parametrize("alone, status", [(60, None), (61, STATUS_INDETERMINATE)])
    def test_the_first_hour_runs_from_the_first_driving(self, alone, status):
        # TRACE guidance, example 3: other work, then driving, then the second driver joins.
        blocks = [("WORK", 150), ("DRIVE", alone)] + crewed([("DRIVE", 200), ("WORK", 910 - alone), ("REST", 540)])
        report = analyse_days(make_days(LEAD + blocks))
        assert statuses(report, RULE_DAILY_REST) == ([status] if status else [])

    @pytest.mark.parametrize("slot, status", [
        ("Manual", STATUS_INDETERMINATE),     # entered by hand: one or two drivers, the card cannot say
        ("First", STATUS_INFRINGEMENT),       # the card in, no crew status: one driver
    ])
    def test_work_entered_by_hand_does_not_show_a_single_driver(self, slot, status):
        blocks = [("WORK", 1200, slot == "Manual", slot), ("REST", 540)]
        days = make_days(LEAD + blocks)
        assert build_timeline(days).crew == ()
        assert statuses(analyse_days(days), RULE_DAILY_REST) == [status]

    @pytest.mark.parametrize("first, status", [
        ([("WORK", 600, True, "Manual")], STATUS_INDETERMINATE),
        ([("AVAILABLE", 600, True, "Manual")], STATUS_INDETERMINATE),
        ([("WORK", 600)], STATUS_INFRINGEMENT),                                   # the card in
        ([("REST", 60, True, "Manual"), ("WORK", 540)], STATUS_INFRINGEMENT),     # only rest by hand
    ])
    def test_solo_driving_after_an_entry_by_hand_does_not_show_one_driver(self, first, status):
        blocks = first + [("DRIVE", 270), ("WORK", 150), ("REST", 540)]
        report = analyse_days(make_days(LEAD + blocks))
        assert statuses(report, RULE_DAILY_REST) == [status]

    def test_a_period_with_a_hand_entry_failing_both_windows_is_an_infringement(self):
        blocks = [("WORK", 600, True, "Manual"), ("DRIVE", 270), ("WORK", 150), ("REST", 480), ("WORK", 600)]
        report = analyse_days(make_days(LEAD + blocks))
        assert daily(report) == [(STATUS_INFRINGEMENT, "Art. 8(5)", 480, "2024-01-02T12:00Z", [])]

    def test_crew_driving_over_ten_hours_is_an_infringement(self):
        blocks = crewed(duty(660) + [("REST", 540)])
        report = analyse_days(make_days(LEAD + blocks))
        assert statuses(report, RULE_DAILY_DRIVING) == [STATUS_INFRINGEMENT]


class TestMultiManningReducedRests:
    @staticmethod
    def counted(blocks):
        report = analyse_days(make_days(LEAD + blocks + duty(240) + [("REST", 3000)]))
        return [(f["status"], f["measured"], f["reasons"]) for f in findings(report, RULE_REDUCED_REST_COUNT)]

    @staticmethod
    def team_day(rest_at, rest_min):
        """A crew duty of ``rest_at`` minutes, then a rest."""
        return crewed(duty(540, rest_at - 585) + [("REST", rest_min)])

    #: Three reduced rests of a single driver.
    THREE = cycle(540, 540) * 3

    def test_the_fourth_nine_hour_rest_of_a_crew_is_an_infringement(self):
        assert self.counted(crewed(cycle(540, 540) * 3)) == []
        assert self.counted(crewed(cycle(540, 540) * 4)) == [(STATUS_INFRINGEMENT, 4, [])]

    def test_crew_rests_ending_between_the_24th_and_the_30th_hour_count(self):
        assert self.counted(self.team_day(1200, 540) * 5) == [
            (STATUS_INFRINGEMENT, 4, []), (STATUS_INFRINGEMENT, 5, [])]

    def test_crew_rests_count_with_a_single_drivers(self):
        blocks = crewed(cycle(540, 540)) + cycle(540, 540) * 4
        assert self.counted(blocks) == [(STATUS_INFRINGEMENT, 4, []), (STATUS_INFRINGEMENT, 5, [])]

    @pytest.mark.parametrize("rest_at, rest_min", [
        (840, 720),                    # 12 h, 10 h of it inside 24 h: regular for a crew
        (1020, 660),                   # 11 h ending at the 28th hour
    ])
    def test_a_crew_rest_of_eleven_hours_within_thirty_is_regular(self, rest_at, rest_min):
        assert self.counted(self.THREE + self.team_day(rest_at, rest_min)) == []

    def test_a_single_driver_rest_cut_by_the_24th_hour_stays_reduced(self):
        blocks = self.THREE + duty(540, 255) + [("REST", 720)]
        assert self.counted(blocks) == [(STATUS_INFRINGEMENT, 4, [])]

    def test_a_split_rest_of_a_crew_is_regular(self):
        day = crewed(duty(270) + [("REST", 180)] + duty(270, 480) + [("REST", 540)])
        assert self.counted(self.THREE + day) == []

    def test_a_crew_rest_running_past_the_30th_hour_is_to_be_checked(self):
        # 11 h of rest from the 20th hour: only 10 h of it inside the 30.
        assert self.counted(self.THREE + self.team_day(1200, 660)) == [
            (STATUS_INDETERMINATE, 4, ["crew_count"])]

    @pytest.mark.parametrize("rest_at, rest_min", [
        (840, 700),                    # reduced for one driver, regular for a crew
        (1260, 540),                   # missed for one driver, reduced for a crew
    ])
    def test_a_partly_crewed_rest_reduced_on_one_reading_only_is_to_be_checked(self, rest_at, rest_min):
        day = [("WORK", 600)] + crewed([("WORK", rest_at - 600), ("REST", rest_min)])
        assert self.counted(self.THREE + day) == [(STATUS_INDETERMINATE, 4, ["crew_count"])]

    @pytest.mark.parametrize("slot, expected", [
        ("Manual", [(STATUS_INDETERMINATE, 4, ["crew_count"])]),
        ("First", [(STATUS_INFRINGEMENT, 4, [])]),                # the card in: one driver
    ])
    def test_a_hand_entry_leaves_a_rest_reduced_for_one_driver_only_to_be_checked(self, slot, expected):
        day = [("WORK", 600, slot == "Manual", slot), ("WORK", 240), ("REST", 720)]
        assert self.counted(self.THREE + day) == expected

    def test_a_partly_crewed_rest_reduced_on_both_readings_is_an_infringement(self):
        day = [("WORK", 600)] + crewed([("WORK", 240), ("REST", 540)])
        assert self.counted(self.THREE + day) == [(STATUS_INFRINGEMENT, 4, [])]


class TestMultiManningBreaks:
    @staticmethod
    def split(first, second):
        (kind_1, min_1, slot_1), (kind_2, min_2, slot_2) = first, second
        return LEAD + [("DRIVE", 120, True), (kind_1, min_1, True, slot_1), ("DRIVE", 150, True),
                       (kind_2, min_2, True, slot_2), ("DRIVE", 60, True)]

    @staticmethod
    def blocks(minutes, slot="Second", crew=True, after=60):
        return LEAD + [("DRIVE", 270, crew), ("AVAILABLE", minutes, crew, slot), ("DRIVE", after, crew)]

    def test_45_minutes_beside_the_other_driver_may_be_the_break(self):
        (finding,) = findings(analyse_days(make_days(self.blocks(45))), RULE_BREAK)
        assert (finding["status"], finding["reasons"]) == (STATUS_INDETERMINATE, ["crew_break"])
        assert "assisting" in finding["explanation"]

    @pytest.mark.parametrize("kwargs", [
        {"minutes": 44},                              # too short
        {"minutes": 45, "slot": "First"},             # the driver's own slot
        {"minutes": 45, "crew": False},               # no second driver
    ])
    def test_other_availability_is_no_break(self, kwargs):
        (finding,) = findings(analyse_days(make_days(self.blocks(**kwargs))), RULE_BREAK)
        assert (finding["status"], finding["measured"]) == (STATUS_INFRINGEMENT, 330)

    @pytest.mark.parametrize("first, second", [
        (("AVAILABLE", 15, "Second"), ("AVAILABLE", 30, "Second")),
        (("REST", 15, "First"), ("AVAILABLE", 30, "Second")),
        (("AVAILABLE", 15, "Second"), ("REST", 30, "First")),
    ])
    def test_a_split_break_may_be_taken_beside_the_other_driver(self, first, second):
        (finding,) = findings(analyse_days(make_days(self.split(first, second))), RULE_BREAK)
        assert (finding["status"], finding["reasons"]) == (STATUS_INDETERMINATE, ["crew_break"])

    @pytest.mark.parametrize("first, second", [
        (("AVAILABLE", 14, "Second"), ("AVAILABLE", 30, "Second")),    # first part too short
        (("AVAILABLE", 15, "Second"), ("AVAILABLE", 29, "Second")),    # second part too short
        (("AVAILABLE", 15, "First"), ("AVAILABLE", 30, "First")),      # the driver's own slot
    ])
    def test_other_parts_make_no_split_break(self, first, second):
        report = analyse_days(make_days(self.split(first, second)))
        assert statuses(report, RULE_BREAK) == [STATUS_INFRINGEMENT]

    @pytest.mark.parametrize("slot, status", [("Second", STATUS_INDETERMINATE), ("First", STATUS_INFRINGEMENT)])
    def test_a_driver_may_have_assisted_during_one_availability_only(self, slot, status):
        # With both taken as breaks 5 h stay in one piece; with the second only, none does.
        blocks = LEAD + [("DRIVE", 60, True), ("AVAILABLE", 15, True, slot), ("DRIVE", 60, True),
                         ("AVAILABLE", 30, True, slot), ("DRIVE", 120, True), ("REST", 30, True),
                         ("DRIVE", 180, True)]
        assert statuses(analyse_days(make_days(blocks)), RULE_BREAK) == [status]

    @staticmethod
    def in_one_piece(*stretches, second=30, slot="Second"):
        """4h30 of driving, then each stretch of (kind, minutes) blocks between two crew duties."""
        blocks = LEAD + [("DRIVE", 270, True)]
        for stretch in stretches:
            blocks += [(kind, minutes, True, slot if kind == "AVAILABLE" else "First")
                       for kind, minutes in stretch]
            blocks += [("DRIVE", 200, True), ("AVAILABLE", second, True, slot), ("DRIVE", 200, True)]
        return blocks

    #: A full break, then (after a minute of assisting) the first part of a split one.
    BOTH = [("AVAILABLE", 60), ("REST", 5), ("AVAILABLE", 15)]

    @pytest.mark.parametrize("stretches", [
        (BOTH,),
        ([("AVAILABLE", 61)],),                                  # 45 + 1 of assisting + 15
        ([("REST", 30), ("AVAILABLE", 31)],),
        ([("AVAILABLE", 20), ("REST", 14), ("AVAILABLE", 20), ("REST", 5), ("AVAILABLE", 15)],),
        (BOTH, [("AVAILABLE", 61)]),
        ([("AVAILABLE", 61)], BOTH, [("REST", 30), ("AVAILABLE", 31)]),
    ])
    def test_one_stretch_may_hold_a_break_and_a_part_of_a_split_one(self, stretches):
        report = analyse_days(make_days(self.in_one_piece(*stretches)))
        assert [(f["status"], f["reasons"]) for f in findings(report, RULE_BREAK)] == [
            (STATUS_INDETERMINATE, ["crew_break"])]

    @pytest.mark.parametrize("stretches, kwargs", [
        (([("AVAILABLE", 60)],), {}),                            # a minute short of both
        (([("AVAILABLE", 44), ("REST", 5), ("AVAILABLE", 11)],), {}),
        (([("AVAILABLE", 45), ("REST", 5), ("AVAILABLE", 11)],), {}),    # recorded rest is never assisting
        (([("REST", 30), ("AVAILABLE", 30)],), {}),
        ((BOTH,), {"second": 29}),
        ((BOTH,), {"slot": "First"}),                            # the driver's own slot
        (([("AVAILABLE", 60)], BOTH), {}),                       # the first stretch is short
    ])
    def test_a_stretch_too_short_for_both_leaves_the_infringement(self, stretches, kwargs):
        report = analyse_days(make_days(self.in_one_piece(*stretches, **kwargs)))
        assert STATUS_INFRINGEMENT in statuses(report, RULE_BREAK)

    def test_rest_and_availability_in_one_piece_count_together(self):
        blocks = LEAD + [("DRIVE", 270, True), ("REST", 15, True), ("AVAILABLE", 30, True, "Second"),
                         ("DRIVE", 60, True)]
        assert statuses(analyse_days(make_days(blocks)), RULE_BREAK) == [STATUS_INDETERMINATE]

    def test_the_driving_still_over_the_limit_stays_an_infringement(self):
        (finding,) = findings(analyse_days(make_days(self.blocks(45, after=300))), RULE_BREAK)
        assert (finding["status"], finding["measured"]) == (STATUS_INFRINGEMENT, 300)

    def test_a_vehicle_break_in_time_leaves_nothing_else(self):
        blocks = LEAD + [("DRIVE", 270, True), ("AVAILABLE", 270, True, "Second"), ("DRIVE", 270, True)]
        assert statuses(analyse_days(make_days(blocks)), RULE_BREAK) == [STATUS_INDETERMINATE]


# ── Art. 6: driving times ────────────────────────────────────────────────────
class TestDailyDriving:
    def test_nine_hour_days_are_compliant(self):
        report = analyse_days(make_days(LEAD + day_cycle(540) * 5))
        assert findings(report, RULE_DAILY_DRIVING) == []
        assert findings(report, RULE_DAILY_EXTENSIONS) == []
        assert report["summary"]["by_rule"][RULE_DAILY_DRIVING]["assessed"] >= 5

    def test_two_ten_hour_days_a_week_are_compliant(self):
        blocks = LEAD + day_cycle(600) * 2 + day_cycle(540) * 3
        report = analyse_days(make_days(blocks))
        assert findings(report, RULE_DAILY_DRIVING) == []
        assert findings(report, RULE_DAILY_EXTENSIONS) == []

    def test_third_ten_hour_day_is_an_infringement(self):
        blocks = LEAD + day_cycle(600) * 3 + day_cycle(540) * 2
        report = analyse_days(make_days(blocks))
        (finding,) = findings(report, RULE_DAILY_EXTENSIONS)
        assert finding["status"] == STATUS_INFRINGEMENT
        assert (finding["measured"], finding["limit"], finding["unit"]) == (3, 2, "count")
        assert finding["start"] == "2024-01-03T06:00Z"

    def test_extensions_count_per_fixed_week(self):
        # Fri + Sat in one week, Mon of the next: never three in one week.
        blocks = [("REST", 4 * 1440 + 360)] + day_cycle(600) * 2 + [("REST", 2 * 1440)] + day_cycle(600)
        report = analyse_days(make_days(blocks))
        assert findings(report, RULE_DAILY_EXTENSIONS) == []

    def test_more_than_ten_hours_is_an_infringement(self):
        report = analyse_days(make_days(LEAD + day_cycle(601)))
        (finding,) = findings(report, RULE_DAILY_DRIVING)
        assert finding["status"] == STATUS_INFRINGEMENT
        assert (finding["measured"], finding["limit"]) == (601, 600)

    def test_exactly_ten_hours_is_not(self):
        assert findings(analyse_days(make_days(LEAD + day_cycle(600))), RULE_DAILY_DRIVING) == []

    def test_daily_driving_runs_rest_to_rest_across_midnight(self):
        # 20:00 → 07:15 next day: 4h00 on the first calendar day, 6h30 on the second.
        blocks = [("REST", 20 * 60)] + duty(630) + [("REST", 900)]
        report = analyse_days(make_days(blocks))
        (finding,) = findings(report, RULE_DAILY_DRIVING)
        assert finding["status"] == STATUS_INFRINGEMENT
        assert finding["measured"] == 630
        assert finding["start"] == "2024-01-01T20:00Z"


class TestWeeklyDriving:
    # Mon–Sat: 2 × 10 h + 4 × 9 h = 56 h, then a long rest.
    WEEK_56 = day_cycle(600) * 2 + day_cycle(540) * 4

    def test_56_hours_is_compliant(self):
        report = analyse_days(make_days(LEAD + self.WEEK_56 + [("REST", 3000)]))
        assert findings(report, RULE_WEEKLY_DRIVING) == []

    def test_56_hours_and_a_minute_is_an_infringement(self):
        week = day_cycle(600) * 2 + day_cycle(540) * 3 + day_cycle(541)
        report = analyse_days(make_days(LEAD + week + [("REST", 3000)]))
        (finding,) = findings(report, RULE_WEEKLY_DRIVING)
        assert finding["status"] == STATUS_INFRINGEMENT
        assert (finding["measured"], finding["limit"]) == (3361, 3360)
        assert (finding["start"], finding["end"]) == ("2024-01-01T00:00Z", "2024-01-08T00:00Z")

    def _fortnight(self, last_day_drive):
        week2 = day_cycle(540) * 3 + day_cycle(last_day_drive)
        # Week 1 ends Sun 06:00; one more day of rest reaches Mon 06:00.
        return LEAD + self.WEEK_56 + [("REST", 1440)] + week2 + [("REST", 3000)]

    def test_90_hours_in_two_weeks_is_compliant(self):
        report = analyse_days(make_days(self._fortnight(420)))      # 56 h + 34 h
        assert findings(report, RULE_FORTNIGHTLY_DRIVING) == []

    def test_90_hours_and_a_minute_is_an_infringement(self):
        report = analyse_days(make_days(self._fortnight(421)))
        (finding,) = findings(report, RULE_FORTNIGHTLY_DRIVING)
        assert finding["status"] == STATUS_INFRINGEMENT
        assert (finding["measured"], finding["limit"]) == (5401, 5400)

    def test_partial_week_is_not_assessed(self):
        report = analyse_days(make_days(LEAD + day_cycle(540) * 2))
        assert report["summary"]["by_rule"][RULE_WEEKLY_DRIVING]["assessed"] == 0


# ── Art. 8: daily rest ───────────────────────────────────────────────────────
def _rest_report(rest_blocks, drive=540):
    """One duty from 06:00, the given rest blocks, another duty, a long rest."""
    blocks = LEAD + duty(drive) + rest_blocks + duty(drive) + [("REST", 3000)]
    return analyse_days(make_days(blocks))


def _reduced(report):
    return report["summary"]["by_rule"][RULE_REDUCED_REST_COUNT]["assessed"]


class TestDailyRest:
    def test_eleven_hours_is_regular(self):
        report = _rest_report([("REST", 660)])
        assert findings(report, RULE_DAILY_REST) == []
        assert _reduced(report) == 0

    def test_nine_hours_is_reduced(self):
        report = _rest_report([("REST", 540)])
        assert findings(report, RULE_DAILY_REST) == []
        assert _reduced(report) == 1

    def test_under_nine_hours_is_an_infringement(self):
        report = _rest_report([("REST", 539)])
        (finding,) = findings(report, RULE_DAILY_REST)
        assert finding["status"] == STATUS_INFRINGEMENT
        assert (finding["measured"], finding["limit"]) == (539, 540)
        assert (finding["start"], finding["end"]) == ("2024-01-01T06:00Z", "2024-01-02T06:00Z")

    def test_split_three_plus_nine_is_regular(self):
        blocks = LEAD + duty(240) + [("REST", 180)] + duty(240) + [("REST", 540)] + duty(240) \
            + [("REST", 3000)]
        report = analyse_days(make_days(blocks))
        assert findings(report, RULE_DAILY_REST) == []
        assert _reduced(report) == 0

    def test_split_with_a_first_part_under_three_hours_is_reduced(self):
        blocks = LEAD + duty(240) + [("REST", 179)] + duty(240) + [("REST", 540)] + duty(240) \
            + [("REST", 3000)]
        assert _reduced(analyse_days(make_days(blocks))) == 1

    def test_only_the_portion_inside_24_hours_counts(self):
        # Duty 06:00 → 20:30, then 11 h of rest of which 9h30 fall before 06:00.
        blocks = LEAD + duty(540, extra_work=240) + [("REST", 660)] + duty(240) + [("REST", 3000)]
        report = analyse_days(make_days(blocks))
        assert findings(report, RULE_DAILY_REST) == []
        assert _reduced(report) == 1

    def test_three_reduced_rests_are_allowed(self):
        blocks = LEAD + cycle(540, 540) * 3 + duty(240) + [("REST", 3000)]
        report = analyse_days(make_days(blocks))
        assert _reduced(report) == 3
        assert findings(report, RULE_REDUCED_REST_COUNT) == []

    def test_fourth_reduced_rest_is_an_infringement(self):
        blocks = LEAD + cycle(540, 540) * 4 + duty(240) + [("REST", 3000)]
        report = analyse_days(make_days(blocks))
        (finding,) = findings(report, RULE_REDUCED_REST_COUNT)
        assert finding["status"] == STATUS_INFRINGEMENT
        assert (finding["measured"], finding["limit"], finding["unit"]) == (4, 3, "count")

    def test_weekly_rest_resets_the_reduced_count(self):
        blocks = LEAD + cycle(540, 540) * 2 + cycle(540, 24 * 60) + cycle(540, 540) * 2 \
            + duty(240) + [("REST", 3000)]
        report = analyse_days(make_days(blocks))
        assert _reduced(report) == 4
        assert findings(report, RULE_REDUCED_REST_COUNT) == []

    def test_unknown_gap_instead_of_rest_is_indeterminate(self):
        report = _rest_report([("REST", 300), ("UNKNOWN", 360)])
        assert statuses(report, RULE_DAILY_REST) == [STATUS_INDETERMINATE]
        assert report["summary"]["infringements"] == 0

    def test_missing_day_is_indeterminate_never_an_infringement(self):
        days = make_days(LEAD + day_cycle(540) * 4 + [("REST", 3000)])
        del days[2]
        report = analyse_days(days)
        assert report["summary"]["infringements"] == 0
        assert STATUS_INDETERMINATE in statuses(report, RULE_DAILY_REST)

    def test_open_window_at_the_end_of_the_data_is_not_judged(self):
        report = analyse_days(make_days(LEAD + duty(540), recorded_until="15:45"))
        assert report["findings"] == []

    def test_window_without_rest_judged_when_data_covers_it(self):
        report = analyse_days(make_days(LEAD + duty(540, extra_work=24 * 60) + [("REST", 3000)]))
        assert statuses(report, RULE_DAILY_REST) == [STATUS_INFRINGEMENT]


# ── Art. 8(6): weekly rest ───────────────────────────────────────────────────
class TestWeeklyRest:
    def _interval(self, extra_work, transport=None):
        # Weekly rest ends Mon 06:00 (the lead). Five 24 h days, then a 24 h
        # duty that ends exactly 144 h later, then a 45 h weekly rest.
        last = duty(540)
        last = last + [("WORK", 1440 - length(last) + extra_work)]
        return analyse_days(make_days(LEAD + day_cycle(540) * 5 + last + [("REST", 45 * 60), ("WORK", 60)]),
                            transport=transport)

    def test_weekly_rest_starting_after_exactly_144_hours_is_compliant(self):
        assert findings(self._interval(0), RULE_WEEKLY_REST_START) == []

    def test_weekly_rest_starting_later_is_an_infringement_in_goods_transport(self):
        (finding,) = findings(self._interval(1, transport="goods"), RULE_WEEKLY_REST_START)
        assert finding["status"] == STATUS_INFRINGEMENT
        assert (finding["measured"], finding["limit"]) == (8641, 8640)

    def test_weekly_rest_starting_later_may_be_the_twelve_day_derogation(self):
        # Art. 8(6a): the rest before (the data opens inside it) may have been regular.
        (finding,) = findings(self._interval(1), RULE_WEEKLY_REST_START)
        assert finding["status"] == STATUS_INDETERMINATE
        assert "8(6a)" in finding["explanation"]

    def test_twelve_day_derogation_needs_a_regular_weekly_rest_before(self):
        blocks = LEAD + duty(240) + [("REST", 24 * 60)] + day_cycle(540) * 6 + duty(540) \
            + [("REST", 45 * 60), ("WORK", 60)]
        report = analyse_days(make_days(blocks))
        assert statuses(report, RULE_WEEKLY_REST_START) == [STATUS_INFRINGEMENT]

    def test_no_weekly_rest_in_eight_days(self):
        days = make_days(LEAD + day_cycle(480) * 8, pad="WORK")
        assert STATUS_INFRINGEMENT in statuses(analyse_days(days, transport="goods"), RULE_WEEKLY_REST_START)
        assert statuses(analyse_days(days), RULE_WEEKLY_REST_START) == [STATUS_INDETERMINATE]

    def test_no_weekly_rest_beyond_twelve_days_is_an_infringement(self):
        report = analyse_days(make_days(LEAD + day_cycle(480) * 14, pad="WORK"))
        assert STATUS_INFRINGEMENT in statuses(report, RULE_WEEKLY_REST_START)

    def _fortnight(self, first, second, transport=None):
        # Data from Sun 31 Dec: weeks of 1 and 8 January are fully covered.
        blocks = day_cycle(540) * 5 + duty(540) + [("REST", first)] \
            + day_cycle(540) * 5 + duty(540) + [("REST", second)] \
            + day_cycle(540) * 3 + duty(240)
        return analyse_days(make_days(blocks, start=SUNDAY_BEFORE, pad="WORK"), transport=transport)

    def test_regular_and_reduced_weekly_rest_is_compliant(self):
        report = self._fortnight(45 * 60, 24 * 60)
        assert findings(report, RULE_WEEKLY_REST_TWO_WEEKS) == []
        assert report["summary"]["by_rule"][RULE_WEEKLY_REST_TWO_WEEKS]["assessed"] == 1

    def test_two_reduced_weekly_rests_is_an_infringement_in_passenger_transport(self):
        report = self._fortnight(24 * 60, 24 * 60, transport="passenger")
        (finding,) = findings(report, RULE_WEEKLY_REST_TWO_WEEKS)
        assert finding["status"] == STATUS_INFRINGEMENT
        assert (finding["start"], finding["end"]) == ("2024-01-01T00:00Z", "2024-01-15T00:00Z")

    def test_two_consecutive_reduced_weekly_rests_may_be_the_goods_derogation(self):
        # Art. 8(6) third subparagraph; no four-week window is fully recorded.
        (finding,) = findings(self._fortnight(24 * 60, 24 * 60), RULE_WEEKLY_REST_TWO_WEEKS)
        assert finding["status"] == STATUS_INDETERMINATE
        assert "8(6) third subparagraph" in finding["explanation"]

    def test_reduced_weekly_rests_failing_the_four_week_condition_are_infringements(self):
        # Four reduced weekly rests, none regular, in the four fully recorded weeks of January.
        rests = [(d * 1440, 1440) for d in (6, 13, 20, 27)]
        report = analyse_days(make_days(schedule(rests, 29 * 1440), start=SUNDAY_BEFORE))
        assert statuses(report, RULE_WEEKLY_REST_TWO_WEEKS) == [STATUS_INFRINGEMENT] * 3
        assert findings(report, RULE_WEEKLY_REST_START) == []

    def test_four_week_window_counts_a_rest_across_its_edge(self):
        # Window 1-28 Jan: E (regular) runs Sun 31 Dec 03:00 → Tue 2 Jan, across the window's
        # start; B regular in the week of 8 Jan; two reduced rests on Sat 20 and Sat 27 Jan.
        # The weeks of 15 + 22 Jan lack a regular rest. Counting E, the window holds four weekly
        # rests, two regular, so the art. 8(6) derogation stays possible: indeterminate.
        with_edge = [(180, 2700), (13 * 1440, 2700), (20 * 1440, 1440), (27 * 1440, 1440)]
        report = analyse_days(make_days(schedule(with_edge, 29 * 1440), start=SUNDAY_BEFORE),
                              transport="goods")
        (finding,) = findings(report, RULE_WEEKLY_REST_TWO_WEEKS)
        assert (finding["start"], finding["status"]) == ("2024-01-15T00:00Z", STATUS_INDETERMINATE)
        assert "8(6) third subparagraph" in finding["explanation"]
        # Without E the window holds three weekly rests: the derogation is ruled out.
        report = analyse_days(make_days(schedule(with_edge[1:], 29 * 1440), start=SUNDAY_BEFORE),
                              transport="goods")
        assert (STATUS_INFRINGEMENT in statuses(report, RULE_WEEKLY_REST_TWO_WEEKS))
        assert [f["status"] for f in findings(report, RULE_WEEKLY_REST_TWO_WEEKS)
                if f["start"] == "2024-01-15T00:00Z"] == [STATUS_INFRINGEMENT]

    def test_a_rest_falling_in_two_weeks_is_not_counted_in_both(self):
        # Art. 8(9). Regular rests: A in the week of 1 Jan, R from Sat 13 to Mon 15 Jan, C in the
        # week of 15 Jan, none in the week of 22 Jan. Weeks 1+8 Jan need R in the week of 8 Jan,
        # weeks 15+22 Jan need it in the week of 15 Jan: it cannot count in both.
        rests = [(3 * 1440 + 720, 2700), (13 * 1440 + 720, 2700), (17 * 1440 + 720, 2700)]
        days = make_days(schedule(rests, 29 * 1440), start=SUNDAY_BEFORE)
        report = analyse_days(days, transport="goods")
        (finding,) = findings(report, RULE_WEEKLY_REST_TWO_WEEKS)
        assert finding["status"] == STATUS_INFRINGEMENT
        assert (finding["start"], finding["end"]) == ("2024-01-15T00:00Z", "2024-01-29T00:00Z")
        assert "8(9)" in finding["explanation"]
        assert report["summary"]["by_rule"][RULE_WEEKLY_REST_TWO_WEEKS]["assessed"] == 3

    def test_a_rest_falling_in_two_weeks_serves_the_pair_that_needs_it(self):
        # As above, but with a rest in the week of 22 Jan: R can go to the week of 8 Jan.
        rests = [(3 * 1440 + 720, 2700), (13 * 1440 + 720, 2700), (17 * 1440 + 720, 2700),
                 (24 * 1440 + 720, 2700)]
        report = analyse_days(make_days(schedule(rests, 29 * 1440), start=SUNDAY_BEFORE), transport="goods")
        assert findings(report, RULE_WEEKLY_REST_TWO_WEEKS) == []

    def test_a_rest_under_24_hours_is_no_weekly_rest(self):
        report = self._fortnight(45 * 60, 24 * 60 - 1)
        (finding,) = findings(report, RULE_WEEKLY_REST_TWO_WEEKS)
        assert finding["measured"] == 1

    def test_a_rest_spanning_a_whole_week_satisfies_the_two_weeks(self):
        # Leave from Fri 5 to Mon 15 January: one rest, but no week to fill.
        blocks = day_cycle(540) * 5 + duty(540) + [("REST", 10 * 1440)] + day_cycle(540) * 2 + duty(240)
        report = analyse_days(make_days(blocks, start=SUNDAY_BEFORE, pad="WORK"))
        assert report["summary"]["by_rule"][RULE_WEEKLY_REST_TWO_WEEKS]["assessed"] == 1
        assert findings(report, RULE_WEEKLY_REST_TWO_WEEKS) == []

    def test_unknown_weekend_is_indeterminate(self):
        blocks = day_cycle(540) * 5 + duty(540) + [("REST", 45 * 60)] \
            + day_cycle(540) * 5 + duty(540) + [("UNKNOWN", 30 * 60)] \
            + day_cycle(540) * 3 + duty(240)
        report = analyse_days(make_days(blocks, start=SUNDAY_BEFORE, pad="WORK"))
        assert statuses(report, RULE_WEEKLY_REST_TWO_WEEKS) == [STATUS_INDETERMINATE]
        assert STATUS_INFRINGEMENT not in statuses(report, RULE_WEEKLY_REST_START)
        # Read as not rest, the gap also leaves a day without rest; never claimed.
        # (Driving totals are the exception: recorded driving is never inferred,
        # so the 90 h this scenario drives does not depend on the gap.)
        assert all(f["status"] == STATUS_INDETERMINATE for f in report["findings"]
                   if f["unrecorded_min"] and f["rule"] != RULE_FORTNIGHTLY_DRIVING)


# ── Art. 8(2a): daily rest within 25 h (occasional passenger services) ──────
class TestPassengerDailyRest:
    # Duty 06:00 → 13:45 with 7 h of driving, work until 22:00, then 11 h of rest:
    # 8 h of it fall within 24 h, 9 h within 25 h.
    BLOCKS = LEAD + duty(420) + [("WORK", 495), ("REST", 660)] + duty(240) + [("REST", 3000)]

    def test_rest_within_25_hours_is_indeterminate_when_the_service_is_unknown(self):
        (finding,) = findings(analyse_days(make_days(self.BLOCKS, start=MONDAY_2024_1258)), RULE_DAILY_REST)
        assert finding["status"] == STATUS_INDETERMINATE
        assert "8(2a)" in finding["explanation"]

    def test_goods_transport_has_no_25_hour_window(self):
        report = analyse_days(make_days(self.BLOCKS, start=MONDAY_2024_1258), transport="goods")
        assert statuses(report, RULE_DAILY_REST) == [STATUS_INFRINGEMENT]

    def test_before_22_may_2024_there_is_no_25_hour_window(self):
        assert statuses(analyse_days(make_days(self.BLOCKS)), RULE_DAILY_REST) == [STATUS_INFRINGEMENT]

    def test_more_than_seven_hours_of_driving_rules_it_out(self):
        blocks = LEAD + duty(421) + [("WORK", 494), ("REST", 660)] + duty(240) + [("REST", 3000)]
        report = analyse_days(make_days(blocks, start=MONDAY_2024_1258))
        assert statuses(report, RULE_DAILY_REST) == [STATUS_INFRINGEMENT]

    def test_service_boundaries_are_unknown_so_every_use_stays_indeterminate(self):
        # Three 27-hour cycles in a row. Art. 8(2a) allows one use per service (two in one
        # of eight days or more), but the card does not record where a service ends.
        cycle_27h = duty(420) + [("WORK", 495), ("REST", 660)]
        blocks = LEAD + cycle_27h * 3 + duty(240) + [("REST", 3000)]
        report = analyse_days(make_days(blocks, start=MONDAY_2024_1258))
        assert statuses(report, RULE_DAILY_REST) == [STATUS_INDETERMINATE] * 3


# ── Out of scope, ferry / train (SpecificConditions) ─────────────────────────
OUT_BEGIN, OUT_END, CROSSING_BEGIN, CROSSING_END = 1, 2, 3, 4


class TestOutOfScope:
    # 06:00 → 18:30: 4h30 + 4h30 + 2h of driving (11 h), the last 2 h (16:30 → 18:30) out of scope.
    BLOCKS = LEAD + [("DRIVE", 270), ("REST", 45), ("DRIVE", 270), ("REST", 45), ("DRIVE", 120)]

    def test_without_the_condition_the_driving_counts(self):
        report = analyse_days(make_days(self.BLOCKS))
        assert statuses(report, RULE_DAILY_DRIVING) == [STATUS_INFRINGEMENT]

    def test_out_of_scope_driving_is_not_driving_time(self):
        conditions = [condition(16 * 60 + 30, OUT_BEGIN), condition(18 * 60 + 30, OUT_END)]
        report = analyse_days(make_days(self.BLOCKS), conditions)
        assert findings(report, RULE_DAILY_DRIVING) == []
        assert report["period"]["out_of_scope_min"] == 120

    def test_out_of_scope_driving_is_not_driving_for_the_week_either(self):
        conditions = [condition(16 * 60 + 30, OUT_BEGIN), condition(18 * 60 + 30, OUT_END)]
        timeline = build_timeline(make_days(self.BLOCKS), conditions)
        for favourable in (True, False):
            segments, drive_segments, _ = r561._interpret(timeline, favourable)
            assert sum(e - s for s, e, k in drive_segments if k == "DRIVE") == 540 * 60

    def test_an_end_without_its_begin_leaves_the_driving_in_doubt(self):
        report = analyse_days(make_days(self.BLOCKS), [condition(18 * 60 + 30, OUT_END)])
        (finding,) = findings(report, RULE_DAILY_DRIVING)
        assert finding["status"] == STATUS_INDETERMINATE
        assert "Out-of-scope" in finding["explanation"]

    def test_conditions_reach_the_analysis_from_a_parsed_result(self):
        result = {"metadata": {"is_vu": False, "generation": "G2 (Smart)"},
                  "activities": make_days(self.BLOCKS),
                  "specific_conditions": [condition(16 * 60 + 30, OUT_BEGIN), condition(18 * 60 + 30, OUT_END)]}
        assert findings(analyse_result(result), RULE_DAILY_DRIVING) == []


class TestOutOfScopeAcrossCardWithdrawals:
    """Annex IC, requirement 62: inserting or withdrawing the card closes an opened OUT condition."""

    #: Ten days of 06:00 → 16:15 with the card in and 10 h of driving broken once for 15 min,
    #: card out at night: every day breaks art. 6(1) and art. 7.
    SHIFT = [("DRIVE", 300), ("REST", 15), ("DRIVE", 300), ("UNKNOWN", 825)]
    BLOCKS = [("UNKNOWN", 360)] + SHIFT * 10

    def _report(self, *conditions):
        return analyse_days(make_days(self.BLOCKS, pad="UNKNOWN"), list(conditions))

    @staticmethod
    def _at(day, hour, minute=0):
        return day * 1440 + hour * 60 + minute

    def _days_with_infringements(self, report):
        return sorted({int(f["start"][8:10]) - 1 for f in findings(report, status=STATUS_INFRINGEMENT)
                       if f["rule"] in (RULE_BREAK, RULE_DAILY_DRIVING)})

    def test_a_begin_without_its_end_stops_at_the_withdrawal(self):
        report = self._report(condition(self._at(1, 7), OUT_BEGIN))
        assert report["period"]["out_of_scope_min"] == 9 * 60 + 15          # 07:00 → 16:15
        assert self._days_with_infringements(report) == [0, 2, 3, 4, 5, 6, 7, 8, 9]

    def test_an_end_without_its_begin_starts_at_the_insertion(self):
        report = self._report(condition(self._at(7, 12), OUT_END))
        assert report["period"]["out_of_scope_min"] == 6 * 60               # 06:00 → 12:00
        assert self._days_with_infringements(report) == [0, 1, 2, 3, 4, 5, 6, 8, 9]

    def test_a_pair_around_a_withdrawal_is_two_uncertain_halves(self):
        timeline = build_timeline(make_days(self.BLOCKS, pad="UNKNOWN"),
                                  [condition(self._at(1, 16), OUT_BEGIN), condition(self._at(6, 7), OUT_END)])
        t0 = timeline.start
        assert timeline.out_of_scope == (
            (t0 + self._at(1, 16) * 60, t0 + self._at(1, 16, 15) * 60, False),
            (t0 + self._at(6, 6) * 60, t0 + self._at(6, 7) * 60, False))

    def test_a_pair_within_one_insertion_stays_certain(self):
        timeline = build_timeline(make_days(self.BLOCKS, pad="UNKNOWN"),
                                  [condition(self._at(1, 8), OUT_BEGIN), condition(self._at(1, 9), OUT_END)])
        t0 = timeline.start
        assert timeline.out_of_scope == ((t0 + self._at(1, 8) * 60, t0 + self._at(1, 9) * 60, True),)

    def test_the_end_written_as_the_card_leaves_still_closes_its_begin(self):
        # The activity change keeps only the minute; the condition keeps the seconds.
        end = condition(self._at(1, 16, 15) + 0.75, OUT_END)
        timeline = build_timeline(make_days(self.BLOCKS, pad="UNKNOWN"),
                                  [condition(self._at(1, 16), OUT_BEGIN), end])
        assert [certain for _, _, certain in timeline.out_of_scope] == [True]

    def test_a_manual_entry_does_not_hide_that_the_card_was_out(self):
        days = make_days(self.BLOCKS, pad="UNKNOWN")
        for day in days:
            for change in day["changes"]:
                if not change["card_inserted"]:
                    change.update(crew=True, activity="REST")              # p=1, c=1: entered by hand
        report = analyse_days(days, [condition(self._at(1, 11), OUT_BEGIN)])
        assert report["period"]["out_of_scope_min"] == 5 * 60 + 15

    def _out(self, *conditions):
        """The OUT intervals as ``(start, end, certain)`` in minutes from the first day."""
        timeline = build_timeline(make_days(self.BLOCKS, pad="UNKNOWN"), list(conditions))
        return [((s - timeline.start) / 60, (e - timeline.start) / 60, c) for s, e, c in timeline.out_of_scope]

    def test_a_begin_while_the_card_is_out_stops_at_the_insertion(self):
        # The card is out from 16:15 to 06:00.
        begin = condition(self._at(1, 22), OUT_BEGIN)
        assert self._out(begin) == [(self._at(1, 22), self._at(2, 6), False)]
        assert self._out(begin, condition(self._at(2, 12), OUT_END)) == [
            (self._at(1, 22), self._at(2, 6), False), (self._at(2, 6), self._at(2, 12), False)]
        assert self._out(begin, condition(self._at(2, 6), OUT_END)) == [(self._at(1, 22), self._at(2, 6), True)]

    @pytest.mark.parametrize("end", [5 * 60 + 59.5, 6 * 60, 6 * 60 + 0.5])
    def test_an_end_written_as_the_card_goes_in_reaches_only_back_to_the_withdrawal(self, end):
        assert self._out(condition(self._at(2, 0) + end, OUT_END)) == [
            (self._at(1, 16, 15), self._at(2, 0) + end, False)]

    def test_an_end_written_as_the_card_leaves_reaches_back_to_the_insertion(self):
        assert self._out(condition(self._at(1, 16, 15), OUT_END)) == [
            (self._at(1, 6), self._at(1, 16, 15), False)]

    @pytest.mark.parametrize("begin, change", [((1, 5, 59), (1, 6)), ((1, 16, 14), (1, 16, 15))])
    def test_a_begin_in_the_minute_before_a_change_stops_at_it(self, begin, change):
        assert self._out(condition(self._at(*begin), OUT_BEGIN)) == [
            (self._at(*begin), self._at(*change), False)]

    def test_the_second_half_of_a_broken_pair_starts_where_the_card_last_moved(self):
        pair = (condition(self._at(1, 16), OUT_BEGIN), condition(self._at(1, 16, 17), OUT_END))
        assert self._out(*pair) == [(self._at(1, 16), self._at(1, 16, 15), False),
                                    (self._at(1, 16, 15), self._at(1, 16, 17), False)]
        # Ended as the card goes back in: it still cannot reach back before the first half.
        pair = (condition(self._at(1, 16), OUT_BEGIN), condition(self._at(2, 6), OUT_END))
        assert self._out(*pair) == [(self._at(1, 16), self._at(1, 16, 15), False),
                                    (self._at(1, 16, 15), self._at(2, 6), False)]

    def test_a_pair_entirely_while_the_card_is_out_is_left_alone(self):
        pair = (condition(self._at(1, 16, 20), OUT_BEGIN), condition(self._at(1, 17), OUT_END))
        assert self._out(*pair) == [(self._at(1, 16, 20), self._at(1, 17), True)]

    def test_a_begin_just_after_the_insertion_opens_a_condition_of_its_own(self):
        # The first Begin was entered as the card left; its End is not on record.
        begins = (condition(self._at(1, 16, 15) + 0.5, OUT_BEGIN), condition(self._at(2, 6) + 0.5, OUT_BEGIN))
        assert self._out(*begins) == [(self._at(1, 16, 15) + 0.5, self._at(2, 6), False),
                                      (self._at(2, 6) + 0.5, self._at(2, 16, 15), False)]

    def test_a_missing_day_counts_as_a_withdrawal(self):
        days = make_days([("DRIVE", 60)]) + make_days([("DRIVE", 60)], start=MONDAY + timedelta(days=3))
        timeline = build_timeline(days, [condition(30, OUT_BEGIN)])
        assert timeline.out_of_scope == ((timeline.start + 30 * 60, timeline.start + 86400, False),)


class TestFerryTrain:
    # Duty 06:00 → 15:45, rest 5h30, 30 min of driving (leaving the ferry) at 21:15,
    # rest 6 h to 03:45, next duty: no 9 h rest within 24 h unless art. 9(1) applies.
    # Without the interruption the rest totals 11h30, a regular daily rest.
    BLOCKS = LEAD + duty(540) + [("REST", 330), ("DRIVE", 30), ("REST", 360)] + duty(540) + [("REST", 3000)]
    CROSSING = [condition(16 * 60, CROSSING_BEGIN), condition(21 * 60 + 10, CROSSING_END)]

    def test_without_a_crossing_it_is_an_infringement(self):
        assert statuses(analyse_days(make_days(self.BLOCKS)), RULE_DAILY_REST)[0] == STATUS_INFRINGEMENT

    def test_interrupted_rest_on_a_crossing_is_indeterminate(self):
        report = analyse_days(make_days(self.BLOCKS), self.CROSSING, generation="G2 (Smart)")
        (finding,) = findings(report, RULE_DAILY_REST)
        assert finding["status"] == STATUS_INDETERMINATE
        assert "9(1)" in finding["explanation"]

    def test_generation_1_crossing_has_no_end(self):
        report = analyse_days(make_days(self.BLOCKS), [condition(16 * 60, CROSSING_BEGIN)], generation="G1 (Digital)")
        assert statuses(report, RULE_DAILY_REST) == [STATUS_INDETERMINATE]

    def test_interruptions_over_one_hour_are_not_joined(self):
        blocks = LEAD + duty(540) + [("REST", 330), ("DRIVE", 61), ("REST", 360)] + duty(540) + [("REST", 3000)]
        report = analyse_days(make_days(blocks), self.CROSSING, generation="G2 (Smart)")
        assert statuses(report, RULE_DAILY_REST)[0] == STATUS_INFRINGEMENT

    def test_rest_under_11_hours_without_the_interruption_is_not_joined(self):
        # 5 h + 5h30 = 10h30 of rest: not a regular daily rest, so art. 9(1) does not apply
        # (the 30 min of driving is not rest).
        blocks = LEAD + duty(540) + [("REST", 300), ("DRIVE", 30), ("REST", 330)] + duty(540) + [("REST", 3000)]
        conditions = [condition(16 * 60, CROSSING_BEGIN), condition(20 * 60 + 40, CROSSING_END)]
        report = analyse_days(make_days(blocks), conditions, generation="G2 (Smart)")
        assert statuses(report, RULE_DAILY_REST)[0] == STATUS_INFRINGEMENT

    def test_only_rest_inside_the_24_hour_window_counts(self):
        # Rest 21:00 → 00:00, 30 min of driving off the ferry, rest 00:30 → 09:00: 11h30 of rest
        # in all, but only 3 h + 5h30 = 8h30 of it before 06:00, the end of the 24-hour window.
        blocks = LEAD + duty(540) + [("WORK", 315), ("REST", 180), ("DRIVE", 30), ("REST", 510)] \
            + duty(240) + [("REST", 3000)]
        conditions = [condition(21 * 60 + 30, CROSSING_BEGIN), condition(23 * 60 + 50, CROSSING_END)]
        report = analyse_days(make_days(blocks), conditions, generation="G2 (Smart)", transport="goods")
        assert statuses(report, RULE_DAILY_REST)[0] == STATUS_INFRINGEMENT

    def test_at_most_two_interruptions_and_one_hour_per_rest_over_several_crossings(self):
        h, m = 3600, 60
        segs = [(0, 4 * h, "REST"), (4 * h, 4 * h + 25 * m, "DRIVE"),
                (4 * h + 25 * m, 8 * h, "REST"), (8 * h, 8 * h + 25 * m, "WORK"),
                (8 * h + 25 * m, 12 * h, "REST"), (12 * h, 12 * h + 25 * m, "DRIVE"),
                (12 * h + 25 * m, 16 * h, "REST"), (16 * h, 17 * h, "DRIVE")]
        crossings = [(4 * h, 4 * h + 30 * m), (8 * h, 8 * h + 30 * m), (12 * h, 12 * h + 30 * m)]
        bridges = r561._crossing_interruptions(segs, crossings)
        assert bridges == [(4 * h, 4 * h + 25 * m), (8 * h, 8 * h + 25 * m)]
        runs = r561._rest_runs(segs, bridges, 0, 17 * h)
        assert [(r.start, r.end, r.length) for r in runs] == [
            (0, 12 * h, 11 * h + 10 * m), (12 * h + 25 * m, 16 * h, 3 * h + 35 * m)]

    def test_a_rest_interrupted_five_times_is_not_split_into_two_rests(self):
        # Six pieces of 3h40 of rest with five 20 min interruptions on one crossing: two groups
        # of two interruptions would make two 11 h rests; the rest holds at most two in all.
        h, m = 3600, 60
        segs, t = [], 0
        for k in range(6):
            segs.append((t, t + 220 * m, "REST"))
            t += 220 * m
            if k < 5:
                segs.append((t, t + 20 * m, "DRIVE"))
                t += 20 * m
        segs.append((t, t + h, "DRIVE"))
        bridges = r561._crossing_interruptions(segs, [(0, t)])
        assert len(bridges) == 2
        runs = r561._rest_runs(segs, bridges, 0, t + h)
        assert [r.length for r in runs].count(11 * h) == 1

    def test_five_interruptions_keep_the_infringement(self):
        blocks = LEAD + duty(540) + [("REST", 220), ("DRIVE", 20)] * 5 + [("REST", 220)] \
            + duty(540) + [("REST", 3000)]
        conditions = [condition(15 * 60 + 45, CROSSING_BEGIN), condition(15 * 60 + 45 + 1420, CROSSING_END)]
        report = analyse_days(make_days(blocks), conditions, generation="G2 (Smart)", transport="goods")
        assert STATUS_INFRINGEMENT in statuses(report, RULE_DAILY_REST)

    def test_known_limit_two_rests_on_close_crossings_form_one_chain(self):
        # Known limit (see _crossing_interruptions): 11 h of rest, 30 min, 5 h, 30 min, 6 h on two
        # close crossings may be two rests, but they form one chain: one group of interruptions
        # (here both, 1 h in total) is joined into a single 22 h rest. This pins today's outcome.
        h, m = 3600, 60
        segs = [(0, h, "DRIVE"), (h, 12 * h, "REST"), (12 * h, 12 * h + 30 * m, "DRIVE"),
                (12 * h + 30 * m, 17 * h + 30 * m, "REST"), (17 * h + 30 * m, 18 * h, "DRIVE"),
                (18 * h, 24 * h, "REST"), (24 * h, 26 * h, "DRIVE")]
        bridges = r561._crossing_interruptions(segs, [(11 * h, 13 * h), (17 * h, 19 * h)])
        assert bridges == [(12 * h, 12 * h + 30 * m), (17 * h + 30 * m, 18 * h)]
        (run,) = r561._rest_runs(segs, bridges, 0, 26 * h)
        assert (run.start, run.end, run.length) == (h, 24 * h, 22 * h)

    def test_interruptions_never_count_as_rest(self):
        # 23h45 of rest around a 30 min interruption: the joined run is still under 24 h.
        h, m = 3600, 60
        segs = [(0, h, "DRIVE"), (h, 13 * h, "REST"), (13 * h, 13 * h + 30 * m, "WORK"),
                (13 * h + 30 * m, 25 * h + 15 * m, "REST"), (25 * h + 15 * m, 30 * h, "DRIVE")]
        bridges = r561._crossing_interruptions(segs, [(12 * h, 14 * h)])
        (run,) = r561._rest_runs(segs, bridges, 0, 30 * h)
        assert (run.start, run.end, run.length) == (h, 25 * h + 15 * m, 23 * h + 45 * m)
        assert run.length < r561.REDUCED_WEEKLY_REST_MIN * 60
        assert run.net_until(13 * h + 30 * m) == 12 * h

    def test_crossing_driving_still_counts_as_driving(self):
        timeline = build_timeline(make_days(self.BLOCKS), self.CROSSING, "G2 (Smart)")
        segments, drive_segments, bridges = r561._interpret(timeline, favourable=True)
        assert sum(e - s for s, e, k in drive_segments if k == "DRIVE") == (540 * 2 + 30) * 60
        assert len(bridges) == 1 and bridges[0][1] - bridges[0][0] == 30 * 60


class TestConditionIntervals:
    T0 = r561._day_start(MONDAY)

    def _intervals(self, records, generation=None):
        return r561.condition_intervals(records, self.T0, self.T0 + 2 * 86400, generation)

    def test_pairs(self):
        out, crossings = self._intervals([condition(60, OUT_BEGIN), condition(120, OUT_END),
                                          condition(600, CROSSING_BEGIN), condition(700, CROSSING_END)])
        assert out == ((self.T0 + 3600, self.T0 + 7200, True),)
        assert crossings == ((self.T0 + 36000, self.T0 + 42000),)

    def test_open_begin_runs_to_the_end_of_the_data_uncertain(self):
        out, _ = self._intervals([condition(60, OUT_BEGIN)])
        assert out == ((self.T0 + 3600, self.T0 + 2 * 86400, False),)

    def test_generation_1_ignores_type_4(self):
        _, crossings = self._intervals([condition(600, CROSSING_END)], generation="G1 (Digital)")
        assert crossings == ()

    def test_each_record_may_carry_its_own_generation(self):
        # Merged downloads: a G1 crossing (one time) and a G2 Begin/End pair.
        records = [{**condition(60, CROSSING_BEGIN), "generation": "G1 (Digital)"},
                   {**condition(600, CROSSING_BEGIN), "generation": "G2 (Smart)"},
                   {**condition(700, CROSSING_END), "generation": "G2 (Smart)"}]
        _, crossings = self._intervals(records, generation="G2 (Smart)")
        assert crossings == ((self.T0 + 3600, self.T0 + 3600 + r561.G1_CROSSING_SPAN_S),
                             (self.T0 + 36000, self.T0 + 42000))

    def test_bad_records_are_ignored(self):
        out, crossings = self._intervals([{"timestamp": "garbage", "type_code": 1}, {"type_code": 9}, "x"])
        assert (out, crossings) == ((), ())


# ── Long runs of days without a record ───────────────────────────────────────
class TestLongGaps:
    #: Five days of 11 h of driving: each breaks art. 6(1).
    WEEK = [("DRIVE", 270), ("REST", 45), ("DRIVE", 270), ("REST", 45), ("DRIVE", 120), ("REST", 690)] * 5

    def _days(self, missing):
        """Two such weeks with ``missing`` days without a record between them."""
        return make_days(self.WEEK) + make_days(self.WEEK, start=MONDAY + timedelta(days=5 + missing))

    def test_years_apart_the_days_between_are_left_out_and_said_so(self):
        report = analyse_days(self._days(3 * 365))
        (gap,) = report["not_analysed"]
        assert (gap["start"], gap["end"], gap["reason"]) == ("2024-02-03T00:00Z", "2026-12-08T00:00Z", "no_records")
        assert "1095 days" in gap["explanation"]
        assert "art. 8(4)) are counted afresh" in gap["explanation"]
        assert len(findings(report, RULE_DAILY_DRIVING, STATUS_INFRINGEMENT)) == 10
        assert report["summary"]["indeterminate"] < 20
        assert not [f for f in report["findings"] if gap["start"] < f["start"] < gap["end"]]
        assert any(line.startswith(f"Not analysed (UTC): {gap['start']} to {gap['end']}.")
                   for line in format_report(report))

    def test_one_wrong_date_does_not_fill_the_report(self):
        days = make_days(self.WEEK) + make_days([("DRIVE", 60)], start=date(2027, 5, 3))
        report = analyse_days(days)
        assert len(report["not_analysed"]) == 1
        assert len(report["findings"]) < 20

    def test_infringements_on_both_sides_are_those_of_each_stretch_alone(self):
        def infringements(days):
            return [(f["rule"], f["start"], f["end"])
                    for f in findings(analyse_days(days), status=STATUS_INFRINGEMENT)]
        later = make_days(self.WEEK, start=MONDAY + timedelta(days=5 + 400))
        assert infringements(self._days(400)) == infringements(make_days(self.WEEK)) + infringements(later)

    def test_a_gap_of_eight_weeks_is_still_analysed(self):
        assert "not_analysed" not in analyse_days(self._days(r561.LONG_GAP_DAYS))
        assert "not_analysed" in analyse_days(self._days(r561.LONG_GAP_DAYS + 1))


# ── Report shape ─────────────────────────────────────────────────────────────
class TestReport:
    BLOCKS = LEAD + [("DRIVE", 300)] + [("REST", 60)] + day_cycle(601) + [("UNKNOWN", 600)] + duty(300)

    def test_every_finding_is_marked_indicative(self):
        report = analyse_days(make_days(self.BLOCKS))
        assert report["findings"]
        for finding in report["findings"]:
            assert finding["indicative"] is True
            assert finding["explanation"].endswith(FINDING_NOTICE)
            assert set(finding) >= {"rule", "article", "status", "start", "end", "measured", "limit",
                                    "unit", "explanation"}
        assert "not a legal determination" in report["disclaimer"]
        assert report["not_modelled"]

    def test_summary_counts_match_the_findings(self):
        report = analyse_days(make_days(self.BLOCKS))
        summary = report["summary"]
        assert summary["infringements"] == len(findings(report, status=STATUS_INFRINGEMENT))
        assert summary["indeterminate"] == len(findings(report, status=STATUS_INDETERMINATE))
        assert sum(item["infringement"] + item["indeterminate"] for item in summary["by_rule"].values()) \
            == len(report["findings"])

    def test_deterministic_and_json_serialisable(self):
        days = make_days(self.BLOCKS)
        first = analyse_days(days)
        assert first == analyse_days(json.loads(json.dumps(days)))
        json.dumps(first)

    def test_vehicle_unit_is_not_analysed(self):
        report = analyse_result({"metadata": {"is_vu": True}, "activities": make_days(self.BLOCKS)})
        assert report["status"] == "not_applicable"
        assert report["findings"] == []

    def test_card_result_is_analysed(self):
        report = analyse_result({"metadata": {"is_vu": False}, "activities": make_days(self.BLOCKS)})
        assert report["status"] == "analysed"

    def test_text_report(self):
        lines = format_report(analyse_days(make_days(self.BLOCKS)))
        text = "\n".join(lines)
        assert "561/2006" in text and "[INFRINGEMENT]" in text and "Not modelled:" in text
        vu = "\n".join(format_report(analyse_result({"metadata": {"is_vu": True}})))
        assert "Vehicle-unit download" in vu
