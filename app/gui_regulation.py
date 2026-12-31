"""Regulation (EC) No 561/2006 results in the window (P-5): data and texts, no Tk.

The window shows the analysis the CLI (``--rules``) and the exports run,
:func:`core.analysis.regulation_561.analyse_result`, never a check of its own:

* :func:`analyse` runs it (the load thread calls it, and again when the
  transport type or the time zone of the weeks changes);
* :func:`place` puts each result on one row of the Daily Activities table: the
  last day of its period (a week or two weeks included), or the nearest
  earlier day the file has when that day has no row;
* :func:`shown` is what a table shows, as data: one entry per result, with
  the row it sits on; :func:`results` is the same over all the file's days.
  Neither needs a display, so the results can be compared with
  ``cli --json --rules`` file by file;
* the other functions build the texts: the column cell, the month total, the
  KPI captions and the explanation panel.

Every text here was agreed with DDD Normativa (``testi-gui-P2-P5.md``, P-5);
a change of wording goes through them first.
"""
import logging
import zoneinfo
from datetime import datetime, timedelta, timezone

from app.i18n import _
from core.analysis import regulation_561 as r561

_log = logging.getLogger(__name__)

INFRINGEMENT = r561.STATUS_INFRINGEMENT
TO_BE_CHECKED = r561.STATUS_INDETERMINATE

#: The transport types of the menu, in its order; ``None`` is "Not specified",
#: the default, as the CLI without ``--transport``.
TRANSPORTS = (None, r561.TRANSPORT_GOODS, r561.TRANSPORT_PASSENGER)


#: The time zone the weeks are counted in unless the user chooses another (F05).
UTC = "UTC"
#: The rules whose result depends on where a week starts (art. 6(1) extensions,
#: 6(2), 6(3), 8(6)): their explanation says which time zone counted the weeks.
WEEK_RULES = frozenset({r561.RULE_DAILY_EXTENSIONS, r561.RULE_WEEKLY_DRIVING,
                        r561.RULE_FORTNIGHTLY_DRIVING, r561.RULE_WEEKLY_REST_TWO_WEEKS})
#: The rules whose result spans whole weeks (6(2), 6(3), 8(6)): with a zone other
#: than UTC the panel dates them with the week of that zone (``local_start`` /
#: ``local_end`` of the analysis), F05 §7. Everything else stays in UTC.
WHOLE_WEEK_RULES = frozenset({r561.RULE_WEEKLY_DRIVING, r561.RULE_FORTNIGHTLY_DRIVING,
                              r561.RULE_WEEKLY_REST_TWO_WEEKS})


# ── The analysis ─────────────────────────────────────────────────────────────
def analyse(data, transport=None, zone=UTC):
    """The report of ``analyse_result`` for a parsed file, or ``None`` if it fails.

    The same call as ``cli --rules [--transport] [--week-timezone]``. A failure
    is logged and leaves the window without results rather than stopping the
    load. *zone* is checked before (:func:`checked_zone`).
    """
    try:
        return r561.analyse_result(data, transport=transport, week_timezone=zone)
    except Exception:
        _log.exception("Regulation 561/2006 analysis failed")
        return None


def checked_zone(name):
    """*name* as the analysis takes it (``"UTC"`` or an IANA name), or ``ValueError``.

    The analysis's own check (the CLI's too): an unknown name, or one the
    machine has no time zone data for, is refused, never replaced by UTC.
    """
    text = name.strip() if isinstance(name, str) else name
    if text in (UTC, zone_names()[0]):
        return UTC
    return r561._Zone(text).name


def zone_names():
    """The menu's entries: UTC first, then the European IANA zones.

    Any other IANA name can be typed in the menu.
    """
    try:
        known = zoneinfo.available_timezones()
    except Exception:           # no time zone data at all: UTC, and typing
        known = set()
    europe = sorted(name for name in known if name.startswith("Europe/"))
    return (_("UTC (tachograph time)"), *europe)


def zone_display(name):
    """What the menu shows for *name*."""
    return zone_names()[0] if name == UTC else name


