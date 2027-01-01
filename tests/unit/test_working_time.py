"""Working time of a mobile worker (Dir. 2002/15/EC, D.Lgs. 234/2007), core/analysis/working_time.py.

Synthetic driver cards only. The cases T1-T18 are those of the specification.
"""
from datetime import timedelta

import pytest

from core.analysis import working_time as wt
from tests.unit.test_regulation_561 import MONDAY, OUT_BEGIN, OUT_END, condition, make_days

INF, CHECK = wt.STATUS_INFRINGEMENT, wt.STATUS_INDETERMINATE
DAY = 1440


def at(hhmm, day=0):
    """A REST lead up to ``hhmm`` of the ``day``-th day."""
    hours, minutes = map(int, hhmm.split(":"))
    return ("REST", day * DAY + hours * 60 + minutes)


def run(*blocks, **kwargs):
    """``blocks`` from Monday 00:00, between whole days of rest, so no working day is
    cut by an edge of the data (unless ``recorded_until`` ends them)."""
    tail = [] if "recorded_until" in kwargs else [("REST", DAY)]
    return wt.analyse_days(make_days([("REST", DAY), *blocks, *tail], start=MONDAY - timedelta(days=1), **kwargs))


def results(report):
    return sorted((f["rule"], f["status"]) for f in report["findings"])


def codes(report):
    return {note["code"] for note in report["notes"]}


def weeks_of(count, day_blocks, days_a_week=5, start_at=360):
    """``count`` weeks of ``days_a_week`` equal working days from Monday."""
    blocks = []
    used = sum(minutes for _kind, minutes in day_blocks)
    for _week in range(count):
        for day in range(7):
            if day < days_a_week:
                blocks += [("REST", start_at), *day_blocks, ("REST", DAY - start_at - used)]
            else:
                blocks.append(("REST", DAY))
    return blocks


TEN_HOURS = [("WORK", 300), ("REST", 45), ("WORK", 300)]


# ── The specification's cases ────────────────────────────────────────────────
def test_t1_late_shift_is_only_possibly_night_work():
    report = run(at("21:00"), ("WORK", 240))
    assert report["findings"] == []
    assert report["totals"]["possible_night_work_days"] == 1
    assert report["totals"]["night_work_days"] == 0
    assert "possible_night" in codes(report)


def test_t2_seven_hours_before_the_first_break():
    report = run(at("18:00"), ("WORK", 420), ("REST", 30), ("WORK", 60))
    assert results(report) == [(wt.RULE_CONSECUTIVE, INF)]
    finding = report["findings"][0]
    assert (finding["measured"], finding["limit"]) == (420, 360)
    assert (finding["start"], finding["end"]) == ("2024-01-01T18:00Z", "2024-01-02T01:00Z")


def test_t3_sixty_minutes_of_break_in_a_long_night_shift():
    assert run(at("20:00"), ("WORK", 300), ("REST", 60), ("WORK", 270))["findings"] == []


def test_t4_thirty_minutes_over_nine_hours():
    report = run(at("20:00"), ("WORK", 300), ("REST", 30), ("WORK", 300))
    assert results(report) == [(wt.RULE_BREAKS, INF)]
    finding = report["findings"][0]
    assert (finding["measured"], finding["limit"], finding["work_min"]) == (30, 45, 600)


def test_t5_night_work_over_ten_hours_is_to_be_checked():
    report = run(at("21:00"), ("WORK", 300), ("REST", 20), ("WORK", 310))
    assert results(report) == [(wt.RULE_BREAKS, INF), (wt.RULE_NIGHT, CHECK)]
    night = next(f for f in report["findings"] if f["rule"] == wt.RULE_NIGHT)
    assert (night["measured"], night["limit"]) == (610, 600)
    assert night["reasons"] == ["night_derogation"]
    assert "derogate" in night["explanation"]
    assert "work between 01:00 and 04:00 UTC, which may be night work" in night["explanation"]


def test_t6_two_parts_of_fifteen_minutes_add_up():
    assert run(at("06:00"), ("WORK", 180), ("REST", 15), ("WORK", 180), ("REST", 15),
               ("WORK", 120))["findings"] == []


