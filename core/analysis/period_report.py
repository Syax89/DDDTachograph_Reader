"""Monthly activity report per driver (card downloads) and per vehicle (VU downloads).

Several downloads of the same driver or vehicle usually overlap: a card
downloaded every 28 days repeats the days already in the previous file, and its
first and last days are partial. The report therefore merges the *days* of all
inputs per entity before adding anything up: each calendar day is counted once,
taken from the download that holds it most completely (a day without a
``recorded_until`` cut beats a cut one, a later cut beats an earlier one).

Per entity and month it gives the recorded days, the days with driving, the
Drive/Work/Rest/Available/Unknown minutes (the same slot-aware arithmetic as
every other view, :func:`core.utils.activity_stats.compute_activity_totals`),
the distance and — for drivers — the indicative Regulation (EC) No 561/2006
findings of :mod:`core.analysis.regulation_561`, each counted in the first month
with a row that its period touches (the month it starts in, when that month has
records; a result wholly in a month without records gets a row of its own with 0
recorded days), so the months add up to the totals of the analysis. It runs once over the driver's merged timeline, so
a period that spans two downloads is judged as one.

Distance: a driver-card day carries its own ActivityDayDistance; a VU day
carries an odometer reading, so its distance is the increase from the previous
recorded day (0 when the previous day is not the calendar day before, so a gap
in the data never lands on one day). This mirrors the GUI's
``_attach_day_distance``.

Every output carries the notes of :data:`NOTES`: the 561 counts are indicative
only, and the program is not official control software. The terminal table
ends with them; the CSV writes them after the data, past a blank row (the
section-block layout of the other CSV exports), so the header stays the first
row and every data row keeps its shape; the XLSX keeps them on a sheet of their
own, *Notes*, and as comments on the two 561 headings, so the *Period report*
sheet holds the table and nothing else.

The periods with the card out and no manual entry (art. 34(3) of Regulation (EU)
No 165/2014, ``report["card_gaps"]``) have a column of their own, counted in the
month they start in: information beside the results, in neither of the 561
counts.

The working time under Directive 2002/15/EC (:mod:`core.analysis.working_time`,
in UTC) has two columns of its own, never added to the 561 counts. A result is
counted as a 561 one, except the 4-month average, counted in the month its 4
months end in. The night periods over 10 h only across two working days are no
results and are not counted.
"""

from __future__ import annotations

import csv
from datetime import date, datetime, timedelta

from core.analysis import daily_places, working_time
from core.analysis.regulation_561 import CARD_GAP_NOTE, FINDING_NOTICE
from core.utils.activity_stats import compute_activity_totals, recorded_until_seconds
from core.utils.legal_notice import LABEL_NOTICE, LEGAL_NOTICE
from core.utils.safe_output import atomic_target, spreadsheet_text

COLUMNS = (
    ("entity_type", "Type"),
    ("entity_id", "Card / vehicle"),
    ("entity_name", "Name / VIN"),
    ("month", "Month"),
    ("days_recorded", "Days recorded"),
    ("days_driving", "Days with driving"),
    ("drive_min", "Drive (min)"),
    ("work_min", "Work (min)"),
    ("rest_min", "Rest (min)"),
    ("available_min", "Available (min)"),
    ("unknown_min", "Unknown (min)"),
    ("distance_km", "Distance (km)"),
    ("infringements_561", "561 infringements (indicative)"),
    ("indeterminate_561", "561 indeterminate"),
    ("infringements_2002_15", "Working time 2002/15: infringements (breaks, indicative)"),
    ("indeterminate_2002_15", "Working time 2002/15: to be checked"),
    ("card_gaps_34", "Card out, no manual entry (periods, information)"),
    ("sources", "Source files"),
)

#: ``(label, text)`` notes every output of the report carries, whatever its rows.
LABEL_561 = "561 counts"
LABEL_2002_15 = "2002/15 counts"
NOTE_2002_15 = (f"{FINDING_NOTICE} Working time (driving and other work) in UTC, apart from the 561 counts; "
                "availability is not counted (national law or a collective agreement may say otherwise), "
                "work for other employers is not on the card. Over 10 hours in 24 with work between 01:00 and "
                "04:00 UTC (possibly night work) only across two working days is uncertain and not counted.")
NOTES = ((LABEL_561, FINDING_NOTICE), (LABEL_2002_15, NOTE_2002_15), (LABEL_NOTICE, LEGAL_NOTICE))