def zone_label():
    return _("Weeks in:")


def zone_tip():
    return _("The week runs from Monday 00:00 to Sunday 24:00 in this time zone. "
             "The tachograph records UTC and the Regulation does not name a time "
             "zone: a result near the start or end of a week can differ.")


def zone_error(name, current):
    """The message beside the menu when *name* is not a time zone; *current* stays."""
    return _("“{name}” is not a time zone the analysis knows. Choose one from the "
             "list, or type an IANA name such as Europe/Rome. The weeks are still "
             "counted in {zone}.").format(name=name, zone=current)


def saved_zone_error(name):
    """The message when the time zone saved last time cannot be used here."""
    return _("The time zone saved last time, “{name}”, is not known on this "
             "computer: the weeks are counted in UTC.").format(name=name)


def zone_line(found, zone):
    """"Weeks counted in …" when a result of *found* depends on the weeks, else ``None``.

    The line is there with UTC too, so that nobody reads the weeks as local time.
    With another zone it also says that only the weekly results are dated in
    that zone (F05 §7): the other dates and the times stay in UTC.
    """
    if not any(f.get("rule") in WEEK_RULES for f in found or []):
        return None
    if zone == UTC:
        return _("Weeks counted in {zone}.").format(zone=zone)
    return _("Weeks counted in {zone}. The dates of weekly results are those of that "
             "week; other dates and times are in UTC.").format(zone=zone)


def is_analysed(report):
    """Whether *report* holds a driver-card analysis (results can be shown)."""
    return bool(report) and report.get("status") == "analysed"


def is_vehicle_unit(report):
    """Whether *report* is the "not analysed" answer for a vehicle-unit file."""
    return bool(report) and report.get("status") == "not_applicable"


def not_analysed(report):
    """The stretches the analysis left out, one window line each (P-11).

    ``report["not_analysed"]`` (a run of more than ``LONG_GAP_DAYS`` days
    with no record; the line states that number, read from the core): each ``{"start", "end", "reason"}`` gives "Not analysed
    (UTC): first day → last day." and why, in the chosen language. The dates
    are the stretch the report gives (the end at 00:00 belongs to the day
    before), the days of the Daily Activities table. An unknown reason code
    gets only the plain statement, never the analysis's English text.
    """
    if not is_analysed(report):
        return []
    lines = []
    for gap in report.get("not_analysed") or []:
        if not isinstance(gap, dict):
            continue
        dates = _("Not analysed (UTC): {start} → {end}.").format(
            start=_date(first_day(gap)), end=_date(last_day(gap)))
        if gap.get("reason") == "no_records":
            why = _("This stretch is part of a gap of more than {days} days with no record, "
                    "so nothing in it is judged; reduced daily rests (art. 8(4)) are counted "
                    "afresh after it. A wrong date in the file can leave such a gap too."
                    ).format(days=r561.LONG_GAP_DAYS)
        else:
            why = _("This stretch is left out of the analysis.")
        lines.append(f"{dates} {why}")
    return lines


def _gap_count(report):
    gaps = (report or {}).get("card_gaps") if is_analysed(report) else None
    return (gaps or {}).get("count") or 0


def card_gap_note_short(report):
    """The first part of the note on the card-out periods: the count, or ``None`` without periods (art. 34(3))."""
    count = _gap_count(report)
    if count <= 0:
        return None
    return _("Card out, no manual entry (art. 34(3)): {count}.").format(count=count)


def card_gap_note_compact(report):
    """The smallest form of the note (an information sign, the article and the count, no words), or ``None`` without periods.

    For a status bar with no room for a sentence: the number is the article's
    own and the count is a number, so it needs no translation. The whole note
    is its tip (hover and keyboard focus) and the window it opens says the rest.
    """
    count = _gap_count(report)
    if count <= 0:
        return None
    return f"\u24d8 34(3): {count}"