def test_t7_ten_minutes_are_not_a_break():
    report = run(at("06:00"), ("WORK", 180), ("REST", 10), ("WORK", 240))
    assert results(report) == [(wt.RULE_BREAKS, INF), (wt.RULE_CONSECUTIVE, INF)]
    consecutive = next(f for f in report["findings"] if f["rule"] == wt.RULE_CONSECUTIVE)
    assert consecutive["measured"] == 420        # the 10 minutes are not work


def test_t8_unrecorded_time_may_be_a_break():
    report = run(at("06:00"), ("DRIVE", 240), ("UNKNOWN", 120), ("DRIVE", 240))
    assert results(report) == [(wt.RULE_BREAKS, CHECK), (wt.RULE_CONSECUTIVE, CHECK)]
    assert all("unrecorded" in f["reasons"] for f in report["findings"])
    assert report["summary"]["infringements"] == 0
    assert report["totals"]["unrecorded_in_working_days_min"] == 120


def test_t9_availability_is_not_working_time():
    report = run(at("06:00"), ("AVAILABLE", 720), ("DRIVE", 240))
    assert report["findings"] == []
    assert report["totals"]["working_min"] == 240
    assert report["totals"]["available_min"] == 720
    (note,) = [n["text"] for n in report["notes"] if n["code"] == "availability"]
    assert "national law or a collective agreement may say otherwise" in note


def test_t10_the_week_changes_at_monday_midnight():
    report = run(("REST", 6 * DAY + 1380), ("WORK", 180))
    assert [(w["start"], w["working_min"]) for w in report["weeks"] if w["working_min"]] == [
        ("2024-01-01", 60), ("2024-01-08", 120)]


def test_t11_a_week_of_sixty_one_hours_is_to_be_checked():
    day = [("WORK", 300), ("REST", 45), ("WORK", 310)]
    report = wt.analyse_days(make_days(weeks_of(1, day, days_a_week=6)))
    assert results(report) == [(wt.RULE_WEEK, CHECK)]
    assert report["findings"][0]["measured"] == 61 * 60
    assert report["findings"][0]["reasons"] == ["week_derogation"]
    assert "allowed only if the 4-month average" in report["findings"][0]["explanation"]


def test_t12_fifty_hours_a_week_for_four_months():
    report = wt.analyse_days(make_days(weeks_of(22, TEN_HOURS)))
    assert results(report) == [(wt.RULE_AVERAGE, CHECK)]
    finding = report["findings"][0]
    assert finding["limit"] == 48 * 60 and 48 * 60 < finding["measured"] <= 51 * 60
    assert finding["weeks_without_data"] == 0
    assert report["weeks"][0]["average_4_months_min"] is None
    assert report["weeks"][-1]["average_4_months_min"] > 48 * 60


def test_t13_weeks_without_data_leave_the_average_to_be_checked():
    days = make_days(weeks_of(20, TEN_HOURS))
    del days[7 * 8:7 * 11]                       # three whole weeks with no day record
    report = wt.analyse_days(days)
    assert results(report) == [(wt.RULE_AVERAGE, CHECK)]
    finding = report["findings"][0]
    assert finding["weeks_without_data"] == 3 and "missing_weeks" in finding["reasons"]
    assert "cannot be judged" in finding["explanation"]


def test_t14_midnight_does_not_reset_the_work():
    report = run(at("20:00"), ("WORK", 480))
    assert results(report) == [(wt.RULE_BREAKS, INF), (wt.RULE_CONSECUTIVE, INF)]


def test_t15_work_inside_the_night_window_counts_as_night_work():
    report = run(at("02:30"), ("WORK", 30))
    assert report["findings"] == []
    assert (report["totals"]["possible_night_work_days"], report["totals"]["night_work_days"]) == (0, 1)
    assert "possible_night" not in codes(report)


