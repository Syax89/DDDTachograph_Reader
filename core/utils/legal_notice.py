"""Legal notice and download-interval notes for the reports (PDF, Excel, CSV).

The reports are read by people who may take them for an official document.
Every export therefore states that the program is not official control
software and that the report has no legal value, and recalls the legal limits
on downloading:

* Regulation (EU) No 581/2010, art. 1(3): the relevant data are downloaded at
  most every 90 days from the vehicle unit and every 28 days from the driver
  card, counting only days with a recorded activity (recital 3); art. 1(4): in
  such a way that no data is lost.
* Regulation (EU) No 165/2014, art. 36(1)-(2), as amended by Regulation (EU)
  2020/1054 (art. 2(12), applicable from 31 December 2024): at a roadside check
  a driver must be able to produce the driver card and the manual records and
  printouts (or record sheets) for the current day and the preceding 56 days.

:func:`download_interval_notes` compares the newest time the file records with
the previous download the file itself recorded (EF Card_Download on a card,
VuDownloadActivityData on a vehicle unit; both hold the download *before* this
one, see ``TachoParser._signature_timestamp``). A note is written only when
the days with a recorded activity in that interval exceed the legal maximum,
or, when the file does not reach back to the previous download, the calendar
interval does (then without a conclusion). It is a hint to look closer, not a
finding: it is measured on the data, not on the actual download dates.
"""

from __future__ import annotations

from datetime import datetime, timezone

from core.utils import pseudonymise

#: One sentence for page footers.
SHORT_NOTICE = "Not official control software · no legal value"

LEGAL_NOTICE = (
    "Produced by DDD Tachograph Reader, open-source software. It is not official control "
    "software, and this report has no legal value: it shows what this program decoded from "
    "the file. The original .ddd download is the reference; for legal questions see the "
    "official texts on EUR-Lex (Regulation (EU) No 165/2014, Regulation (EC) No 561/2006).")

DOWNLOAD_LIMITS_NOTE = (
    "Data must be downloaded from a driver card within 28 days and from a vehicle unit within 90 "
    "days, counting only days with a recorded activity, so that no data is lost (Regulation (EU) "
    "No 581/2010, art. 1 and recital 3). At a roadside "
    "check a driver must be able to show the driver card and the records of the current day and "
    "the preceding 56 days (Regulation (EU) No 165/2014, art. 36, as amended by Regulation (EU) "
    "2020/1054, from 31 December 2024).")

CARD_MAX_DAYS = 28
VU_MAX_DAYS = 90

#: Labels of the rows :func:`legal_notice_rows` returns.
LABEL_NOTICE = "Legal notice"
LABEL_LIMITS = "Download limits"
LABEL_INTERVAL = "Download interval"


def _time(value):
    """ISO-8601 text → aware UTC datetime, or ``None``."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _records(data, key):
    value = data.get(key)
    if isinstance(value, dict):
        return [value]
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _newest(times):
    times = [t for t in times if t is not None]
    return max(times) if times else None


def _previous_download(data, is_vu):
    if is_vu:
        overview = data.get("vu_overview") if isinstance(data.get("vu_overview"), dict) else {}
        last = overview.get("last_download") if isinstance(overview.get("last_download"), dict) else {}
        return _newest([_time(r.get("downloading_time")) for r in _records(data, "download_activities")]
                       + [_time(last.get("time"))])
    return _newest([_time(r.get("download_time")) for r in _records(data, "card_downloads")])


def _vu_downloadable_end(data):
    """End of the vehicle unit's downloadable period (VuDownloadablePeriod maxDownloadableTime)."""
    overview = data.get("vu_overview") if isinstance(data.get("vu_overview"), dict) else {}
    period = overview.get("downloadable_period") if isinstance(overview.get("downloadable_period"), dict) else {}
    return _newest([_time(period.get("max"))]
                   + [_time(r.get("max_downloadable_time")) for r in _records(data, "downloadable_periods")])


def _activity_dates(data):
    """Dates of the day records that hold a recorded activity (581/2010, recital 3).

    A day counts when one of its changes was recorded with a card inserted
    (driver card days are written only then), or records driving, work or
    availability (a vehicle unit also records those without a card).
    """
    dates = set()
    for day in _records(data, "activities"):
        try:
            when = datetime.strptime(str(day.get("date")), "%d/%m/%Y").date()
        except ValueError:
            continue
        changes = [ch for ch in day.get("changes") or [] if isinstance(ch, dict)]
        if any(ch.get("card_inserted") is not False
               or str(ch.get("activity", "")).upper() in ("DRIVE", "WORK", "AVAILABLE")
               for ch in changes):
            dates.add(when)
    return dates


def _all_dates(data):
    dates = set()
    for day in _records(data, "activities"):
        try:
            dates.add(datetime.strptime(str(day.get("date")), "%d/%m/%Y").date())
        except ValueError:
            continue
    return dates