def card_gap_note(report):
    """The whole one-line note on the periods with the card out and no manual entry, or ``None``.

    They are information the card gives, not results: the second sentence says
    it, in the chosen language. ``None`` when the card has no such period.
    """
    short = card_gap_note_short(report)
    if short is None:
        return None
    return short + " " + _("Data of the card, not an infringement.")


def card_gap_explanation(report):
    """The full sentence that heads the list of the periods, or ``None`` without periods."""
    count = _gap_count(report)
    if count <= 0:
        return None
    return _("Periods with the card out and no manual entry (art. 34(3) of Regulation (EU) "
             "No 165/2014): {count}. Data of the card, not an infringement: they are not "
             "counted among the results. The card does not show what the driver did: the gap "
             "is not proof of rest or of a break, but the unrecorded time is read like any "
             "unrecorded period, so the favourable reading takes it as rest and can turn an "
             "infringement into “To be checked”.").format(count=count)


def card_gap_lines(report):
    """The detail of :func:`card_gap_note`, one line for each period (UTC), in time order."""
    if not is_analysed(report):
        return []
    lines = []
    for item in (report.get("card_gaps") or {}).get("items") or []:
        if not isinstance(item, dict):
            continue
        start, end = _when(item.get("start")), _when(item.get("end"))
        if start is None or end is None:
            continue
        lines.append(_("{start} → {end} (UTC): card out for {total}, {entered} not covered by a "
                       "manual entry.").format(
            start=start.strftime("%d/%m/%Y %H:%M"), end=end.strftime("%d/%m/%Y %H:%M"),
            total=duration(item.get("card_out_min")), entered=duration(item.get("uncovered_min"))))
    return lines


# ── Where a result goes ──────────────────────────────────────────────────────
def _when(text):
    """``'YYYY-MM-DDTHH:MMZ'`` → aware datetime, or ``None``."""
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def first_day(finding):
    """The ISO date the result's period starts on (UTC)."""
    start = _when(finding.get("start"))
    return start.date().isoformat() if start else ""


def last_day(finding):
    """The ISO date of the last day the result's period covers (UTC).

    A period that ends at 00:00 ends with the day before.
    """
    start, end = _when(finding.get("start")), _when(finding.get("end"))
    if end is None:
        return first_day(finding)
    if start is not None and end > start:
        end -= timedelta(minutes=1)
    return end.date().isoformat()


def row_day(date_text):
    """``dd/mm/yyyy`` (the table's Date) → ISO date, or the text unchanged."""
    try:
        day, month, year = str(date_text).split("/")
        return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"
    except ValueError:
        return str(date_text)


def rows_of(activities):
    """The ISO days a list of day records (``data["activities"]``) has rows for."""
    return {row_day(day.get("date", "")) for day in activities or [] if isinstance(day, dict)}


#: The names a generation gives its Daily Activities list.
DAILY_LISTS = ("DriverActivityData", "Daily Activities")


def file_days(data):
    """The ISO days of every Daily Activities table of *data* (all generations)."""
    data = data if isinstance(data, dict) else {}
    days = rows_of(data.get("activities"))
    for items in (data.get("generations") or {}).values():
        if not isinstance(items, dict):
            continue
        for name in DAILY_LISTS:
            if isinstance(items.get(name), list):
                days |= rows_of(items[name])
    return days


def place(findings, row_days, file_days=None):
    """``{ISO day: [results]}``: each result on the row of its last day.

    *row_days* are the ISO days the table has rows for; *file_days* the days
    of every Daily Activities table of the file (default: *row_days*). A card
    can hold one table per generation, each over its own days.

    When the last day has no row (a day missing from the file), the result goes
    on the nearest earlier day of the *file*, and belongs to the table that has
    that day. So a missing day between the last Gen1 day and the first Gen2 day
    puts the result on the last Gen1 row, once, not on neither table. A result
    whose last day is before the file's first day or after its last is not
    shown. On each day the infringements come first, then the results to be
    checked, each group in the analysis's order.
    """
    days = set(row_days)
    every_day = sorted(days | set(file_days or ()))
    placed = {}
    if not days:
        return placed
    for finding in findings or []:
        day = last_day(finding)
        if not every_day[0] <= day <= every_day[-1]:
            continue
        day = [d for d in every_day if d <= day][-1]
        if day in days:
            placed.setdefault(day, []).append(finding)
    for day, found in placed.items():
        placed[day] = ([f for f in found if f.get("status") == INFRINGEMENT]
                       + [f for f in found if f.get("status") != INFRINGEMENT])
    return placed