@pytest.mark.parametrize("start, minutes, possible", [
    ("20:00", 59, 0),           # ends at 20:59
    ("20:00", 60, 0),           # ends at 21:00, where the window starts
    ("20:59", 2, 1),            # one minute inside
    ("21:00", 1, 1),
    ("23:30", 60, 1),           # across midnight
    ("00:00", 30, 1),
    ("06:59", 1, 1),
    ("07:00", 60, 0),           # where the window ends
])
def test_the_edges_of_the_possible_night(start, minutes, possible):
    report = run(at(start), ("WORK", minutes))
    totals = report["totals"]
    assert (totals["possible_night_work_days"], totals["night_work_days"]) == (possible, 0)
    assert report["findings"] == []
    assert ("possible_night" in codes(report)) == bool(possible)


def test_possible_night_from_sunday_into_monday_is_one_day():
    # Sunday 22:00 to Monday 01:00: one working day across the midnight that starts a week.
    report = run(at("22:00", 6), ("WORK", 180))
    assert report["totals"]["possible_night_work_days"] == 1
    assert [(w["start"], w["working_min"]) for w in report["weeks"] if w["working_min"]] == [
        ("2024-01-01", 120), ("2024-01-08", 60)]


def test_the_possible_night_adds_no_result():
    # Over 10 h of work that touches 21:00-00:05 only: a note, never a night result.
    report = run(at("13:00"), ("WORK", 300), ("REST", 45), ("WORK", 320))
    assert report["totals"]["possible_night_work_days"] == 1
    assert [f for f in report["findings"] if f["rule"] == wt.RULE_NIGHT] == []
    assert report["night_across_days"] == []


def test_t16_t17_notes_on_other_employers_and_the_self_employed():
    report = wt.analyse_days(make_days(weeks_of(1, [("WORK", 240), ("REST", 30), ("WORK", 240)])))
    assert report["findings"] == []
    assert {"other_employers", "self_employed", "utc", "derogations", "reference_period"} <= codes(report)


def test_t18_no_penalties_and_no_infringement_beyond_the_breaks():
    report = wt.analyse_days(make_days(weeks_of(22, [("WORK", 300), ("REST", 45), ("WORK", 320)],
                                                days_a_week=6)))
    assert {f["rule"] for f in report["findings"]} == {wt.RULE_WEEK, wt.RULE_AVERAGE}
    assert {f["status"] for f in report["findings"]} == {CHECK}
    text = "\n".join(wt.format_report(report))
    assert "[INFRINGEMENT]" not in text and "[TO BE CHECKED]" in text
    assert "€" not in text and "EUR " not in text


# ── Doubt never makes an infringement ────────────────────────────────────────
def test_availability_between_two_stretches_is_to_be_checked():
    report = run(at("06:00"), ("WORK", 240), ("AVAILABLE", 60), ("WORK", 180))
    assert results(report) == [(wt.RULE_BREAKS, CHECK), (wt.RULE_CONSECUTIVE, CHECK)]
    assert all(f["reasons"] == ["availability"] for f in report["findings"])


def test_a_doubt_too_short_to_hold_the_break_leaves_the_infringement():
    report = run(at("06:00"), ("WORK", 300), ("UNKNOWN", 20), ("WORK", 300))
    assert (wt.RULE_BREAKS, INF) in results(report)     # 20 min cannot make 45


def test_seven_hours_on_one_side_of_a_doubt_stay_an_infringement():
    report = run(at("06:00"), ("WORK", 420), ("UNKNOWN", 60), ("WORK", 60))
    assert results(report) == [(wt.RULE_BREAKS, CHECK), (wt.RULE_CONSECUTIVE, INF)]


def test_data_that_end_inside_the_day_leave_the_break_total_open():
    report = run(at("06:00"), ("WORK", 300), ("REST", 20), ("WORK", 280), recorded_until="16:00")
    assert results(report) == [(wt.RULE_BREAKS, CHECK)]
    assert report["findings"][0]["reasons"] == ["data_edge"]


def test_nine_unrecorded_hours_end_the_working_day():
    report = run(at("06:00"), ("WORK", 330), ("UNKNOWN", 540), ("WORK", 330))
    assert report["findings"] == []