def _notes(week_timezone="UTC"):
    """:data:`NOTES`; with a time zone other than UTC the 561 note says the weeks are counted in it."""
    if week_timezone == "UTC":
        return NOTES
    return ((LABEL_561, f"{FINDING_NOTICE} Weeks counted in {week_timezone}."),) + NOTES[1:]

_TOTAL_KEYS = {"DRIVE": "drive_min", "WORK": "work_min", "REST": "rest_min",
               "AVAILABLE": "available_min", "UNKNOWN": "unknown_min"}


def _day_date(value) -> date | None:
    try:
        return datetime.strptime(str(value), "%d/%m/%Y").date()
    except ValueError:
        return None


def _entity(result: dict) -> tuple[str, str, str] | None:
    """``(type, id, name)`` of a download, or ``None`` when it cannot be told."""
    meta = result.get("metadata") or {}
    if meta.get("is_vu"):
        vehicle = result.get("vehicle") or {}
        plate = str(vehicle.get("plate") or "").strip()
        vin = str(vehicle.get("vin") or "").strip()
        if not plate and not vin:
            return None
        return "vehicle", plate or vin, vin
    driver = result.get("driver") or {}
    card = str(driver.get("card_number") or "").strip()
    if not card:
        return None
    name = " ".join(part for part in (str(driver.get("surname") or "").strip(),
                                      str(driver.get("firstname") or "").strip()) if part)
    return "driver", card, name


def _completeness(day: dict) -> tuple[bool, int]:
    cut = recorded_until_seconds(day)
    return (cut is None, cut or 0)


def merge_days(results: list[tuple[str, dict]]) -> dict:
    """``{(type, id): {"name", "sources", "days", "conditions", "generation"}}`` over all inputs.

    ``days`` maps each date to its day record; ``conditions`` holds the
    SpecificConditions records (out of scope, ferry/train) of every input,
    deduplicated, which the 561 analysis needs alongside the days.
    """
    entities: dict = {}
    for source, result in results:
        entity = _entity(result or {})
        if entity is None:
            continue
        kind, ident, name = entity
        slot = entities.setdefault((kind, ident), {"name": name, "sources": [], "days": {},
                                                   "conditions": {}, "generation": None,
                                                   "places": []})
        if name and not slot["name"]:
            slot["name"] = name
        slot["sources"].append(source)
        # Each record keeps the generation of the download it came from: a ferry/train
        # code 0x03 means one thing in generation 1 and another from generation 2.
        generation = (result.get("metadata") or {}).get("generation")
        slot["generation"] = slot["generation"] or generation
        places = daily_places.evidence(result)
        if places:
            slot["places"].append(places)
        for record in result.get("specific_conditions") or []:
            if isinstance(record, dict):
                record = {"generation": generation, **record}
                # 0x03 is a whole crossing in generation 1, a crossing's start from
                # generation 2: the same code and time from two generations differ.
                g1 = str(record.get("generation") or "").strip().upper().startswith("G1")
                slot["conditions"][(record.get("timestamp"), record.get("type_code"), g1)] = record
        for day in result.get("activities") or []:
            if not isinstance(day, dict):
                continue
            when = _day_date(day.get("date"))
            if when is None:
                continue
            held = slot["days"].get(when)
            if held is None or _completeness(day) > _completeness(held):
                slot["days"][when] = day
    return entities


def _distances(kind: str, days: dict) -> dict:
    out = {}
    previous_date, previous_odo = None, None
    for when in sorted(days):
        day = days[when]
        km = 0
        odo = day.get("odometer_km")
        if kind == "vehicle":
            if (isinstance(odo, (int, float)) and previous_odo
                    and previous_date == when - timedelta(days=1) and odo > previous_odo):
                km = int(odo - previous_odo)
        if not km:
            raw = day.get("day_distance_km")
            km = int(raw) if isinstance(raw, (int, float)) and raw > 0 else 0
        if isinstance(odo, (int, float)) and odo:
            previous_date, previous_odo = when, odo
        out[when] = km
    return out