def shown(report, row_days):
    """What a Daily Activities table shows for *report*, as data (no display needed).

    One dict per result: ``rule``, ``start``, ``end``, ``status``, ``reasons``
    (as in ``cli --json --rules``) and ``row``, the ISO day of the table row it
    is shown on. *row_days*: the table's days (:func:`rows_of`).
    """
    if not is_analysed(report):
        return []
    out = []
    for day, found in sorted(place(report.get("findings") or [], row_days).items()):
        for f in found:
            out.append({"rule": f.get("rule"), "start": f.get("start"), "end": f.get("end"),
                        "status": f.get("status"), "reasons": list(f.get("reasons") or []),
                        "row": day})
    return out


def results(data, transport=None):
    """The results the window shows for a parsed file, over all its days.

    The pure function the load thread runs (through :func:`analyse`), for a
    comparison with ``cli --json --rules [--transport]`` without a display.
    A vehicle-unit file has none (the window shows the P5-15 sentence).
    """
    report = analyse(data, transport)
    return shown(report, rows_of((data or {}).get("activities")))


def counts(findings):
    """``(infringements, to be checked)`` among *findings*."""
    infringements = sum(1 for f in findings if f.get("status") == INFRINGEMENT)
    return infringements, len(findings) - infringements


# ── Texts ────────────────────────────────────────────────────────────────────
def column_title():
    return _("Reg. 561/2006 + 165/2014")                                        # P5-1


def card_titles():
    """The captions of the two KPI cards (P5-6, P5-7)."""
    return _("Reg. 561/2006 + 165/2014 · infringements"), _("Reg. 561/2006 + 165/2014 · to be checked")


def notice():
    """The fixed sentence of the note under the results (P5-11)."""
    return _("Indicative only; not a legal determination.")


def vehicle_unit_note():
    """Shown on a vehicle-unit file instead of the column (P5-15)."""
    return _("Driving and rest times are analysed only for driver-card downloads.")


def transport_label():
    return _("Transport type:")                                      # P5-16


def transport_names():
    """The menu's entries, in :data:`TRANSPORTS` order (P5-16)."""
    return (_("Not specified"), _("Goods"), _("Passengers"))


def transport_tip():
    return _("The card does not record the kind of transport. Choosing it only "  # P5-17
             "removes the derogations of the other sector; it does not prove that "
             "a derogation applies.")


def short_name(rule):
    """The rule's short name, for the column (P5-2, P5-3)."""
    names = {
        r561.RULE_BREAK: _("break"),
        r561.RULE_DAILY_DRIVING: _("daily driving"),
        r561.RULE_DAILY_EXTENSIONS: _("10 h driving days"),
        r561.RULE_WEEKLY_DRIVING: _("weekly driving"),
        r561.RULE_FORTNIGHTLY_DRIVING: _("driving over two weeks"),
        r561.RULE_DAILY_REST: _("daily rest"),
        r561.RULE_REDUCED_REST_COUNT: _("reduced daily rests"),
        r561.RULE_WEEKLY_REST_START: _("weekly rest"),
        r561.RULE_WEEKLY_REST_TWO_WEEKS: _("weekly rests over two weeks"),
        r561.RULE_REST_COMPENSATION: _("weekly rest compensation"),
        r561.RULE_PLACE_START: _("country at start of work day"),
        r561.RULE_PLACE_END: _("country at end of work day"),
    }
    return names.get(rule, rule)


