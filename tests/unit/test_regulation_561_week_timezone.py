"""F05: the weeks of art. 4(i) of Regulation (EC) No 561/2006 in a chosen time zone.

The Regulation names no time zone for the week; UTC (what the tachograph records)
is the default and a zone of the IANA database may be chosen. Instants, rests and
results stay UTC; only where the weeks start and end moves, so a week is 167 h or
169 h long around a change of the clock. All data are invented.
"""
import random
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.analysis import regulation_561 as r561
from core.analysis.regulation_561 import RULE_WEEKLY_DRIVING, analyse_days, analyse_result, format_report
from tests.unit.test_regulation_561 import make_days
from tests.unit.test_regulation_561_split import DENSE_REDUCED, LONG_YEAR, _long_rests

ROOT = Path(__file__).resolve().parents[2]
H, D = 3600, 86400


def _utc(*parts):
    return int(datetime(*parts, tzinfo=timezone.utc).timestamp())


def test_utc_is_the_default_and_the_report_says_so():
    days = make_days(_long_rests(3, days=28, share=0.2, hours=(26, 30, 48, 60), pieces=(120, 300, 600)), pad="WORK")
    default = analyse_days(days)
    assert default["week_timezone"] == "UTC"
    assert analyse_days(days, week_timezone="UTC") == default
    assert analyse_result({"activities": days, "metadata": {}})["week_timezone"] == "UTC"
    assert analyse_result({"metadata": {"is_vu": True}}, week_timezone="Europe/Rome")["week_timezone"] == "Europe/Rome"
    assert analyse_days([], week_timezone="Europe/Rome")["week_timezone"] == "Europe/Rome"


@pytest.mark.parametrize("name", ["Europe/Nowhere", "", "  ", "../etc/passwd", "UTC+2", None, 3])
def test_a_name_that_is_no_zone_is_an_error_not_utc(name):
    with pytest.raises(ValueError, match="time zone"):
        analyse_days([], week_timezone=name)
    with pytest.raises(ValueError, match="time zone"):
        analyse_result({"activities": []}, week_timezone=name)


def test_a_week_runs_from_monday_midnight_in_the_zone():
    rome = r561._Zone("Europe/Rome")
    # Monday 8 January 2024 12:00 UTC: the week began on Sunday 23:00 UTC (Monday 00:00 CET).
    assert rome.week_start(_utc(2024, 1, 10, 12)) == _utc(2024, 1, 7, 23)
    assert rome.week_start(_utc(2024, 1, 7, 22, 59)) == _utc(2023, 12, 31, 23)
    assert r561._UTC.week_start(_utc(2024, 1, 10, 12)) == _utc(2024, 1, 8)
    # West of Greenwich the week starts after Monday 00:00 UTC.
    assert r561._Zone("America/New_York").week_start(_utc(2024, 1, 10, 12)) == _utc(2024, 1, 8, 5)