def test_data_that_start_inside_the_day_leave_the_break_total_open():
    report = wt.analyse_days(make_days([("REST", 360), ("WORK", 420), ("REST", 10), ("WORK", 60)]))
    assert (wt.RULE_BREAKS, CHECK) in results(report)
    assert (wt.RULE_CONSECUTIVE, INF) in results(report)   # 7 h proven, whatever came before


def test_a_rest_shorter_than_nine_hours_joins_the_days_and_counts_as_break():
    assert run(at("06:00"), ("WORK", 330), ("REST", 480), ("WORK", 330))["findings"] == []


def test_n2_work_at_02_03_utc_is_night_work_to_be_checked():
    # 03:00-04:00 local at UTC+1 (Italy, winter) is 02:00-03:00 UTC: an 11 h working day
    # that includes it must produce the night result (To be checked), not nothing.
    report = run(at("18:00"), *TEN_HOURS[:1], ("REST", 45), ("WORK", 120), ("WORK", 240), ("WORK", 30))
    assert (wt.RULE_NIGHT, CHECK) in results(report)
    assert report["totals"]["night_work_days"] == 1
    assert all(f["status"] == CHECK for f in report["findings"] if f["rule"] == wt.RULE_NIGHT)


def test_d1_out_driving_alone_never_gives_an_infringement():
    # 01:00-08:00 recorded as out-of-scope driving (OUT): counted as work in the
    # unfavourable reading (7 h without a break), as rest in the favourable one: the
    # result is To be checked, never an infringement.
    days = make_days([("REST", DAY), ("REST", 60), ("DRIVE", 420), ("REST", 45), ("DRIVE", 120)],
                     start=MONDAY - timedelta(days=1))
    conditions = [condition(60, OUT_BEGIN), condition(480, OUT_END)]
    report = wt.analyse_days(days, conditions)
    assert ("consecutive_work", CHECK) in results(report)
    assert report["summary"]["infringements"] == 0
    finding = next(f for f in report["findings"] if f["rule"] == wt.RULE_CONSECUTIVE)
    assert "out_of_scope" in finding["reasons"]
    assert report["totals"]["out_of_scope_min"] == 420
    assert "out_of_scope" in codes(report)


def test_d1_out_driving_plus_proven_work_still_stands_as_infringement():
    # Two hours of OUT driving then seven hours of work without a break: the seven
    # hours stand in both readings, so the infringement remains.
    days = make_days([("REST", DAY), ("DRIVE", 120), ("WORK", 420), ("REST", 60)],
                     start=MONDAY - timedelta(days=1))
    conditions = [condition(0, OUT_BEGIN), condition(120, OUT_END)]
    report = wt.analyse_days(days, conditions)
    assert ("consecutive_work", INF) in results(report)
    assert report["summary"]["infringements"] >= 1
    assert report["totals"]["out_of_scope_min"] == 120
    consecutive, = [f for f in report["findings"] if f["rule"] == wt.RULE_CONSECUTIVE]
    assert (consecutive["start"], consecutive["measured"]) == ("2024-01-01T02:00Z", 420)
    breaks, = [f for f in report["findings"] if f["rule"] == wt.RULE_BREAKS]
    assert (breaks["start"], breaks["work_min"], breaks["limit"]) == ("2024-01-01T02:00Z", 420, 30)


def test_d1_out_between_two_proven_stretches_keeps_both_separate():
    days = make_days([("REST", DAY), ("WORK", 420), ("DRIVE", 540), ("WORK", 420), ("REST", DAY)],
                     start=MONDAY - timedelta(days=1))
    report = wt.analyse_days(days, [condition(420, OUT_BEGIN), condition(960, OUT_END)])
    for rule in (wt.RULE_CONSECUTIVE, wt.RULE_BREAKS):
        findings = [f for f in report["findings"] if f["rule"] == rule]
        assert [(f["status"], f["start"], f["end"]) for f in findings] == [
            (INF, "2024-01-01T00:00Z", "2024-01-01T07:00Z"),
            (INF, "2024-01-01T16:00Z", "2024-01-01T23:00Z")]
        if rule == wt.RULE_CONSECUTIVE:
            assert [f["measured"] for f in findings] == [420, 420]
        else:
            assert [(f["work_min"], f["limit"]) for f in findings] == [(420, 30), (420, 30)]
    night, = [f for f in report["findings"] if f["rule"] == wt.RULE_NIGHT]
    assert night["status"] == CHECK and "out_of_scope" in night["reasons"]