def full_title(rule):
    """The rule's full title and article, for the panel (P5-12)."""
    titles = {
        r561.RULE_BREAK: (_("Break after 4h30 of driving"), _("Art. 7")),
        r561.RULE_DAILY_DRIVING: (_("Daily driving time"), _("Art. 6(1)")),
        r561.RULE_DAILY_EXTENSIONS: (_("Extended (10 h) driving days per week"), _("Art. 6(1)")),
        r561.RULE_WEEKLY_DRIVING: (_("Weekly driving time"), _("Art. 6(2)")),
        r561.RULE_FORTNIGHTLY_DRIVING: (_("Driving time in two consecutive weeks"), _("Art. 6(3)")),
        r561.RULE_DAILY_REST: (_("Daily rest within 24 hours"), _("Art. 8(1)-(2)")),
        r561.RULE_REDUCED_REST_COUNT: (_("Reduced daily rests between weekly rests"),
                                       _("Art. 8(4)")),
        r561.RULE_WEEKLY_REST_START: (_("Weekly rest within six 24-hour periods"),
                                      _("Art. 8(6)")),
        r561.RULE_WEEKLY_REST_TWO_WEEKS: (_("Weekly rests in two consecutive weeks"),
                                          _("Art. 8(6), 8(9)")),
        r561.RULE_REST_COMPENSATION: (_("Compensation of a reduced weekly rest"),
                                      _("Art. 8(6b)-(7)")),
        r561.RULE_PLACE_START: (_("Country at the start of the daily working period"),
                                _("Art. 34(7) Reg. 165/2014")),
        r561.RULE_PLACE_END: (_("Country at the end of the daily working period"),
                              _("Art. 34(7) Reg. 165/2014")),
    }
    if rule in titles:
        return titles[rule]
    article, title = r561.RULES.get(rule, ("", rule))
    return title, article


def _finding_title(finding):
    """:func:`full_title` of one result: a daily rest judged against 30 h (art. 8(5)) has its own."""
    if (finding.get("rule") == r561.RULE_DAILY_REST
            and finding.get("article") == r561.MULTI_MANNING_DAILY_REST[0]):
        return _("Daily rest within 30 hours (two drivers)"), _("Art. 8(5)")
    return full_title(finding.get("rule"))


def _status_text(finding):
    name = short_name(finding.get("rule"))
    if finding.get("status") == INFRINGEMENT:
        return _("Infringement · {rule}").format(rule=name)             # P5-2
    return _("To be checked · {rule}").format(rule=name)               # P5-3


def cell_text(found):
    """The column cell of one row: the first result, then how many others (P5-4/5)."""
    if not found:
        return "—"                                                     # P5-5
    text = _status_text(found[0])
    if len(found) > 1:
        text = _("{text} (+{n})").format(text=text, n=len(found) - 1)
    return text


def count_text(found):
    """The month-total cell: infringements · to be checked (P5-8, P5-9, P5-10)."""
    infringements, to_check = counts(found)
    parts = []
    if infringements:
        # The catalogs have no plural forms: two msgids, chosen for n == 1.
        parts.append((_("{n} infringement") if infringements == 1
                      else _("{n} infringements")).format(n=infringements))
    if to_check:
        parts.append(_("{n} to be checked").format(n=to_check))
    if len(parts) == 2:
        return _("{a} · {b}").format(a=parts[0], b=parts[1])
    return parts[0] if parts else "—"


def duration(minutes):
    """``130`` → ``'2 h 10 min'`` (the format of the panel's texts)."""
    minutes = max(0, int(minutes or 0))
    hours, rest = divmod(minutes, 60)
    if hours and rest:
        return _("{hours} h {minutes} min").format(hours=hours, minutes=rest)
    if hours:
        return _("{hours} h").format(hours=hours)
    return _("{minutes} min").format(minutes=rest)


def _value(amount, unit):
    if unit == "minutes":
        return duration(amount)
    return str(amount)


def _date(iso_day):
    """ISO date → ``dd/mm/yyyy``, like the table's Date column."""
    try:
        return datetime.strptime(iso_day, "%Y-%m-%d").strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return iso_day or ""


