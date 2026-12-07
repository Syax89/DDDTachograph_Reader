"""F05 §7 in the window: the dates of the weekly results in the chosen time zone.

Only the three results that span whole weeks (6(2) weekly driving, 6(3)
driving over two weeks, 8(6) weekly rests over two weeks), and only with a zone
other than UTC, are dated with the week of that zone: «05/05/2025 → 11/05/2025
(Europe/Rome)», the same in every language. The end is excluded (Monday 00:00
is shown as the Sunday before). Everything else, the table's rows and where a
result sits, stays in UTC; with UTC nothing changes. The panel's line says so.

Texts agreed with DDD Normativa (``regola-fuso-settimane-F05.md`` §7).
Synthetic data only: the findings carry ``local_start`` / ``local_end`` as the
analysis gives them (Monday 00:00 in the zone, with the offset).
"""
import pytest

from app import gui_regulation as reg
from app import i18n
from core.analysis import regulation_561 as r561

ROME = "Europe/Rome"

LINE_EN = ("Weeks counted in Europe/Rome. The dates of weekly results are those of that "
           "week; other dates and times are in UTC.")
LINE_IT = ("Settimane contate in Europe/Rome. Le date dei risultati settimanali sono "
           "quelle di tale settimana; le altre date e gli orari sono in UTC.")


@pytest.fixture(autouse=True)
def english_afterwards():
    yield
    i18n.install(i18n.DEFAULT_LANGUAGE)


def _week(rule, status=r561.STATUS_INFRINGEMENT, **extra):
    """The week of Monday 5 May 2025 in Rome: Sunday 4 May 22:00 UTC → Sunday 11 May 22:00 UTC."""
    finding = {"rule": rule, "status": status, "start": "2025-05-04T22:00Z",
               "end": "2025-05-11T22:00Z", "local_start": "2025-05-05T00:00+02:00",
               "local_end": "2025-05-12T00:00+02:00", "measured": 3600, "limit": 3360,
               "unit": "minutes", "reasons": [], "explanation": ""}
    finding.update(extra)
    return finding


def _utc_week(rule):
    """The same result as the UTC analysis gives it: no local dates."""
    return {"rule": rule, "status": r561.STATUS_INFRINGEMENT, "start": "2025-05-05T00:00Z",
            "end": "2025-05-12T00:00Z", "measured": 3600, "limit": 3360, "unit": "minutes",
            "reasons": [], "explanation": ""}


def test_a_weekly_result_in_rome_gives_the_week_of_rome_and_the_zone():
    finding = _week(r561.RULE_WEEKLY_DRIVING)
    assert reg.period_text(finding, ROME) == "05/05/2025 → 11/05/2025 (Europe/Rome)"
    assert "05/05/2025 → 11/05/2025 (Europe/Rome)" in reg.panel_title(finding, ROME)
    assert reg.panel([finding], ROME)[0][1] == reg.panel_title(finding, ROME)
    i18n.install("it")                                        # the same format in Italian
    assert reg.period_text(finding, ROME) == "05/05/2025 → 11/05/2025 (Europe/Rome)"


def test_every_catalog_keeps_the_format():
    finding = _week(r561.RULE_WEEKLY_DRIVING)
    for code in i18n.LANGUAGES:
        i18n.install(code)
        assert reg.period_text(finding, ROME) == "05/05/2025 → 11/05/2025 (Europe/Rome)", code


