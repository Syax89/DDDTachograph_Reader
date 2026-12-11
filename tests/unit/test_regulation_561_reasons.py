"""Cause codes of the Regulation (EC) No 561/2006 findings (``reasons``).

The ``reasons`` field is an addition: it names, as stable codes, the causes the
English ``explanation`` already gives, so a user interface can translate them.
Everything else must stay as it was. ``regulation_561_golden.json`` holds the
``analyse_result`` output of master before the field existed (dc2a568), for
synthetic scenarios that reach every cause and for the generated mock cards;
the test compares the current output with it, ``reasons`` left out.

Regenerate only after an intended change of the analysis::

    UPDATE_561_GOLDEN=1 python -m pytest tests/unit/test_regulation_561_reasons.py
"""
import json
import os
from pathlib import Path

import pytest

from core.analysis import regulation_561 as r561
from core.analysis.regulation_561 import STATUS_INDETERMINATE, STATUS_INFRINGEMENT, analyse_result
from tests.unit.test_daily_places_34 import (
    BEGIN, DAY_SHIFT, END, SMART_ERA, T, TestAcrossMidnight, card as place_card, framed, iso, overwritten,
)
from tests.unit.test_regulation_561 import (
    CROSSING_BEGIN, CROSSING_END, LEAD, MONDAY_2024_1258, OUT_END, SUNDAY_BEFORE, _fill, condition, cycle,
    day_cycle, duty, length, make_days,
)

GOLDEN = Path(__file__).with_name("regulation_561_golden.json")
MOCK_DIR = Path(__file__).resolve().parents[1] / "mock_data"


def _card(days, conditions=(), generation="G2 (Smart)"):
    return {"metadata": {"is_vu": False, "generation": generation}, "activities": days,
            "specific_conditions": list(conditions)}


def _weekly_interval():
    last = duty(540)
    last = last + [("WORK", 1440 - length(last) + 1)]
    return make_days(LEAD + day_cycle(540) * 5 + last + [("REST", 45 * 60), ("WORK", 60)])


def _two_reduced():
    blocks = day_cycle(540) * 5 + duty(540) + [("REST", 24 * 60)] \
        + day_cycle(540) * 5 + duty(540) + [("REST", 24 * 60)] \
        + day_cycle(540) * 3 + duty(240)
    return make_days(blocks, start=SUNDAY_BEFORE, pad="WORK")


#: A duty day of 8 h 45 min (drive, 45 min break, drive).
_DUTY = [("DRIVE", 255), ("REST", 45), ("DRIVE", 225)]
FERRY = LEAD + duty(540) + [("REST", 330), ("DRIVE", 30), ("REST", 360)] + duty(540) + [("REST", 3000)]
CROSSING = [condition(16 * 60, CROSSING_BEGIN), condition(21 * 60 + 10, CROSSING_END)]
OUT_DAY = LEAD + [("DRIVE", 270), ("REST", 45), ("DRIVE", 270), ("REST", 45), ("DRIVE", 120)]