def local_week(finding, zone=UTC):
    """``(first day, last day)`` (ISO) of a whole-week result in *zone*, else ``None``.

    Only for :data:`WHOLE_WEEK_RULES` with a zone other than UTC, from the
    analysis's ``local_start`` / ``local_end`` (Monday 00:00 in the zone, with
    its offset). The end is excluded: Monday 00:00 ends with the Sunday before.
    """
    if zone == UTC or finding.get("rule") not in WHOLE_WEEK_RULES:
        return None
    try:
        start = datetime.fromisoformat(finding["local_start"])
        end = datetime.fromisoformat(finding["local_end"])
    except (KeyError, TypeError, ValueError):
        return None
    if end > start:
        end -= timedelta(minutes=1)
    return start.date().isoformat(), end.date().isoformat()


def period_text(finding, zone=UTC):
    """One day, or ``start → end`` when the result covers several (P5-13).

    A whole-week result counted in a zone other than UTC gives the dates of
    that week and the zone's name (F05 §7), the same in every language.
    """
    week = local_week(finding, zone)
    if week is not None:
        return _("{start} → {end} ({zone})").format(
            start=_date(week[0]), end=_date(week[1]), zone=zone)
    start, end = first_day(finding), last_day(finding)
    if start and end and start != end:
        return _("{start} → {end}").format(start=_date(start), end=_date(end))
    return _date(end or start)


def panel_title(finding, zone=UTC):
    """The heading of one result in the panel (P5-12, P5-13); *zone*: the weeks'."""
    title, article = _finding_title(finding)
    if finding.get("status") == INFRINGEMENT:
        text = _("Infringement — {date} · {title} ({article})")
    else:
        text = _("To be checked (indeterminate result) — {date} · {title} ({article})")
    return text.format(date=period_text(finding, zone), title=title, article=article)


def _infringement_body(finding):
    """P5-14: what was recorded against the limit."""
    unit = finding.get("unit")
    measured = _value(finding.get("measured"), unit)
    limit = _value(finding.get("limit"), unit)
    rule = finding.get("rule")
    if rule == r561.RULE_PLACE_START:
        return [_("The card holds no country entered for the start of this daily working "
                  "period.")]
    if rule == r561.RULE_PLACE_END:
        return [_("The card holds no country entered for the end of this daily working "
                  "period.")]
    if rule == r561.RULE_DAILY_REST:
        return [_("Longest rest in the window: {measured}. Minimum: {limit}.").format(
            measured=measured, limit=limit)]
    if rule == r561.RULE_REST_COMPENSATION:
        return [_("Longest rest that could make it up: {measured}. Needed: {limit} (the "
                  "missing hours plus 9 h).").format(measured=measured, limit=limit)]
    if rule == r561.RULE_WEEKLY_REST_TWO_WEEKS:
        return [_("Weekly rests in the two weeks: {measured}. Required: two regular "
                  "weekly rests, or one regular and one reduced of at least 24 h.").format(
            measured=measured)]
    return [_("Recorded: {measured}. Limit: {limit}.").format(measured=measured, limit=limit)]