def test_d1_out_at_the_data_edge_cannot_make_a_doubtful_break_total_certain():
    # Only the favourable reading closes the day at the start of the data.
    days = make_days([("DRIVE", 540), ("WORK", 420), ("REST", DAY)])
    report = wt.analyse_days(days, [condition(0, OUT_BEGIN), condition(540, OUT_END)])
    breaks, = [f for f in report["findings"] if f["rule"] == wt.RULE_BREAKS]
    assert breaks["status"] == CHECK and "out_of_scope" in breaks["reasons"]
    assert breaks["work_min"] == 420


# ── 10 hours: one working day is a result; two counted together are only noted ──
def test_over_ten_hours_only_across_two_working_days_is_no_result():
    # 06:00-16:45, 9h15 of rest, then night work 02:00-06:00: 14 h of work in 24.
    report = run(at("06:00"), *TEN_HOURS, ("REST", 555), ("WORK", 240))
    assert report["findings"] == [] and report["summary"]["indeterminate"] == 0
    assert report["night_across_days"] == [{"start": "2024-01-01T06:00Z", "end": "2024-01-02T06:00Z",
                                            "measured": 840, "limit": 600, "unit": "min"}]
    (note,) = [n["text"] for n in report["notes"] if n["code"] == "night_across_days"]
    assert note.startswith("1 period(s)") and '"in each 24 period"' in note and "uncertain" in note
    text = "\n".join(wt.format_report(report))
    assert "only across two working days" in text
    assert "2024-01-01T06:00Z -> 2024-01-02T06:00Z  14h00" in text and note in text


def test_a_long_day_whose_night_work_is_the_next_days_is_no_result():
    # 10h30 by day, 06:00-17:15, then 02:30-04:30: the night work is the next day's.
    day = [("WORK", 315), ("REST", 45), ("WORK", 315)]
    report = run(at("06:00"), *day, ("REST", 555), ("WORK", 120))
    assert wt.RULE_NIGHT not in {f["rule"] for f in report["findings"]}
    assert [p["measured"] for p in report["night_across_days"]] == [750]


def test_one_day_over_ten_hours_is_a_result_and_the_others_are_listed_apart():
    # Monday 21:00: 10h10 of night work in one day. Thursday and Friday: 14 h in 24.
    report = run(at("21:00"), ("WORK", 300), ("REST", 45), ("WORK", 310),
                 ("REST", 3 * DAY - 655 - 900), *TEN_HOURS, ("REST", 555), ("WORK", 240))
    assert results(report) == [(wt.RULE_NIGHT, CHECK)]
    assert report["findings"][0]["measured"] == 610
    assert report["findings"][0]["reasons"] == ["night_derogation"]
    assert [p["measured"] for p in report["night_across_days"]] == [840]


def test_no_periods_across_two_days_no_note():
    report = run(at("06:00"), ("WORK", 240))
    assert report["night_across_days"] == [] and "night_across_days" not in codes(report)


def test_no_night_work_no_ten_hour_limit():
    assert run(at("06:00"), ("WORK", 330), ("REST", 45), ("WORK", 330))["findings"] == []


def test_a_week_with_no_data_has_no_row():
    days = make_days(weeks_of(3, TEN_HOURS))
    del days[7:14]
    assert [w["start"] for w in wt.analyse_days(days)["weeks"]] == [
        (MONDAY + timedelta(weeks=n)).isoformat() for n in (0, 2)]


def test_vehicle_unit_and_empty_downloads():
    assert wt.analyse_result({"metadata": {"is_vu": True}})["status"] == "not_applicable"
    assert wt.analyse_result({"activities": []})["status"] == "no_data"
    assert wt.format_report(wt.analyse_result(None))[-2] == "No dated activity record to analyse."
