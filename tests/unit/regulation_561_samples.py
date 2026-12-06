"""Synthetic driver-card days for the window's Reg. 561/2006 results (P-5).

Built with the helpers of ``test_regulation_561.py``; no real download is
involved. :func:`card` puts a sample's days into a parsed generated mock card
(``tests/mock_data``), in both places the program reads them: the file's
``activities`` (the analysis) and the generation's Daily Activities (the
tree and the dashboard).
"""
import copy
from datetime import date

from tests.unit.test_regulation_561 import LEAD, day_cycle, duty, make_days

#: A week of May 2025: a daily rest to be checked (2 h 10 min without records
#: on Wednesday night) and a day of 10 h 25 min of driving (an infringement,
#: on Friday).
FLEET_WEEK = make_days(
    LEAD + day_cycle(495) + day_cycle(520) + duty(385, 130) + [("REST", 480), ("UNKNOWN", 130)]
    + day_cycle(500) + duty(625) + [("REST", 660)] + day_cycle(490) + [("REST", 45 * 60)],
    start=date(2025, 5, 5))

#: The same week without the long day: only the result to be checked.
TO_CHECK_WEEK = make_days(
    LEAD + day_cycle(495) + day_cycle(520) + duty(385, 130) + [("REST", 480), ("UNKNOWN", 130)]
    + day_cycle(500) + day_cycle(540) + day_cycle(490) + [("REST", 45 * 60)],
    start=date(2025, 5, 5))


def card(parsed_mock, days, conditions=()):
    """A copy of a parsed mock card whose activity days are *days*."""
    data = copy.deepcopy(parsed_mock)
    data["activities"] = days
    data["specific_conditions"] = list(conditions)
    replaced = False
    for items in (data.get("generations") or {}).values():
        if not isinstance(items, dict):
            continue
        for name in ("DriverActivityData", "Daily Activities"):
            if isinstance(items.get(name), list):
                items[name] = days
                replaced = True
    assert replaced, "the mock card has no Daily Activities list"
    return data


def vehicle_unit(parsed_mock, days):
    """A copy of a parsed mock vehicle unit with a Daily Activities table of *days*.

    The generated mock VUs record no activity day; this gives the window's
    dashboard rows to show.
    """
    data = copy.deepcopy(parsed_mock)
    assert (data.get("metadata") or {}).get("is_vu"), "not a vehicle-unit mock"
    data["activities"] = days
    generation = next(items for name, items in (data.get("generations") or {}).items()
                      if isinstance(items, dict) and name.startswith("Generation"))
    generation["Daily Activities"] = days
    return data