def _cause(code, finding):
    """One paragraph for one cause of a result to be checked (W1–W13), or ``None``."""
    gap = duration(finding.get("unrecorded_min"))
    if code == r561.REASON_UNRECORDED:
        if finding.get("rule") == r561.RULE_DAILY_REST:                 # W1b
            return _("{duration} without records (card not inserted, or days missing). "
                     "If the driver rested during that time, the rest is sufficient; "
                     "otherwise it is not. The card data cannot decide this: check with "
                     "other evidence (for example a manual entry or the driver's "
                     "statement).").format(duration=gap)
        return _("{duration} without records (card not inserted, or days missing). "  # W1
                 "If the driver rested during that time, the rule is met; otherwise it "
                 "is not. The card data cannot decide this: check with other evidence "
                 "(for example a manual entry or the driver's statement).").format(
            duration=gap)
    if code == r561.REASON_SPLIT_REST:                                   # W10
        return _("{duration} without records (card not inserted, or days missing). Read "
                 "as one long rest, or as no rest, they do not meet the rule; read as two "
                 "weekly rests with a short activity between them, they can. The card data "
                 "cannot decide this: check with other evidence (for example a manual entry "
                 "or the driver's statement).").format(duration=gap)
    if code == r561.REASON_SPLIT_DAILY_REST:                             # W11
        return _("{duration} without records (card not inserted, or days missing). Read "
                 "as rest, or as no rest, they give more than three reduced daily rests "
                 "between two weekly rests; read with a short activity inside them, the "
                 "daily rests fall differently and they do not. The card data cannot decide "
                 "this: check with other evidence (for example a manual entry or the "
                 "driver's statement).").format(duration=gap)
    if code == r561.REASON_FAVOURABLE_ONLY:                              # W2
        return _("The result depends on how {duration} without records are read: read "
                 "as rest, they give this result; read as other activity, they do not. "
                 "The card data cannot decide this: check with other evidence.").format(
            duration=gap)
    if code == r561.REASON_CREW:                                         # W3
        return _("The card does not show whether there was a second driver for the whole "
                 "of this period: crew mode was recorded for part of it only, or part of "
                 "it was entered by hand without the card. With two drivers (the first "
                 "hour apart), a daily rest of 9 h within 30 h is enough. Check who was "
                 "in the vehicle.")
    if code == r561.REASON_CREW_BREAK:                                   # W12
        return _("In crew mode a driver may take the break, or a part of a split break, "
                 "in the vehicle while the other one drives, if not helping them. The "
                 "card shows availability in the co-driver slot that may be that break, "
                 "but not whether the driver was helping. Check what the driver did.")
    if code == r561.REASON_CREW_COUNT:                                   # W13
        return _("At least one of the rests counted here is a reduced daily rest on one "
                 "reading of the card only: the card does not show whether there was a "
                 "second driver, which allows 9 h within 30 h instead of 24 h, or the "
                 "rest runs past the 30th hour. So no infringement is claimed.")
    if code == r561.REASON_OUT_OF_SCOPE:                                 # W4
        return _("Driving outside the scope of the Regulation (OUT) was recorded. It is "
                 "not driving time; whether it counts as other work or as free time is "
                 "not recorded. Check what the trip was.")
    if code in _PLACE_CAUSES:
        return _place_cause(code, finding)
    if code == r561.REASON_CROSSING:                                     # W5
        return _("A ferry or train crossing was recorded. A regular daily rest (or a "
                 "reduced weekly rest) taken on board may be interrupted at most twice, "
                 "for 1 h in total, if the driver has access to a sleeper cabin, bunk or "
                 "couchette; a regular weekly rest only on a crossing of 8 h or more with "
                 "a sleeper cabin. The card does not record this. Check the crossing "
                 "documents.")
    if code == r561.REASON_PASSENGER_BREAK:                              # W6
        return _("In an occasional passenger service the break may be split into two "
                 "breaks of at least 15 min each, 45 min in total (from 22 May 2024). The "
                 "card does not record the kind of service: if it was one, the break may "
                 "be compliant.")
    if code == r561.REASON_PASSENGER_DAILY_REST:                         # W7
        return _("In a single occasional passenger service of at least 6 consecutive "
                 "24-hour periods the daily rest may be taken within 25 hours instead of "
                 "24, once (twice in a service of at least 8 consecutive 24-hour periods), "
                 "when that day's driving is at most 7 h (from 22 May 2024). The card does "
                 "not record the kind of service or its length.")
    if code == r561.REASON_TWO_REDUCED:                                  # W8
        return _("In international goods transport two reduced weekly rests in a row may "
                 "be taken if they start outside both the employer's Member State of "
                 "establishment and the country of the driver's residence; no four-week "
                 "window in the file fails the four-week condition. The card does not "
                 "record where the rests were taken or the kind of transport; "
                 "compensation is assessed separately.")
    if code == r561.REASON_TWELVE_DAYS:                                  # W9
        return _("In a single occasional passenger service the weekly rest may be "
                 "postponed for up to 12 consecutive 24-hour periods after a regular "
                 "weekly rest, under conditions the card does not record.")
    return None


