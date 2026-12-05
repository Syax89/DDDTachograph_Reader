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

from datetime import datetime, timedelta, timezone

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


def _latest_activity(data):
    """End of the newest dated activity day (its ``recorded_until`` cut, else 24:00)."""
    latest = None
    for day in _records(data, "activities"):
        try:
            when = datetime.strptime(str(day.get("date")), "%d/%m/%Y").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        cut = str(day.get("recorded_until") or "")
        try:
            hours, minutes = (int(part) for part in cut.split(":"))
            end = when + timedelta(hours=hours, minutes=minutes)
        except ValueError:
            end = when + timedelta(days=1)
        latest = end if latest is None or end > latest else latest
    return latest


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


def _newest_data(data, is_vu):
    times = [_latest_activity(data)]
    if is_vu:
        overview = data.get("vu_overview") if isinstance(data.get("vu_overview"), dict) else {}
        period = overview.get("downloadable_period") if isinstance(overview.get("downloadable_period"), dict) else {}
        times.append(_time(period.get("max")))
        times += [_time(r.get("max_downloadable_time")) for r in _records(data, "downloadable_periods")]
    return _newest(times)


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


def download_interval_notes(data) -> list[str]:
    """Notes for a download whose data reach further past the previous download than allowed.

    Regulation (EU) No 581/2010 counts only days with a recorded activity
    (recital 3). They are counted when the file's day records reach back to
    the previous download, so every day since then is in the file; otherwise
    only the calendar interval is reported, without a conclusion.
    """
    if not isinstance(data, dict):
        return []
    meta = data.get("metadata")
    is_vu = bool(meta.get("is_vu")) if isinstance(meta, dict) else False
    previous = _previous_download(data, is_vu)
    newest = _newest_data(data, is_vu)
    if previous is None or newest is None or newest <= previous:
        return []
    limit, what, point = ((VU_MAX_DAYS, "vehicle unit", "(a)") if is_vu
                          else (CARD_MAX_DAYS, "driver card", "(b)"))
    calendar_days = (newest - previous).days
    if calendar_days <= limit:
        return []                       # activity days can never exceed calendar days
    recorded = _all_dates(data)
    if not recorded or min(recorded) > previous.date():
        return [
            f"The data in this file run to {newest:%Y-%m-%d}, {calendar_days} calendar days after the "
            f"previous download recorded in it ({previous:%Y-%m-%d}). Regulation (EU) No 581/2010 "
            f"counts only days with a recorded activity (recital 3; maximum {limit} for a {what}, "
            f"art. 1(3){point}), and this file does not reach back to that download, so those days "
            f"cannot be counted here. No conclusion is drawn."]
    active = sorted(d for d in _activity_dates(data) if previous.date() < d <= newest.date())
    if len(active) <= limit:
        return []
    return [
        f"{len(active)} days with a recorded activity lie between the previous download recorded in "
        f"this file ({previous:%Y-%m-%d}) and the end of its data ({newest:%Y-%m-%d}). The maximum for "
        f"a {what} is {limit} days with a recorded activity (Regulation (EU) No 581/2010, art. 1(3){point} "
        f"and recital 3). This is measured on the recorded data, not on the actual download dates: "
        f"check the company's download records."]


def legal_notice_rows(data) -> list[tuple[str, str]]:
    """``(label, text)`` rows every export writes: the notice, the limits, any interval note."""
    rows = [(LABEL_NOTICE, LEGAL_NOTICE), (LABEL_LIMITS, DOWNLOAD_LIMITS_NOTE)]
    rows += [(LABEL_INTERVAL, note) for note in download_interval_notes(data)]
    return rows