def build_period_report(results: list[tuple[str, dict]], week_timezone: str = "UTC") -> list[dict]:
    """One row per entity and month, sorted by type, entity and month.

    ``results`` is ``[(source_name, parsed_result), ...]``. Inputs whose driver
    card number or vehicle plate/VIN is unknown are left out. ``week_timezone``:
    the zone the weeks of the 561 counts run in (``"UTC"``, or an IANA name; an
    unknown name raises ``ValueError``).
    """
    from core.analysis.regulation_561 import _Zone
    _Zone(week_timezone)                      # an unknown name fails even with no driver rows
    rows: list[dict] = []
    for (kind, ident), slot in sorted(merge_days(results).items()):
        days = slot["days"]
        distances = _distances(kind, days)
        months: dict = {}
        for when in sorted(days):
            day = days[when]
            row = months.setdefault(f"{when:%Y-%m}", {
                "entity_type": kind, "entity_id": ident,
                "entity_name": slot["name"], "month": f"{when:%Y-%m}",
                "days_recorded": 0, "days_driving": 0,
                **{key: 0 for key in _TOTAL_KEYS.values()},
                "distance_km": 0, "infringements_561": "", "indeterminate_561": "",
                "card_gaps_34": "", "infringements_2002_15": "", "indeterminate_2002_15": "",
                "sources": ", ".join(sorted(set(slot["sources"]))),
            })
            totals = compute_activity_totals(day.get("changes") or [],
                                             recorded_until_seconds(day),
                                             one_driver=kind == "driver")
            row["days_recorded"] += 1
            if totals["DRIVE"]:
                row["days_driving"] += 1
            for activity, key in _TOTAL_KEYS.items():
                row[key] += totals[activity]
            row["distance_km"] += distances[when]
        if kind == "driver" and days:
            _add_561_counts(months, [days[when] for when in sorted(days)],
                            list(slot["conditions"].values()), slot["generation"], week_timezone,
                            slot["places"])
            _add_working_time_counts(months, [days[when] for when in sorted(days)],
                                     list(slot["conditions"].values()), slot["generation"])
        rows.extend(months[month] for month in sorted(months))
    return rows


def _finding_month(finding: dict, months: list[str]) -> str:
    """The month a result is counted in: the first with a row that its period touches, else its first."""
    # a week finding is read in the zone of the weeks
    start = str(finding.get("local_start") or finding.get("start") or "")
    end = str(finding.get("local_end") or finding.get("end") or start)
    first, last = start[:7], end[:7]
    if end[8:10] == "01" and end[11:16] == "00:00":       # ends as the month begins: not in it
        last = max((m for m in months if m < last), default=first)
    return min((m for m in months if first <= m <= last), default=first)


def _month_row(months: dict, month: str, recorded: list[str]) -> dict:
    """The row of *month*; a month with no record at all gets a row of its own."""
    row = months.get(month)
    if row is None:
        row = months[month] = {**months[recorded[0]], "month": month, "days_recorded": 0,
                               "days_driving": 0, **{key: 0 for key in _TOTAL_KEYS.values()},
                               "distance_km": 0, "infringements_561": 0, "indeterminate_561": 0,
                               "card_gaps_34": 0, "infringements_2002_15": 0,
                               "indeterminate_2002_15": 0}
    return row


def _add_561_counts(months: dict, days: list[dict], conditions=None, generation=None,
                    week_timezone="UTC", places=None) -> None:
    from core.analysis.regulation_561 import analyse_days
    report = analyse_days(days, conditions, generation=generation, week_timezone=week_timezone,
                          places=places)
    for row in months.values():
        row["infringements_561"] = 0
        row["indeterminate_561"] = 0
        row["card_gaps_34"] = 0
    recorded = sorted(months)
    for finding in report.get("findings") or []:
        month = _finding_month(finding, recorded)
        row = _month_row(months, month, recorded)
        if finding.get("status") == "infringement":
            row["infringements_561"] += 1
        elif finding.get("status") == "indeterminate":
            row["indeterminate_561"] += 1
    # the card-out periods of art. 34(3): information beside the results, in no count of them
    for gap in (report.get("card_gaps") or {}).get("items") or []:
        month = _finding_month(gap, recorded)
        row = _month_row(months, month, recorded)
        row["card_gaps_34"] += 1


def _add_working_time_counts(months: dict, days: list[dict], conditions=None, generation=None) -> None:
    report = working_time.analyse_days(days, conditions, generation=generation)
    for row in months.values():
        row["infringements_2002_15"] = 0
        row["indeterminate_2002_15"] = 0
    # months with days only: a row the 561 step added for a result has no day of its own
    recorded = sorted(month for month, row in months.items() if row["days_recorded"])
    for finding in report["findings"]:
        if finding["rule"] == working_time.RULE_AVERAGE:
            # the 4 months end where the average is judged: a month boundary counts the month before
            last = datetime.strptime(finding["end"], "%Y-%m-%dT%H:%MZ") - timedelta(minutes=1)
            finding = {**finding, "start": f"{last:%Y-%m-%dT%H:%MZ}"}
        month = _finding_month(finding, recorded)
        row = _month_row(months, month, recorded)
        if finding["status"] == working_time.STATUS_INFRINGEMENT:
            row["infringements_2002_15"] += 1
        else:
            row["indeterminate_2002_15"] += 1