#: name -> (parsed result, transport, cause codes expected on its indeterminate findings)
SCENARIOS = {
    "unrecorded": (_card(make_days(LEAD + [("DRIVE", 135), ("UNKNOWN", 60), ("DRIVE", 136)])), None,
                   {r561.REASON_UNRECORDED, r561.REASON_GAP_NONE}),
    "mixed": (_card(make_days(LEAD + [("DRIVE", 300), ("REST", 60)] + day_cycle(601)
                              + [("UNKNOWN", 600)] + duty(300))), None,
              {r561.REASON_UNRECORDED, r561.REASON_GAP_NONE}),
    # Read as rest, the 9h30 gap is a fourth reduced daily rest; read as not rest, it is none.
    "favourable_only": (_card(make_days(LEAD + cycle(540, 540) * 3 + duty(540) + [("UNKNOWN", 570)]
                                        + duty(240) + [("REST", 3000)])), None,
                        {r561.REASON_UNRECORDED, r561.REASON_FAVOURABLE_ONLY, r561.REASON_GAP_NONE}),
    # Two drivers for part of the period only: 9 h at the 30th hour, not within 24.
    "crew": (_card(make_days(LEAD + [("WORK", 600), ("WORK", 660, True), ("REST", 540, True)])), None,
             {r561.REASON_CREW}),
    "crew_break": (_card(make_days(LEAD + [("DRIVE", 270, True), ("AVAILABLE", 45, True, "Second"),
                                           ("DRIVE", 60, True)])), None, {r561.REASON_CREW_BREAK}),
    # A fourth rest that is a reduced one for a single driver (10 h inside 24), not for a crew.
    "crew_count": (_card(make_days(LEAD + cycle(540, 540) * 3 + [("WORK", 600), ("WORK", 240, True),
                                   ("REST", 700, True)] + duty(240) + [("REST", 3000)])), None,
                   {r561.REASON_CREW_COUNT}),
    "out_of_scope": (_card(make_days(OUT_DAY), [condition(18 * 60 + 30, OUT_END)]), None,
                     {r561.REASON_OUT_OF_SCOPE}),
    "crossing": (_card(make_days(FERRY), CROSSING), None, {r561.REASON_CROSSING}),
    "passenger_break": (_card(make_days(LEAD + [("DRIVE", 120), ("REST", 30), ("DRIVE", 120), ("REST", 15),
                                                ("DRIVE", 31)], start=MONDAY_2024_1258)), None,
                        {r561.REASON_PASSENGER_BREAK}),
    "passenger_daily_rest": (_card(make_days(LEAD + duty(420) + [("WORK", 495), ("REST", 660)] + duty(240)
                                             + [("REST", 3000)], start=MONDAY_2024_1258)), None,
                             {r561.REASON_PASSENGER_DAILY_REST}),
    "two_reduced": (_card(_two_reduced()), None, {r561.REASON_TWO_REDUCED}),
    "twelve_days": (_card(_weekly_interval()), None, {r561.REASON_TWELVE_DAYS}),
    "infringements_only": (_card(make_days(LEAD + [("DRIVE", 271)])), None, set()),
    "goods_transport": (_card(_weekly_interval()), "goods", set()),
    "passenger_transport": (_card(_two_reduced()), "passenger", set()),
    # 20 h rest, 30 h unrecorded, 25 h rest: one 75 h rest, or 45 h + 29 h (art. 8(6), 8(9)).
    "unrecorded_split": (_card(make_days(_fill(9 * 1440) + [("REST", 1200), ("UNKNOWN", 1800), ("REST", 1500)]
                                         + _fill(5 * 1440 - 4500), pad="WORK")), "goods",
                         {r561.REASON_UNRECORDED, r561.REASON_SPLIT_REST, r561.REASON_GAP_NONE}),
    # Three reduced daily rests, then 20 h unrecorded and 3 h unrecorded: read all as rest or all as not
    # rest, a fourth reduced rest; with a minute of activity in the 20 h, none (art. 8(4)).
    "unrecorded_split_daily": (_card(make_days(
        [("WORK", 60), ("REST", 2880)] + _DUTY + [("REST", 540)] + _DUTY + [("REST", 540)] + _DUTY
        + [("UNKNOWN", 1200)] + _DUTY + [("REST", 540), ("DRIVE", 255), ("UNKNOWN", 180), ("DRIVE", 225),
                                         ("REST", 540)] + _DUTY + [("REST", 540)] + _DUTY
        + [("REST", 3150)], pad="WORK")), "goods",
        {r561.REASON_UNRECORDED, r561.REASON_SPLIT_DAILY_REST, r561.REASON_GAP_NONE}),
    "five_crossing_interruptions": (
        _card(make_days(LEAD + duty(540) + [("REST", 220), ("DRIVE", 20)] * 5 + [("REST", 220)] + duty(540)
                        + [("REST", 3000)]),
              [condition(15 * 60 + 45, CROSSING_BEGIN), condition(15 * 60 + 45 + 1420, CROSSING_END)]),
        "goods", {r561.REASON_CROSSING}),
    # Art. 34(7) Reg. 165/2014: countries that are not on the card (core.analysis.daily_places).
    "place_boundary": (place_card([("DRIVE", 240)], []), None, {r561.REASON_PLACE_BOUNDARY}),
    "place_entry_elsewhere": (framed(DAY_SHIFT, [(T + 61, BEGIN), (T + 464, END)]), None,
                              {r561.REASON_PLACE_ENTRY_ELSEWHERE}),
    "place_buffer": (place_card((DAY_SHIFT + [("REST", 915)]) * 4, [(3 * 1440, BEGIN), (3 * 1440 + 525, END)],
                                coverage=[{"empty_slots": 0, "oldest_entry": iso(3 * 1440 - 200),
                                           "unreadable": []}]), None, {r561.REASON_PLACE_BUFFER}),
    "place_unreadable": (framed(DAY_SHIFT, coverage=[{"empty_slots": 50, "oldest_entry": iso(0),
                                                      "unreadable": [iso(T + 5)]}]), None,
                         {r561.REASON_PLACE_UNREADABLE}),
    "place_smart": (framed(DAY_SHIFT, start=SMART_ERA), None, {r561.REASON_PLACE_SMART}),
    "place_no_driving": (framed([("WORK", 300)]), None, {r561.REASON_PLACE_NO_DRIVING}),
    "place_out_of_scope": (framed(DAY_SHIFT, conditions=[{"timestamp": iso(T + 10), "type_code": 1},
                                                         {"timestamp": iso(T + 200), "type_code": 2}]), None,
                           {r561.REASON_PLACE_OUT}),
    "place_overwritten": (overwritten(), None, {r561.REASON_PLACE_OVERWRITTEN}),
    # Art. 34(3) Reg. 165/2014: time with the card out that no manual entry covers (core.analysis.card_gaps).
    "gap_partly_entered": (_card(make_days(LEAD + [("DRIVE", 100), ("UNKNOWN", 40), ("WORK", 30, True, "Manual"),
                                                   ("DRIVE", 100)])), None,
                           {r561.REASON_GAP_PARTIAL}),
    "place_crossing": (framed(TestAcrossMidnight.ON_BOARD, conditions=TestAcrossMidnight.CROSSINGS[0]), None,
                       {r561.REASON_CROSSING, r561.REASON_PLACE_CROSSING}),
}