#: The causes of the country entries (art. 34(7) of Regulation (EU) No 165/2014).
_PLACE_CAUSES = (r561.REASON_PLACE_BOUNDARY, r561.REASON_PLACE_ENTRY_ELSEWHERE,
                 r561.REASON_PLACE_BUFFER, r561.REASON_PLACE_UNREADABLE, r561.REASON_PLACE_SMART,
                 r561.REASON_PLACE_NO_DRIVING, r561.REASON_PLACE_OUT,
                 r561.REASON_PLACE_OVERWRITTEN, r561.REASON_PLACE_CROSSING)


def _place_cause(code, finding):
    """:func:`_cause` for a country that is not on the card."""
    if code == r561.REASON_PLACE_BOUNDARY:
        return _("Where this daily working period starts or ends is not certain: next to it "
                 "there is time without records or the edge of the data, work was entered by "
                 "hand without the card, or more than 24 hours pass with no 9-hour break. "
                 "Check when the work really started and ended.")
    if code == r561.REASON_PLACE_ENTRY_ELSEWHERE:
        return _("The card holds a country at another time of this period, or one assumed by "
                 "the tachograph. It may be the one that was due.")
    if code == r561.REASON_PLACE_BUFFER:
        return _("Daily working periods concerned: {n}. They are older than the places the "
                 "card still holds: the newest replace the oldest, so the card cannot show "
                 "whether the country was entered.").format(n=finding.get("measured"))
    if code == r561.REASON_PLACE_UNREADABLE:
        return _("The file is cut short, or holds a place record that cannot be read: it may "
                 "be the one of this period.")
    if code == r561.REASON_PLACE_SMART:
        return _("From 15 June 2019 a smart tachograph may record the position by itself, and "
                 "then the country need not be entered. This card does not show which "
                 "tachograph was used.")
    if code == r561.REASON_PLACE_NO_DRIVING:
        return _("No driving is recorded with the card in this period, so the card does not "
                 "show that a tachograph was in use.")
    if code == r561.REASON_PLACE_OUT:
        return _("Driving outside the scope of the Regulation (OUT) was recorded in this "
                 "period: the obligation may not apply. Check what the trip was.")
    if code == r561.REASON_PLACE_OVERWRITTEN:
        return _("A smart tachograph keeps the country entered when the card is withdrawn "
                 "only provisionally: the next end of a work day may have replaced it.")
    return _("A ferry or train crossing was recorded next to the start or end of this daily "
             "working period: where the work started or ended, and so which country was due, "
             "is not certain. Check the crossing documents.")


def panel_body(finding):
    """The paragraphs under one result's heading (P5-14, or one per cause W1–W13).

    A cause the window has no text for never hides the others: it gets the
    analysis's own English text for that cause, or, for a code the analysis
    does not name either, its whole English explanation (once).
    """
    if finding.get("status") == INFRINGEMENT:
        return _infringement_body(finding)
    paragraphs = []
    explanation_shown = False
    for code in finding.get("reasons") or []:
        text = _cause(code, finding)
        if text is None:
            text = r561.REASONS.get(code)
        if text is None and not explanation_shown:
            text = _explanation(finding)
            explanation_shown = True
        if text and text not in paragraphs:
            paragraphs.append(text)
    if not paragraphs:
        explanation = _explanation(finding)
        if explanation:
            paragraphs = [explanation]
    return paragraphs


def _explanation(finding):
    """The analysis's English explanation, without its closing sentence (the panel adds it)."""
    explanation = str(finding.get("explanation") or "")
    return explanation.replace(r561.FINDING_NOTICE, "").strip()


def panel(found, zone=UTC):
    """The panel for one row: ``[(status, heading, [paragraphs]), ...]``.

    *zone*: the time zone the weeks were counted in (the headings of the
    whole-week results use it). The panel adds :func:`notice` after the last
    result, always.
    """
    return [(f.get("status"), panel_title(f, zone), panel_body(f)) for f in found]