def test_a_week_with_a_change_of_the_clock_is_167_or_169_hours_long():
    rome = r561._Zone("Europe/Rome")
    weeks = rome.weeks(_utc(2024, 3, 18), _utc(2024, 4, 7))
    lengths = [(weeks.after(k) - w) // H for k, w in enumerate(weeks)]
    assert lengths == [168, 167, 168]               # 31 March 2024: the clock goes forward
    weeks = rome.weeks(_utc(2024, 10, 14), _utc(2024, 11, 3))
    assert [(weeks.after(k) - w) // H for k, w in enumerate(weeks)] == [168, 169, 168]
    utc = r561._UTC.weeks(_utc(2024, 3, 18), _utc(2024, 4, 7))
    assert [utc.after(k) - w for k, w in enumerate(utc)] == [7 * D] * 3


def test_locating_a_time_gives_the_week_that_holds_it():
    rome = r561._Zone("Europe/Rome")
    weeks = rome.weeks(_utc(2024, 3, 18), _utc(2024, 4, 8))
    for t in (weeks[0], weeks[1] - 1, weeks[1], weeks[2] + 5):
        k = weeks.locate(t)
        assert weeks[k] <= t < weeks.after(k)
    assert weeks.locate(weeks[0] - 1) == -1


def _driving(*stretches):
    segments = []
    for start, end in stretches:
        segments.append((start, end, r561.DRIVE))
    return r561._DriveIndex(segments)


def test_the_hour_around_the_week_boundary_counts_in_the_week_of_the_zone():
    """57 h of driving in the UTC week, the last hour on Sunday 23:00-24:00 UTC, which is
    Monday 00:00-01:00 in Rome: 56 h in the Rome week, no weekly-driving finding."""
    monday = _utc(2024, 1, 8)
    drive = _driving((monday, monday + 28 * H), (monday + 2 * D, monday + 2 * D + 28 * H),
                     (monday + 6 * D + 23 * H, monday + 7 * D))
    t0, t1 = monday, monday + 14 * D
    utc = r561._weekly_driving(t0, t1, drive)[0]
    assert [(f.rule, f.start, f.measured) for f in utc] == [(RULE_WEEKLY_DRIVING, monday, 57 * 60)]
    rome = r561._weekly_driving(t0, t1, drive, r561._Zone("Europe/Rome"))[0]
    assert rome == []
    # A zone west of Greenwich moves the boundary the other way: the first hours of Monday
    # fall in the week before.
    drive = _driving((monday, monday + 4 * H), (monday - 2 * D, monday - 2 * D + 53 * H))
    new_york = r561._weekly_driving(monday - 7 * D, t1, drive, r561._Zone("America/New_York"))[0]
    assert [f.measured for f in new_york] == [57 * 60]


def test_a_finding_names_the_zone_of_its_week_and_utc_keeps_its_text():
    days = make_days([("WORK", 60), ("REST", 600)] + [("DRIVE", 270), ("REST", 45), ("DRIVE", 270), ("REST", 600)] * 12
                     + [("WORK", 60)], pad="WORK")
    utc = analyse_days(days)
    rome = analyse_days(days, week_timezone="Europe/Rome")
    weekly = [f for f in rome["findings"] if f["rule"] == RULE_WEEKLY_DRIVING]
    assert weekly and all("(Europe/Rome)" in f["explanation"] for f in weekly)
    assert all("(" not in f["explanation"].split("starting")[1].split(";")[0]
               for f in utc["findings"] if f["rule"] == RULE_WEEKLY_DRIVING)
    # The instants stay UTC: a Rome week starts on Sunday at 23:00 or 22:00 UTC.
    assert all(f["start"][11:] in ("23:00Z", "22:00Z") for f in weekly)


def test_the_text_report_names_the_weeks_and_the_zone():
    days = make_days([("WORK", 600), ("REST", 600)] * 5, pad="WORK")
    lines = format_report(analyse_days(days))
    assert "Weeks: Monday 00:00 to Sunday 24:00, time zone UTC" in lines
    lines = format_report(analyse_days(days, week_timezone="Europe/Rome"))
    assert "Weeks: Monday 00:00 to Sunday 24:00, time zone Europe/Rome" in lines


def test_the_not_assessed_item_for_the_week_says_the_zone_is_chosen():
    (item,) = [text for text in r561.NOT_MODELLED if text.startswith("Art. 4(i) week")]
    assert "time zone chosen for the analysis" in item and "UTC" in item and "does not state a time zone" in item


@pytest.mark.parametrize("zone", ["Europe/Rome", "Pacific/Auckland", "America/Los_Angeles"])
def test_a_year_of_many_unrecorded_blocks_is_analysed_quickly_in_a_zone(zone):
    """Boundaries that are not multiples of 168 h: the searches of the two-week rule still stop at once."""
    for blocks in (LONG_YEAR, DENSE_REDUCED):
        days = make_days(blocks, pad="WORK")
        for transport in ("goods", "passenger", None):
            started = time.perf_counter()
            report = analyse_days(days, transport=transport, week_timezone=zone)
            assert time.perf_counter() - started < 3.0
            assert report["week_timezone"] == zone


def test_the_zones_change_only_findings_that_depend_on_a_week():
    """Daily and break rules do not use weeks: their findings are the same in every zone."""
    own = {r561.RULE_BREAK, r561.RULE_DAILY_REST, r561.RULE_REDUCED_REST_COUNT, r561.RULE_DAILY_DRIVING}
    rnd = random.Random(2)
    changed = 0
    for seed in range(12):
        days = make_days(_long_rests(seed, days=rnd.choice([28, 35]), share=0.25, hours=(26, 30, 48, 60, 80),
                                     pieces=(120, 300, 600)), pad="WORK")
        utc = analyse_days(days)
        rome = analyse_days(days, week_timezone="Pacific/Auckland")
        pick = lambda report: [(f["rule"], f["start"], f["end"], f["status"]) for f in report["findings"]  # noqa: E731
                               if f["rule"] in own]
        assert pick(utc) == pick(rome), seed
        changed += utc["findings"] != rome["findings"]
    assert changed                               # and the week rules do move


def test_the_time_zone_database_ships_with_the_program():
    """Windows has no system database: the package is a requirement and is bundled."""
    assert any(line.strip().lower().startswith("tzdata") for line in
               (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines())
    assert "tzdata" in (ROOT / "build.spec").read_text(encoding="utf-8")


def test_the_period_report_notes_the_zone_of_the_weeks(tmp_path):
    from core.analysis.period_report import write_period_report
    for zone, expected in (("UTC", False), ("Europe/Rome", True)):
        target = tmp_path / f"{zone.replace('/', '_')}.csv"
        write_period_report([], str(target), zone)
        assert ("Weeks counted in Europe/Rome." in target.read_text(encoding="utf-8-sig")) is expected


def test_a_period_report_refuses_an_unknown_zone_even_with_nothing_to_report():
    from core.analysis.period_report import build_period_report
    with pytest.raises(ValueError):
        build_period_report([], "Mars/Nowhere")


_OVERWORKED = ([("WORK", 60), ("REST", 600)]
               + [("DRIVE", 270), ("REST", 45), ("DRIVE", 270), ("REST", 600)] * 12 + [("WORK", 60)])
_WEEK_RULES = (r561.RULE_WEEKLY_DRIVING, r561.RULE_FORTNIGHTLY_DRIVING, r561.RULE_WEEKLY_REST_TWO_WEEKS)


@pytest.mark.parametrize("name", ["Europe/Rome", "Pacific/Auckland", "America/New_York"])
def test_a_week_finding_gives_its_week_in_the_zone_and_keeps_the_instants_utc(name):
    days = make_days(_OVERWORKED, pad="WORK")
    utc = analyse_days(days)
    zoned = analyse_days(days, week_timezone=name)
    weekly = [f for f in zoned["findings"] if f["rule"] in _WEEK_RULES]
    assert weekly
    for finding in weekly:
        local_start, local_end = finding["local_start"], finding["local_end"]
        assert datetime.fromisoformat(local_start).strftime("%a %H:%M") == "Mon 00:00"
        assert datetime.fromisoformat(local_end).strftime("%a %H:%M") == "Mon 00:00"
        # the same instants as start and end, written in the zone
        assert datetime.fromisoformat(local_start) == datetime.fromisoformat(finding["start"].replace("Z", "+00:00"))
        assert datetime.fromisoformat(local_end) == datetime.fromisoformat(finding["end"].replace("Z", "+00:00"))
        assert finding["local_start"][:10] in finding["explanation"]      # the date the text names
    assert all("local_start" not in f and "local_end" not in f
               for f in zoned["findings"] if f["rule"] not in _WEEK_RULES)
    # UTC: no new key, as before
    assert all("local_start" not in f for f in utc["findings"])


def test_the_local_dates_follow_the_clock_change():
    zone = r561._Zone("Europe/Rome")
    monday = _utc(2024, 3, 24, 23)                      # Monday 25 March 2024, 00:00 in Rome (+01:00)
    weeks = zone.weeks(monday, monday + 14 * D)
    raw = r561._Raw(RULE_WEEKLY_DRIVING, weeks[0], weeks.after(0), 3400, 3360, "minutes", "x")
    finding = r561._finding(raw, r561.STATUS_INFRINGEMENT, "", _timeline_of(raw), None, zone)
    assert (finding["local_start"], finding["local_end"]) == ("2024-03-25T00:00+01:00", "2024-04-01T00:00+02:00")
    assert (finding["start"], finding["end"]) == ("2024-03-24T23:00Z", "2024-03-31T22:00Z")   # 167 h
    auckland = r561._Zone("Pacific/Auckland")
    start = auckland.week_start(_utc(2024, 4, 3))        # the clock goes back on 7 April 2024
    raw = r561._Raw(RULE_WEEKLY_DRIVING, start, auckland.weeks(start, start + 1)[0] + 0, 1, 1, "minutes", "x")
    end = auckland.weeks(start, start + 8 * D).after(0)
    raw = raw._replace(end=end)
    finding = r561._finding(raw, r561.STATUS_INFRINGEMENT, "", _timeline_of(raw), None, auckland)
    assert (finding["local_start"], finding["local_end"]) == ("2024-04-01T00:00+13:00", "2024-04-08T00:00+12:00")
    assert (end - start) // H == 169


def _timeline_of(raw):
    return r561.build_timeline(make_days([("WORK", 60)], pad="WORK"), None, None)


def test_the_text_report_shows_the_week_in_the_zone():
    days = make_days(_OVERWORKED, pad="WORK")
    lines = format_report(analyse_days(days, week_timezone="Europe/Rome"))
    assert any(" -> " in line and "T00:00+0" in line and line.startswith("[") for line in lines)
    assert not any(line.startswith("[") and "T23:00Z" in line for line in lines if "Art. 6(2)" in line)


def test_the_period_report_counts_a_week_in_the_month_it_starts_in_the_zone(monkeypatch):
    """A Rome week that starts on Monday 1 April 00:00 begins on 31 March at 22:00 UTC."""
    from core.analysis import period_report
    finding = {"status": "infringement", "start": "2024-03-31T22:00Z", "local_start": "2024-04-01T00:00+02:00"}
    monkeypatch.setattr(r561, "analyse_days", lambda *a, **k: {"findings": [finding]})
    rows = {"2024-03": {}, "2024-04": {}}
    period_report._add_561_counts(rows, [], None, None, "Europe/Rome")
    assert (rows["2024-03"]["infringements_561"], rows["2024-04"]["infringements_561"]) == (0, 1)
    rows = {"2024-03": {}, "2024-04": {}}
    finding = {"status": "infringement", "start": "2024-03-31T22:00Z"}              # UTC: no local key
    period_report._add_561_counts(rows, [], None, None, "UTC")
    assert (rows["2024-03"]["infringements_561"], rows["2024-04"]["infringements_561"]) == (1, 0)