def test_the_end_is_excluded():
    # Monday 00:00 ends the week: the Sunday before is its last day, also over
    # two weeks with the change to summer time inside (offset +01:00 → +02:00).
    fortnight = _week(r561.RULE_FORTNIGHTLY_DRIVING, start="2024-03-24T23:00Z",
                      end="2024-04-07T22:00Z", local_start="2024-03-25T00:00+01:00",
                      local_end="2024-04-08T00:00+02:00")
    assert reg.period_text(fortnight, ROME) == "25/03/2024 → 07/04/2024 (Europe/Rome)"
    # East of UTC the UTC dates would name the Sunday before and the Sunday:
    # the week of Rome is not that one.
    assert reg.period_text(_week(r561.RULE_WEEKLY_DRIVING), "UTC") == "04/05/2025 → 11/05/2025"
    # West of UTC (local Monday 00:00 is Monday 07:00 UTC) too.
    west = _week(r561.RULE_WEEKLY_REST_TWO_WEEKS, start="2025-05-05T07:00Z",
                 end="2025-05-19T07:00Z", local_start="2025-05-05T00:00-07:00",
                 local_end="2025-05-19T00:00-07:00")
    assert (reg.period_text(west, "America/Los_Angeles")
            == "05/05/2025 → 18/05/2025 (America/Los_Angeles)")
    assert reg.period_text(west, "UTC") == "05/05/2025 → 19/05/2025"


def test_with_utc_nothing_changes():
    for rule in reg.WHOLE_WEEK_RULES:
        finding = _utc_week(rule)
        assert reg.period_text(finding, "UTC") == reg.period_text(finding) == "05/05/2025 → 11/05/2025"
        assert reg.panel_title(finding, "UTC") == reg.panel_title(finding)
        assert reg.panel([finding], "UTC") == reg.panel([finding])
    assert reg.zone_line([_utc_week(r561.RULE_WEEKLY_DRIVING)], "UTC") == "Weeks counted in UTC."
    i18n.install("it")
    assert reg.zone_line([_utc_week(r561.RULE_WEEKLY_DRIVING)], "UTC") == "Settimane contate in UTC."


def test_only_the_three_whole_week_results():
    assert reg.WHOLE_WEEK_RULES == {r561.RULE_WEEKLY_DRIVING, r561.RULE_FORTNIGHTLY_DRIVING,
                                    r561.RULE_WEEKLY_REST_TWO_WEEKS}
    for rule in reg.WHOLE_WEEK_RULES:
        assert reg.period_text(_week(rule), ROME).endswith("(Europe/Rome)"), rule
    # Any other result keeps its UTC dates, even with local dates beside them.
    for rule in set(r561.RULES) - reg.WHOLE_WEEK_RULES:
        finding = _week(rule)
        assert reg.period_text(finding, ROME) == "04/05/2025 → 11/05/2025", rule
        assert "Europe/Rome" not in reg.panel_title(finding, ROME), rule
    # A whole-week result without local dates (UTC report still shown) keeps UTC.
    assert reg.period_text(_utc_week(r561.RULE_WEEKLY_DRIVING), ROME) == "05/05/2025 → 11/05/2025"


def test_the_row_stays_the_utc_one():
    finding = _week(r561.RULE_WEEKLY_DRIVING)
    assert reg.last_day(finding) == "2025-05-11"              # 11/05 21:59 UTC
    assert reg.place([finding], {"2025-05-11", "2025-05-12"}) == {"2025-05-11": [finding]}
    assert reg.shown({"status": "analysed", "findings": [finding]},
                     {"2025-05-11"})[0]["start"] == "2025-05-04T22:00Z"


def test_the_panel_line_with_another_zone():
    weekly = [_week(r561.RULE_WEEKLY_DRIVING)]
    assert reg.zone_line(weekly, ROME) == LINE_EN
    assert reg.zone_line([_week(r561.RULE_DAILY_EXTENSIONS)], ROME) == LINE_EN
    assert reg.zone_line([_week(r561.RULE_DAILY_REST)], ROME) is None
    i18n.install("it")
    assert reg.zone_line(weekly, ROME) == LINE_IT


def test_every_catalog_translates_the_panel_line():
    weekly = [_week(r561.RULE_WEEKLY_DRIVING)]
    english = reg.zone_line(weekly, ROME)
    for code in i18n.LANGUAGES:
        if code == i18n.DEFAULT_LANGUAGE:
            continue
        i18n.install(code)
        shown = reg.zone_line(weekly, ROME)
        assert shown != english and "Europe/Rome" in shown and "UTC" in shown, code
        assert shown != reg.zone_line(weekly, "UTC").replace("UTC", ROME), code
