"""The figures of the Daily Activities dashboard, without Tk (E03).

:func:`build` walks every day of the file once — the per-day and per-month
totals, the KPI cards, the table rows and their tooltips, the Reg. (EC)
No 561/2006 column — and returns them in a :class:`DailySummary`. It reads the
file and touches no widget, so ``TachoExplorer`` runs it on a worker thread
and only draws the result on the window's thread
(:meth:`app.gui_explorer_dashboard.DashboardMixin._show_daily_summary`):
a long card or vehicle-unit file no longer freezes the window while its
totals are added up.

The code is the one the dashboard ran on the window's thread before, moved
here unchanged.
"""
from dataclasses import dataclass, field
from datetime import timedelta

from app import gui_regulation as reg
from app.gui_data import (
    _attach_day_distance,
    _compute_activity_totals,
    _driver_names_by_date,
    _fmt_duration_minutes,
)
from app.gui_day_detail import _activity_to_iso, _changes_for_slot, _parse_iso
from app.i18n import _
from app.theme import (
    ACTIVITY_AVAILABLE_TEXT,
    ACTIVITY_DRIVE,
    ACTIVITY_REST_TEXT,
    ACTIVITY_WORK_TEXT,
    DANGER,
    TEXT_SECONDARY,
    WARNING,
)
from core.utils.activity_stats import recorded_until_seconds


@dataclass
class DailySummary:
    """What the dashboard draws: header, KPI cards, table and tooltips."""

    is_vu: bool
    date_range: str
    kpis: list
    columns: list
    table_rows: list
    row_tags: list
    tooltips: dict = field(default_factory=dict)
    ev_tooltips: dict = field(default_factory=dict)
    rule_tips: dict = field(default_factory=dict)
    #: ``{id(day): km}`` of a driver card: the day-detail popup shows the
    #: same distance as the table (GUI-DISTANCE-FALLBACK, XG-F9).
    card_day_km: dict = field(default_factory=dict)
    #: Whether the 561 column, cards and panel are shown (P-5).
    analysed: bool = False
    #: Row key -> the 561 results on that row; the results the panel shows
    #: first.
    regulation_rows: dict = field(default_factory=dict)
    regulation_first: list | None = None