def _hm(minutes) -> str:
    return f"{int(minutes) // 60}:{int(minutes) % 60:02d}"


def format_table(rows: list[dict], week_timezone: str = "UTC") -> list[str]:
    """Plain-text table for the terminal (durations as h:mm)."""
    header = ("Type", "Card / vehicle", "Month", "Days", "Drv days", "Drive", "Work",
              "Rest", "Avail", "Unknown", "km", "561 inf.", "561 ind.", "2002/15 inf.",
              "2002/15 check", "34(3) info")
    lines = [" | ".join(header)]
    for r in rows:
        lines.append(" | ".join(str(v) for v in (
            r["entity_type"], r["entity_id"], r["month"], r["days_recorded"],
            r["days_driving"], _hm(r["drive_min"]), _hm(r["work_min"]),
            _hm(r["rest_min"]), _hm(r["available_min"]), _hm(r["unknown_min"]),
            r["distance_km"], r["infringements_561"], r["indeterminate_561"],
            r["infringements_2002_15"], r["indeterminate_2002_15"], r["card_gaps_34"])))
    if not rows:
        lines.append("(no driver card or vehicle unit with a known identity)")
    lines.append(f"34(3) info: {CARD_GAP_NOTE}")
    lines.append(f"{LABEL_2002_15}: {NOTE_2002_15}")
    lines.append(f"{LABEL_561}: {_notes(week_timezone)[0][1]}")
    return lines


def write_period_report(rows: list[dict], path: str, week_timezone: str = "UTC") -> None:
    """Write ``rows`` as ``.csv`` (semicolon, UTF-8 with BOM) or ``.xlsx``.

    The data come first, header in the first row, one row per entity and
    month, exactly as before; the :data:`NOTES` follow them (see the module
    docstring), also when there is no row.

    Every cell goes through :func:`spreadsheet_text`: a name or an identifier
    comes from the file and can open with ``=`` or carry a control byte. The
    file is written under a temporary name and moved into place only when it
    is complete, so a failure never leaves a truncated report.
    """
    with atomic_target(path) as temp:
        if path.lower().endswith(".xlsx"):
            _write_xlsx(rows, temp, week_timezone)
        else:
            _write_csv(rows, temp, week_timezone)


def _write_xlsx(rows: list[dict], path: str, week_timezone: str) -> None:
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    book = Workbook()
    sheet = book.active
    sheet.title = "Period report"
    sheet.append([label for _key, label in COLUMNS])
    for r in rows:
        sheet.append([spreadsheet_text(r[key]) for key, _label in COLUMNS])
    sheet.freeze_panes = "A2"
    for column, (key, _label) in enumerate(COLUMNS, start=1):
        if key in ("infringements_561", "indeterminate_561"):
            sheet.cell(row=1, column=column).comment = Comment(
                f"{LABEL_561}: {_notes(week_timezone)[0][1]}", "DDD Tachograph Reader")
        elif key in ("infringements_2002_15", "indeterminate_2002_15"):
            sheet.cell(row=1, column=column).comment = Comment(
                f"{LABEL_2002_15}: {NOTE_2002_15}", "DDD Tachograph Reader")
        elif key == "card_gaps_34":
            sheet.cell(row=1, column=column).comment = Comment(CARD_GAP_NOTE, "DDD Tachograph Reader")
    notes = book.create_sheet("Notes")
    for label, text in _notes(week_timezone):
        notes.append([spreadsheet_text(label), spreadsheet_text(text)])
    notes.column_dimensions["A"].width = 16
    notes.column_dimensions["B"].width = 120
    book.save(path)


def _write_csv(rows: list[dict], path: str, week_timezone: str) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow([label for _key, label in COLUMNS])
        for r in rows:
            writer.writerow([spreadsheet_text(r[key]) for key, _label in COLUMNS])
        writer.writerow([])
        for label, text in _notes(week_timezone):
            writer.writerow([spreadsheet_text(label), spreadsheet_text(text)])