def _reports():
    out = {name: analyse_result(result, transport=transport)
           for name, (result, transport, _) in SCENARIOS.items()}
    if MOCK_DIR.is_dir():
        from app.engine import TachoParser
        for path in sorted(MOCK_DIR.glob("*.ddd")):
            out[f"mock:{path.name}"] = analyse_result(TachoParser(str(path)).parse())
    return out


def _without_additions(report):
    """The report as it was before ``reasons``; disclaimer and list are checked apart."""
    report = json.loads(json.dumps(report))
    for key in ("disclaimer", "not_modelled"):
        report.pop(key, None)
    for finding in report.get("findings", []):
        finding.pop("reasons", None)
    return report


def test_output_is_unchanged_apart_from_the_reasons():
    reports = {name: _without_additions(report) for name, report in _reports().items()}
    if os.environ.get("UPDATE_561_GOLDEN") == "1":
        GOLDEN.write_text(json.dumps(reports, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    for name in golden:
        if name.startswith("mock:") and name not in reports:
            continue                     # mocks not generated (TACHO_NO_MOCK_GENERATION=1)
        assert reports[name] == golden[name], name
    assert set(reports) - set(golden) == set()


def test_the_scenarios_hold_findings():
    reports = _reports()
    for name in SCENARIOS:
        assert reports[name]["findings"], name


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_each_cause_has_its_code(name):
    result, transport, expected = SCENARIOS[name]
    report = analyse_result(result, transport=transport)
    codes = set()
    for finding in report["findings"]:
        if finding["status"] == STATUS_INFRINGEMENT:
            assert finding["reasons"] == []
            continue
        assert finding["status"] == STATUS_INDETERMINATE and finding["reasons"]
        for code in finding["reasons"]:
            assert r561.REASONS[code] in finding["explanation"]
        codes.update(finding["reasons"])
    assert codes == expected


def test_every_cause_is_reached():
    reached = set().union(*(expected for _, _, expected in SCENARIOS.values()))
    assert reached == set(r561.REASONS)


def test_cause_texts_are_distinct_and_do_not_contain_one_another():
    texts = list(r561.REASONS.values())
    for a in texts:
        assert sum(a in b for b in texts) == 1


def test_codes_follow_the_order_of_the_explanation():
    why = f"{r561._WHY_CROSSING} {r561._WHY_UNRECORDED} {r561._WHY_OUT_OF_SCOPE}"
    assert r561._reason_codes(why) == [r561.REASON_CROSSING, r561.REASON_UNRECORDED, r561.REASON_OUT_OF_SCOPE]
    assert r561._reason_codes("") == []


def test_disclaimer_and_not_assessed_list():
    report = analyse_result(SCENARIOS["crew"][0])
    assert "are not assessed" in report["disclaimer"] and "modelled" not in report["disclaimer"]
    items = report["not_modelled"]
    assert any(item.startswith("Art. 4(i) week") and "UTC" in item for item in items)
    assert any("2016/403" in item for item in items)