def build(activity_list, data, slot_label="Slot 1", report=None,
          show_infractions=True):
    """The dashboard of *activity_list*, or ``None`` when it has no day.

    *slot_label* is the vehicle unit's card slot ("Slot 1" or "Slot 2"),
    *report* the 561 analysis of a driver card with the chosen transport type
    (``None``: not analysed) and *show_infractions* the
    :data:`~app.gui.SHOW_DRIVING_INFRACTIONS` switch.
    """
    valid = [d for d in activity_list if isinstance(d, dict)]
    if not valid:
        return None
    is_vu = (data.get("metadata") or {}).get("is_vu", False)

    # ── Slot filter for VU files ──
    slot_name = "First" if slot_label == "Slot 1" else "Second"

    # Build a filtered view: each day's changes limited to the chosen slot.
    # Changes that carry no slot at all (heuristic G1 VU TREP 02 activities,
    # see core/decoders/vu_g1.py) are kept in every slot view rather than
    # dropped: excluding them zeroed every activity total of the day while
    # the same rows stayed visible in the day tree. No slot is invented for
    # them; they are simply treated as unassigned and still counted.
    if is_vu:
        filtered = []
        for day_data in valid:
            all_changes = day_data.get("changes") or []
            # Keep the selected slot's changes and any change that carries
            # no slot at all (heuristic G1 VU TREP 02, see
            # core/decoders/vu_g1.py): dropping the slot-less ones zeroed
            # every activity total of the day. Handled by the shared helper
            # so the day-detail view filters identically.
            filtered_changes = _changes_for_slot(all_changes, slot_name)
            copy = dict(day_data)
            copy["changes"] = filtered_changes
            filtered.append(copy)
        valid = filtered

    # Per-day driver names from card_iw, filtered by selected slot
    iw_by_date = (_driver_names_by_date(activity_list,
                                        data.get("card_iw_records") or [],
                                        slot_name)
                  if is_vu else {})

    # Global driver names for KPI count
    driver_names = set()
    for names in iw_by_date.values():
        driver_names.update(names)
    slot_idx = 0 if slot_name == "First" else 1
    if not driver_names:
        inserted = data.get("inserted_drivers") or []
        if slot_idx < len(inserted):
            d = inserted[slot_idx]
            name = f"{d.get('firstname','')} {d.get('surname','')}".strip()
            if name and name != "N/A N/A":
                driver_names.add(name)
        else:
            for d in inserted:
                name = f"{d.get('firstname','')} {d.get('surname','')}".strip()
                if name and name != "N/A N/A":
                    driver_names.add(name)
    if not driver_names:
        drv = data.get("driver") or {}
        name = f"{drv.get('firstname','')} {drv.get('surname','')}".strip()
        if name and name != "N/A N/A":
            driver_names.add(name)
    if not driver_names:
        card_recs = data.get("card_records") or []
        if is_vu and slot_idx < len(card_recs):
            cn = card_recs[slot_idx].get("card_number", "") if isinstance(card_recs[slot_idx], dict) else ""
            if cn:
                driver_names.add(cn)
        else:
            for cr in card_recs[:2]:
                cn = cr.get("card_number", "") if isinstance(cr, dict) else ""
                if cn:
                    driver_names.add(cn)

    # Vehicle info for card files
    card_vehicle_plate = ""
    card_vehicle_tip = ""
    if not is_vu:
        veh = data.get("vehicle") or {}
        plate = (veh.get("plate") or "").strip()
        nation = (veh.get("registration_nation") or "").strip()
        vin = (veh.get("vin") or "").strip()
        if plate and plate != "N/A":
            card_vehicle_plate = plate
            parts = [f"{nation} {plate}" if nation else plate]
            if vin and vin != "N/A":
                parts.append(f"VIN {vin}")
            card_vehicle_tip = "  ·  ".join(parts)
    n_veh = 1 if card_vehicle_plate else 0

    # Per-day events for warning indicator and tooltips
    event_dates = set()
    events_by_date = {}  # iso_date -> [list of descriptions]
    for ev in (data.get("events") or []):
        if not isinstance(ev, dict):
            continue
        begin_ts = ev.get("begin") or ev.get("begin_time") or ""
        dt = _parse_iso(begin_ts)
        if not dt:
            continue
        iso = dt.date().isoformat()
        event_dates.add(iso)
        desc = ev.get("description", _("Unknown event"))
        time_str = dt.strftime("%H:%M")
        events_by_date.setdefault(iso, []).append(f"{time_str}  {desc}")

    # Per-day vehicles from vehicle_sessions (driver cards)
    veh_by_date = {}
    if not is_vu:
        for sess in (data.get("vehicle_sessions") or []):
            if not isinstance(sess, dict):
                continue
            plate = (sess.get("vehicle_plate") or "").strip()
            if not plate:
                continue
            start_dt = _parse_iso(sess.get("start"))
            end_dt = _parse_iso(sess.get("end"))
            if start_dt:
                veh_by_date.setdefault(start_dt.date().isoformat(), set()).add(plate)
            if end_dt:
                veh_by_date.setdefault(end_dt.date().isoformat(), set()).add(plate)
        # Fill gaps: a session spans from start date to end date
        for sess in (data.get("vehicle_sessions") or []):
            if not isinstance(sess, dict):
                continue
            plate = (sess.get("vehicle_plate") or "").strip()
            if not plate:
                continue
            start_dt = _parse_iso(sess.get("start"))
            end_dt = _parse_iso(sess.get("end"))
            if start_dt and end_dt and start_dt.date() != end_dt.date():
                current = start_dt.date() + timedelta(days=1)
                while current <= end_dt.date():
                    veh_by_date.setdefault(current.isoformat(), set()).add(plate)
                    current += timedelta(days=1)

    # Monthly grouping
    MONTH_NAMES = {1: _("Jan"), 2: _("Feb"), 3: _("Mar"), 4: _("Apr"),
                   5: _("May"), 6: _("Jun"), 7: _("Jul"), 8: _("Aug"),
                   9: _("Sep"), 10: _("Oct"), 11: _("Nov"), 12: _("Dec")}

    sort_key = lambda d: _activity_to_iso(str(d.get("date", "")))
    sorted_asc = sorted(valid, key=sort_key)

    # Daily km (chronological). The tree has already stored the same figure
    # on every day ("_day_km"): a VU day's distance is the delta of its
    # midnight odometer readings, while a driver-card day carries the
    # kilometres driven that day itself.
    card_day_km = {}
    if not is_vu:
        card_day_km = _attach_day_distance(sorted_asc, is_vu)

    months = {}
    for day_data in sorted_asc:
        date_str = str(day_data.get("date", ""))
        try:
            day, month, year = date_str.split("/")
            month_key = f"{year}-{int(month):02d}"
        except ValueError:
            month_key = "unknown"
        months.setdefault(month_key, []).append(day_data)

    totals_global = {"DRIVE": 0, "WORK": 0, "REST": 0, "AVAILABLE": 0}
    max_drive = 0
    # The Regulation (EC) No 561/2006 results of a driver card (P-5), from
    # the analysis of the CLI and the exports (app.gui_regulation), each on
    # the row of the last day of its period: ``{ISO day: [results]}``.
    # ``None`` — no column, no cards, no panel — for a vehicle unit, a file
    # without dated activity, or with :data:`SHOW_DRIVING_INFRACTIONS` off.
    regulation = None
    if show_infractions and not is_vu:
        if reg.is_analysed(report):
            regulation = reg.place(
                report.get("findings") or [],
                {reg.row_day(day.get("date", "")) for day in sorted_asc},
                reg.file_days(data))
    # Row key -> the results on that row (the panel explains them), and
    # the results of the first such row, which the panel shows at first.
    regulation_rows = {}
    regulation_first = None
    table_rows = []
    row_tags = []
    tooltips = {}
    ev_tooltips = {}
    # Drive-cell tooltips: nothing fills them since the driving-time
    # results moved to their own column (P-5); kept for the handler.
    rule_tips = {}
    row_idx = 0

    for month_key in reversed(list(months.keys())):
        m_days = months[month_key]
        m_tot = {"DRIVE": 0, "WORK": 0, "REST": 0, "AVAILABLE": 0, "KM": 0,
                 "drivers": set()}
        m_found = []
        try:
            y, m = month_key.split("-")
            m_label = f"\u25b8 {MONTH_NAMES.get(int(m), m)} {y}"
        except ValueError:
            m_label = month_key

        for day_data in reversed(m_days):
            date_str = str(day_data.get("date", day_data.get("timestamp", "?")))
            changes = day_data.get("changes") or []
            if is_vu:
                day_km = day_data.get("_day_km", 0) or 0
                odo = day_data.get("odometer_km", 0) or 0
            else:
                day_km = card_day_km.get(id(day_data), 0)
                odo = 0
            day_cut = recorded_until_seconds(day_data)
            day_tots = _compute_activity_totals(changes, day_cut,
                                                one_driver=not is_vu)
            for act in totals_global:
                totals_global[act] += day_tots[act]
            for act in m_tot:
                if act in day_tots:
                    m_tot[act] += day_tots[act]
            m_tot["KM"] += day_km
            if day_tots["DRIVE"] > max_drive:
                max_drive = day_tots["DRIVE"]
            iso_date = _activity_to_iso(date_str)
            drivers = iw_by_date.get(iso_date, set())
            if not drivers and not is_vu:
                drivers = driver_names
            m_tot["drivers"].update(drivers)
            names = ", ".join(sorted(drivers))
            n_drv = len(drivers) if drivers else 0

            km_str = f"{day_km:,}".replace(",", " ") if day_km else ""
            # A table cell cannot hold an image (this is a headings-only
            # Treeview), so the event marker is ASCII: "!" for a day with
            # an event. The 561 results have a column of their own, in
            # words (P-5).
            ev_str = "!" if iso_date in event_dates else ""
            drive_str = _fmt_duration_minutes(day_tots["DRIVE"])
            found = (regulation.get(reg.row_day(date_str)) or []
                     if regulation is not None else [])
            if is_vu:
                odo_str = f"{odo:,}".replace(",", " ") if odo else ""
                table_rows.append([
                    date_str, f"{n_drv}\u2002\u25be", ev_str, km_str, odo_str,
                    drive_str,
                    _fmt_duration_minutes(day_tots["WORK"]),
                    _fmt_duration_minutes(day_tots["REST"]),
                    _fmt_duration_minutes(day_tots["AVAILABLE"]),
                ])
            else:
                day_vehicles = veh_by_date.get(iso_date, set())
                n_day_veh = len(day_vehicles) or n_veh
                table_rows.append([
                    date_str, f"{n_day_veh}\u2002\u25be", ev_str, km_str,
                    drive_str,
                    _fmt_duration_minutes(day_tots["WORK"]),
                    _fmt_duration_minutes(day_tots["REST"]),
                    _fmt_duration_minutes(day_tots["AVAILABLE"]),
                ])
                if regulation is not None:
                    table_rows[-1].append(reg.cell_text(found))
            if found:
                infringement = found[0].get("status") == reg.INFRINGEMENT
                row_tags.append("flagged" if infringement else "tocheck")
                regulation_rows[row_idx] = found
                m_found.extend(found)
                if regulation_first is None:
                    regulation_first = found
            else:
                row_tags.append(None)
            if is_vu and names:
                tooltips[row_idx] = names
            elif not is_vu and card_vehicle_tip:
                tooltips[row_idx] = card_vehicle_tip
            if iso_date in event_dates:
                ev_list = events_by_date.get(iso_date, [])
                ev_text = "\n".join(ev_list)
                # No info icon in the set: a tooltip is plain text
                # anyway, and "Double-click for full details" needs no
                # decoration to be understood.
                ev_text += "\n\n" + _("Double-click for full details")
                ev_tooltips[row_idx] = ev_text
            row_idx += 1

        # Monthly total row
        km_month = f"{m_tot['KM']:,}".replace(",", " ") if m_tot["KM"] else ""
        if is_vu:
            table_rows.append([
                m_label, str(len(m_tot["drivers"])), "", km_month, "",
                _fmt_duration_minutes(m_tot["DRIVE"]),
                _fmt_duration_minutes(m_tot["WORK"]),
                _fmt_duration_minutes(m_tot["REST"]),
                _fmt_duration_minutes(m_tot["AVAILABLE"]),
            ])
        else:
            m_veh = len({p for day in m_days
                          for p in veh_by_date.get(
                              _activity_to_iso(str(day.get("date", ""))), set())})
            m_n_veh = m_veh or n_veh
            table_rows.append([
                m_label, str(m_n_veh) if m_n_veh else "", "", km_month,
                _fmt_duration_minutes(m_tot["DRIVE"]),
                _fmt_duration_minutes(m_tot["WORK"]),
                _fmt_duration_minutes(m_tot["REST"]),
                _fmt_duration_minutes(m_tot["AVAILABLE"]),
            ])
            if regulation is not None:
                table_rows[-1].append(reg.count_text(m_found))
        row_tags.append("total")
        row_idx += 1

        num_cols = 9 if is_vu else (9 if regulation is not None else 8)
        table_rows.append([""] * num_cols)
        row_tags.append("separator")
        row_idx += 1

    # Remove trailing separator
    if table_rows and row_tags and row_tags[-1] == "separator":
        table_rows.pop()
        row_tags.pop()

    day_count = len(sorted_asc)
    avg_drive = totals_global["DRIVE"] // day_count if day_count else 0
    driver_count = len(driver_names)

    date_range = _("{first}  \u2192  {last}  \u00b7  {days} days").format(
        first=sorted_asc[0].get("date", "?"),
        last=sorted_asc[-1].get("date", "?"), days=day_count)

    kpis = [
        (_("Drive"), _fmt_duration_minutes(totals_global["DRIVE"]), ACTIVITY_DRIVE),
        # KPI values are text: the *_TEXT twins of the bar fills, which
        # clear WCAG AA where the fills (1.9–3.2:1) do not.
        (_("Work"), _fmt_duration_minutes(totals_global["WORK"]), ACTIVITY_WORK_TEXT),
        (_("Rest"), _fmt_duration_minutes(totals_global["REST"]), ACTIVITY_REST_TEXT),
        (_("Available"), _fmt_duration_minutes(totals_global["AVAILABLE"]),
         ACTIVITY_AVAILABLE_TEXT),
        (_("Days"), str(day_count), TEXT_SECONDARY),
        (_("Avg Drive / day"), _fmt_duration_minutes(avg_drive), ACTIVITY_DRIVE),
        (_("Max Drive / day"), _fmt_duration_minutes(max_drive), ACTIVITY_DRIVE),
    ]
    if regulation is not None:
        # The two 561 cards (P5-6, P5-7): the results this table shows.
        infringements, to_check = reg.counts(
            [f for found in regulation.values() for f in found])
        caption_infringements, caption_to_check = reg.card_titles()
        kpis.append((caption_infringements, str(infringements),
                     DANGER if infringements else TEXT_SECONDARY))
        kpis.append((caption_to_check, str(to_check),
                     WARNING if to_check else TEXT_SECONDARY))
    if is_vu:
        kpis.append((_("Drivers"), str(driver_count), TEXT_SECONDARY))
    else:
        all_vehicles = set()
        for plates in veh_by_date.values():
            all_vehicles.update(plates)
        kpis.append((_("Vehicles"), str(len(all_vehicles) or n_veh), TEXT_SECONDARY))

    if is_vu:
        columns = [_("Date"), _("# Drivers"), _("Ev"), _("Km"), _("Odometer"),
                   _("Drive"), _("Work"), _("Rest"), _("Available")]
    else:
        columns = [_("Date"), _("# Vehicles"), _("Ev"), _("Km"),
                   _("Drive"), _("Work"), _("Rest"), _("Available")]
        if regulation is not None:
            columns.append(reg.column_title())

    return DailySummary(
        is_vu=is_vu, date_range=date_range, kpis=kpis, columns=columns,
        table_rows=table_rows, row_tags=row_tags, tooltips=tooltips,
        ev_tooltips=ev_tooltips, rule_tips=rule_tips, card_day_km=card_day_km,
        analysed=regulation is not None, regulation_rows=regulation_rows,
        regulation_first=regulation_first)
