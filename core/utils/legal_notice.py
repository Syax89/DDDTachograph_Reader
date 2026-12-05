"""Legal notice and download-interval notes for the reports (PDF, Excel, CSV).

The reports are read by people who may take them for an official document.
Every export therefore states that the program is not official control
software and that the report has no legal value, and recalls the legal limits
on downloading:

* Regulation (EU) No 581/2010, art. 1(3): the relevant data are downloaded at
  most every 90 days from the vehicle unit and every 28 days from the driver
  card; art. 1(4): in such a way that no data is lost.
* Regulation (EU) No 165/2014, art. 36(1)-(2), as amended by Regulation (EU)
  2020/1054 (art. 2(12), applicable from 31 December 2024): at a roadside check
  a driver must be able to produce the driver card and the manual records and
  printouts (or record sheets) for the current day and the preceding 56 days.

:func:`download_interval_notes` compares the newest time the file records with
the previous download the file itself recorded (EF Card_Download on a card,
VuDownloadActivityData on a vehicle unit; both hold the download *before* this
one, see ``TachoParser._signature_timestamp``). A note is written only when
that interval exceeds the legal maximum; it is a hint to look closer, not a
finding: the interval is measured on the data, not on the actual download dates.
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
    "Data must be downloaded at least every 28 days from a driver card and every 90 days from a "
    "vehicle unit, so that no data is lost (Regulation (EU) No 581/2010, art. 1). At a roadside "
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


def download_interval_notes(data) -> list[str]:
    """Notes for a download whose data reach further past the previous download than allowed."""
    if not isinstance(data, dict):
        return []
    meta = data.get("metadata")
    is_vu = bool(meta.get("is_vu")) if isinstance(meta, dict) else False
    previous = _previous_download(data, is_vu)
    newest = _newest_data(data, is_vu)
    if previous is None or newest is None or newest <= previous:
        return []
    days = (newest - previous).days
    limit, what, point = ((VU_MAX_DAYS, "vehicle unit", "(a)") if is_vu
                          else (CARD_MAX_DAYS, "driver card", "(b)"))
    if days <= limit:
        return []
    return [
        f"The data in this file run to {newest:%Y-%m-%d}, {days} days after the previous download "
        f"recorded in it ({previous:%Y-%m-%d}). The maximum for a {what} is {limit} days "
        f"(Regulation (EU) No 581/2010, art. 1(3){point}). This is measured on the recorded data, "
        f"not on the actual download dates: check the company's download records."]


def legal_notice_rows(data) -> list[tuple[str, str]]:
    """``(label, text)`` rows every export writes: the notice, the limits, any interval note."""
    rows = [(LABEL_NOTICE, LEGAL_NOTICE), (LABEL_LIMITS, DOWNLOAD_LIMITS_NOTE)]
    rows += [(LABEL_INTERVAL, note) for note in download_interval_notes(data)]
    return rows