def download_interval_facts(data) -> list[dict]:
    """The download interval that exceeds the legal maximum, as data (B06).

    One dict, or none, with the same rule as :func:`download_interval_notes`
    (which builds the exports' English sentences from it), so the window can
    show the finding in its own language:

    * ``kind``: ``"counted"`` (days with a recorded activity, compared with the
      maximum) or ``"calendar"`` (the file does not reach back to the previous
      download: calendar days, no conclusion);
    * ``what``: ``"card"`` or ``"vu"``; ``limit``: 28 or 90;
    * ``days``: the days counted (or the calendar days);
    * ``previous``: the previous download recorded in the file (aware UTC);
    * ``last_activity``: the last day with a recorded activity, or ``None``;
    * ``vu_end``: the end of a vehicle unit's downloadable period, or ``None``.

    Regulation (EU) No 581/2010 counts only days with a recorded activity
    (recital 3). They are counted when the file's day records reach back to
    the previous download, so every day since then is in the file; otherwise
    only the calendar interval is reported, without a conclusion. Intervals
    are differences between UTC dates. The last recorded activity and, for a
    vehicle unit, the end of its downloadable period are reported separately:
    the downloadable period can run past the last day with activity.
    """
    if not isinstance(data, dict):
        return []
    meta = data.get("metadata")
    is_vu = bool(meta.get("is_vu")) if isinstance(meta, dict) else False
    previous = _previous_download(data, is_vu)
    recorded = _all_dates(data)
    active_all = _activity_dates(data)
    last_activity = max(active_all) if active_all else None
    vu_end = _vu_downloadable_end(data) if is_vu else None
    ends = [d for d in (last_activity, vu_end.date() if vu_end else None) if d is not None]
    if previous is None or not ends:
        return []
    end = max(ends)
    calendar_days = (end - previous.date()).days
    limit, what = (VU_MAX_DAYS, "vu") if is_vu else (CARD_MAX_DAYS, "card")
    if calendar_days <= limit:
        return []                       # activity days can never exceed calendar days
    fact = {"what": what, "limit": limit, "previous": previous,
            "last_activity": last_activity, "vu_end": vu_end}
    if not recorded or min(recorded) > previous.date():
        return [dict(fact, kind="calendar", days=calendar_days)]
    active = [d for d in active_all if d > previous.date()]
    if len(active) <= limit:
        return []
    return [dict(fact, kind="counted", days=len(active))]


def download_interval_notes(data) -> list[str]:
    """The exports' English sentence for each :func:`download_interval_facts` item."""
    notes = []
    for fact in download_interval_facts(data):
        previous, last_activity, vu_end = fact["previous"], fact["last_activity"], fact["vu_end"]
        limit, days = fact["limit"], fact["days"]
        what, point = (("vehicle unit", "(a)") if fact["what"] == "vu"
                       else ("driver card", "(b)"))
        reach = (f"Its last recorded activity is on {last_activity:%Y-%m-%d}" if last_activity
                 else "It holds no day with a recorded activity")
        if vu_end is not None:
            reach += f"; the vehicle unit's downloadable period ends on {vu_end:%Y-%m-%d}"
        reach += "."
        if fact["kind"] == "calendar":
            notes.append(
                f"The previous download recorded in this file was on {previous:%Y-%m-%d}. {reach} "
                f"That is {days} calendar days. Regulation (EU) No 581/2010 counts only days with a "
                f"recorded activity (recital 3; maximum {limit} for a {what}, art. 1(3){point}), and "
                f"this file does not reach back to that download, so those days cannot be counted "
                f"here. No conclusion is drawn.")
        else:
            notes.append(
                f"{days} days with a recorded activity follow the previous download recorded in this "
                f"file ({previous:%Y-%m-%d}). {reach} The maximum for a {what} is {limit} days with a "
                f"recorded activity (Regulation (EU) No 581/2010, art. 1(3){point} and recital 3). "
                f"This is measured on the recorded data, not on the actual download dates: check the "
                f"company's download records.")
    return notes


def legal_notice_rows(data) -> list[tuple[str, str]]:
    """``(label, text)`` rows every export writes: the notice, the limits, any interval note.

    A pseudonymised copy (:mod:`core.utils.pseudonymise`) also gets its note,
    second, under :data:`pseudonymise.LABEL`.
    """
    rows = [(LABEL_NOTICE, LEGAL_NOTICE), (LABEL_LIMITS, DOWNLOAD_LIMITS_NOTE)]
    rows += [(LABEL_INTERVAL, note) for note in download_interval_notes(data)]
    if pseudonymise.is_pseudonymised(data):
        # Right after the notice: a reader must know at once that the names and
        # numbers are placeholders (F03).
        rows.insert(1, (pseudonymise.LABEL, pseudonymise.NOTE))
    return rows
