"""``TachoExplorer`` — right-hand views: tables, charts and the daily/speed dashboards.

Methods moved unchanged out of ``app/gui.py``; ``TachoExplorer`` inherits them
from :class:`DashboardMixin`. Names the test-suite replaces on ``app.gui`` are read
through ``_live`` (see ``app.gui_base._LiveGuiNames``).
"""
import queue
import threading

from app.gui_base import (  # noqa: F401
    ACCENT,
    ACTIVE_BG,
    ACTIVITY_AVAILABLE,
    ACTIVITY_DRIVE,
    ACTIVITY_REST,
    ACTIVITY_WORK,
    DANGER,
    DANGER_BAND,
    DANGER_STRONG,
    DASHBOARD_TOOLTIP_BG,
    FONT_BODY,
    FONT_HEADING,
    FONT_SMALL,
    HEADER_BG,
    SLATE,
    SURFACE,
    SURFACE_SUNKEN,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    TOGGLE_BG,
    WARNING,
    WARNING_BAND,
    _,
    _activity_to_iso,
    _attach_day_distance,
    _changes_for_slot,
    _compute_activity_totals,
    _driver_names_by_date,
    _flush,
    _fmt_duration_minutes,
    _fmt_seconds_duration,
    _kpi_card,
    _live,
    _log,
    _parse_iso,
    _px,
    datetime,
    recorded_until_seconds,
    timedelta,
    timezone,
    tk,
    ttk,
)
from app import gui_daily_summary
from app import gui_regulation as reg
from app.gui_keys import make_keyboard_button
from app.gui_notice import DETAILED_SPEED, SPEED_DAY, note_shown
from app.gui_speed_chart import compact_kpi_card, threshold_tip


#: Below this table height (px, before scaling) the KPI cards go compact.
COMPACT_KPI_BELOW = 600
#: The width (px, before scaling) a compact KPI card is laid out at.
COMPACT_KPI_WIDTH = 260


class DashboardMixin:
    """Right-hand views: tables, charts and the daily/speed dashboards."""

    def _show_dashboard(self, title, date_range, kpis, columns, rows,
                        row_tags=None, tooltips=None, ev_tooltips=None,
                        rule_tips=None, heading_tips=None):
        """Render a summary dashboard with KPI cards and sortable table.

        ``tooltips`` (driver/vehicle column), ``ev_tooltips`` (Ev column) and
        ``rule_tips`` (Drive column, the driving-time-rule explanation) are all
        keyed by *row key*, not by display position: the table is sortable and
        filterable, and a positional key handed the tooltip of the day that
        happened to sit at that index after the reorder. ``rule_tips`` is empty
        while :data:`SHOW_DRIVING_INFRACTIONS` is off. ``heading_tips`` maps a
        column title to the tip its heading shows on hover; a KPI given as
        ``(label, value, colour, tip)`` shows *tip* on hover and keyboard
        focus.
        """
        self._cleanup_dashboard()
        self._hide_empty_state()
        self.speed_chart.pack_forget()
        self.activity_chart.pack_forget()
        if not self.table.winfo_manager():
            self.table.pack(fill=tk.BOTH, expand=True)

        if self.table._fit_after_id is not None:
            self.table.tv.after_cancel(self.table._fit_after_id)
            self.table._fit_after_id = None
        if self.table._filter_after_id is not None:
            self.table.tv.after_cancel(self.table._filter_after_id)
            self.table._filter_after_id = None

        self.table.title_lbl.config(text=title)
        self.table.count_lbl.config(text=date_range)
        self.table.filter_var.set("")
        self.table._cols = list(columns)
        self.table._sort_state = {}
        self.table._fitted = False
        self.table._summary_mode = False
        self.table.tv["show"] = "headings"

        self.table.filt_bar.pack_forget()

        kpi_frame = tk.Frame(self.table, bg=SURFACE_SUNKEN)
        kpi_frame.pack(fill=tk.X, padx=8, pady=(4, 12), before=self.table.tv.master)
        self._kpi_frame = kpi_frame

        cards = []
        for label, value, accent, *tip in kpis:
            card, _caption, _value = _kpi_card(kpi_frame, label, value, accent,
                                               *tip)
            cards.append(card)
        kpi_frame.kpi_cards = cards
        kpi_frame.kpi_layout = None
        self._layout_dashboard_kpis()
        kpi_frame.bind("<Configure>", lambda _e: self._layout_dashboard_kpis(), add="+")
        if not getattr(self.table, "kpi_layout_bound", False):
            # Bound once for the table's life (unbinding one handler would drop
            # the table's own <Configure> handler on Python < 3.13); without a
            # KPI frame it does nothing.
            self.table.kpi_layout_bound = True
            self.table.bind("<Configure>", lambda _e: self._layout_dashboard_kpis(),
                            add="+")

        self.table.tv["columns"] = self.table._cols
        for c in self.table._cols:
            # Text columns read from the left: the Date and the 561 results.
            anchor = tk.W if c in (_("Date"), reg.column_title()) else tk.CENTER
            self.table.tv.heading(c, text=str(c), anchor=anchor,
                                  command=lambda col=c: self.table._sort_by(col))
            min_w = max(len(str(c)) * _px(9) + _px(20), _px(60))
            self.table.tv.column(c, minwidth=min_w, anchor=anchor, stretch=True)

        self.table.tv.tag_configure("total",
                                    font=FONT_HEADING,
                                    foreground=ACCENT,
                                    background=HEADER_BG)
        self.table.tv.tag_configure("separator", background=SURFACE_SUNKEN)
        # A day with a Reg. (EC) 561/2006 result (P-5): an infringement, or a
        # result to be checked. ttk.Treeview can only style a whole row, so
        # the result tints the row; the "Reg. 561/2006 + 165/2014" cell says it in words,
        # so the day is recognisable without relying on colour. Neither tag is
        # configured while :data:`SHOW_DRIVING_INFRACTIONS` is off, so a tint
        # cannot reappear on a stale row either.
        if _live.SHOW_DRIVING_INFRACTIONS:
            self.table.tv.tag_configure("flagged", background=DANGER_BAND)
            self.table.tv.tag_configure("tocheck", background=WARNING_BAND)

        # Render with row tags. The rows carry their tag and a stable key from
        # here on, so a header click or a filter change cannot drop the tint of
        # a flagged day, the month-total emphasis, or a row's tooltip.
        self.table.set_rows(rows, tags=row_tags,
                            keys=list(range(len(rows))))
        date_column = _("Date")
        if date_column in self.table._cols:
            # The day names the row: a narrow window scrolls the table
            # sideways instead of squeezing the date to "12/05/2(".
            self.table.tv.column(date_column,
                                 minwidth=self.table._content_width(date_column))

        # Tooltips for # Drivers / # Vehicles column
        self._dashboard_tooltips = tooltips or {}
        self._dashboard_drv_col = -1
        for name in (_("# Drivers"), _("# Vehicles")):
            if name in columns:
                self._dashboard_drv_col = columns.index(name)
                break
        # Tooltips for Ev column
        ev_column = _("Ev")
        self._dashboard_ev_col = columns.index(ev_column) if ev_column in columns else -1
        self._dashboard_ev_tips = ev_tooltips or {}
        # Tooltips for the Drive column: the violation marker sits in that cell, so the
        # explanation of what it means has to be reachable there and not only
        # on the driver/vehicle cell. With :data:`SHOW_DRIVING_INFRACTIONS` off
        # there is no marker and ``rule_tips`` is empty, so the handler below
        # shows nothing for that column.
        drive_column = _("Drive")
        self._dashboard_drive_col = (columns.index(drive_column)
                                     if drive_column in columns else -1)
        self._dashboard_rule_tips = rule_tips or {}
        self._dashboard_heading_tips = {columns.index(name): tip
                                        for name, tip in (heading_tips or {}).items()
                                        if name in columns}
        self._dashboard_motion_bind = self.table.tv.bind(
            "<Motion>", self._on_dashboard_motion, add="+")
        self._tooltip_lbl = tk.Label(self.table.tv, text="", bg=DASHBOARD_TOOLTIP_BG,
                                     relief=tk.SOLID, borderwidth=1, font=FONT_SMALL,
                                     fg=TEXT_SECONDARY, padx=6, pady=2)

        self.table.tv.update_idletasks()
        self.table._fit_columns()
        _flush(self.table.tv)
        self.table._sync_xscroll()
        if self.table._fit_after_id is not None:
            self.table.tv.after_cancel(self.table._fit_after_id)
            self.table._fit_after_id = None

    def _layout_dashboard_kpis(self):
        """Grid the KPI cards for the room the table has.

        Four cards a row; five when there are more than eight (a driver card
        with its two result cards), so they take two rows, not three.
        On a short window (the table under :data:`COMPACT_KPI_BELOW` px) the
        cards go compact (:func:`compact_kpi_card`), as many a row as fit at
        :data:`COMPACT_KPI_WIDTH` px, and the Reg. 561/2006 panel keeps two
        lines and scrolls: the table keeps rows to show.
        """
        kpi_frame = getattr(self, "_kpi_frame", None)
        if kpi_frame is None or not kpi_frame.winfo_exists():
            return
        cards = kpi_frame.kpi_cards
        if not cards:
            return
        compact = 1 < self.table.winfo_height() < _px(COMPACT_KPI_BELOW)
        if self.__dict__.get("_dashboard_compact") != compact:
            self._dashboard_compact = compact
            fit = getattr(self, "_fit_regulation_panel", None)
            if fit is not None:
                fit()
        if compact:
            width = kpi_frame.winfo_width()
            num_cols = max(1, min(len(cards), width // _px(COMPACT_KPI_WIDTH)))
        else:
            num_cols = min(len(cards), 5 if len(cards) > 8 else 4)
        layout = (compact, num_cols)
        if kpi_frame.kpi_layout == layout:
            return
        old_cols = kpi_frame.kpi_layout[1] if kpi_frame.kpi_layout else 0
        kpi_frame.kpi_layout = layout
        padx, pady = (2, 1) if compact else (5, 5)
        kpi_frame.pack_configure(pady=(2, 4) if compact else (4, 12))
        for i, card in enumerate(cards):
            compact_kpi_card(card, compact)
            card.grid(row=i // num_cols, column=i % num_cols, padx=padx, pady=pady,
                      sticky="nsew")
        for c in range(max(old_cols, num_cols)):
            kpi_frame.columnconfigure(c, weight=1 if c < num_cols else 0,
                                      uniform="kpi" if c < num_cols else "")
        rows = (len(cards) + num_cols - 1) // num_cols
        for r in range(len(cards)):
            kpi_frame.rowconfigure(r, weight=1 if r < rows else 0)

    def _on_dashboard_double_click(self, event):
        is_vu = getattr(self, "_dashboard_is_vu", False)
        row_id = self.table.tv.identify_row(event.y)
        if not row_id:
            return
        values = self.table.tv.item(row_id, "values")
        if not values:
            return
        date_str = values[0]
        activity_list = getattr(self, "_dashboard_activity_list", [])
        data = getattr(self, "_dashboard_data", {}) or {}
        day_data = None
        for d in activity_list:
            if isinstance(d, dict) and d.get("date", d.get("timestamp", "")) == date_str:
                day_data = d
                break
        if not day_data:
            return
        # GUI-DASHBOARD-SLOT2-POPUP (G-F2/H-F4): hand the popup the day's FULL
        # change set. The dashboard is a per-slot view, but the popup re-splits
        # by slot itself (via _changes_for_slot) and opens on the dashboard's
        # slot; filtering here to that slot stripped the popup's other slot and
        # made it show "No data for this day.". The unfiltered set still carries
        # the slot-less heuristic changes, so a slot-less day is not empty
        # either.
        changes = day_data.get("changes") or []
        # GUI-DISTANCE-FALLBACK (XG-F9): the day-detail popup must show the
        # day's distance, not the absolute odometer. For a VU the day distance
        # is precomputed in "_day_km"; for a card file reuse the odometer-delta
        # the dashboard computes for the very same day (stored by
        # _show_daily_summary) rather than falling back to "odometer_km", which
        # is the absolute reading and produced a huge, misleading "Distance".
        if is_vu:
            day_km = day_data.get("_day_km", 0) or 0
        else:
            # __dict__ lookup (not getattr): on a Tk widget a missing attribute
            # falls through to tkinter.Misc.__getattr__. The mapping is always
            # set by _show_daily_summary before the dashboard is clickable, so a
            # missing entry simply means "no known distance" -> 0, never the
            # absolute odometer.
            day_km = (self.__dict__.get("_dashboard_card_day_km") or {}).get(
                id(day_data), 0)
        changes_count = day_data.get("changes_count") or len(changes)

        drv = data.get("driver") or {}
        driver_name = f"{drv.get('firstname','')} {drv.get('surname','')}".strip()
        if not driver_name or driver_name == "N/A N/A":
            driver_name = drv.get("card_number", "") or ""

        # Build slot_schedule/markers/vehicles for the day
        iso_date = _activity_to_iso(date_str)
        vehicles = []
        for sess in (data.get("vehicle_sessions") or []):
            if not isinstance(sess, dict):
                continue
            # GUI-VEHICLES-PER-DAY (H-F9): the dashboard's "# Vehicles" column
            # fills every day a session spans (start -> end), but the day detail
            # only took sessions ANCHORED on the day (start, else end). A session
            # running 01/05 -> 03/05 was counted on 02 and 03 by the dashboard
            # yet the detail for those days listed no vehicle. Include a session
            # when the day falls inside [start, end] (whichever bounds exist) so
            # the two views agree.
            sd = _parse_iso(sess.get("start"))
            ed = _parse_iso(sess.get("end"))
            if sd is None and ed is None:
                continue
            start_iso = (sd or ed).date().isoformat()
            end_iso = (ed or sd).date().isoformat()
            if iso_date and start_iso <= iso_date <= end_iso:
                vehicles.append(sess)

        # Build markers and schedule from card_iw_records
        markers = []
        slot_schedule = {}
        for rec in (data.get("card_iw_records") or []):
            if not isinstance(rec, dict):
                continue
            ins_ts = rec.get("insertion_time", "")
            ins_dt = _parse_iso(ins_ts)
            if not ins_dt or ins_dt.date().isoformat() != iso_date:
                continue
            sec_of_day = ins_dt.hour * 3600 + ins_dt.minute * 60 + ins_dt.second
            # GUI-NAME-ORDER (H-F8): the popup markers/schedule must show
            # "First names Surname" like every other view, not the reversed
            # "Surname First names".
            name = f"{rec.get('holder_first_names','')} {rec.get('holder_surname','')}".strip()
            if not name or name == "N/A N/A":
                # GUI-DISTANCE-FALLBACK (XG-F9): the UI is English; the
                # previous hard-coded Italian "Sconosciuto" was the only
                # untranslated string in app/.
                name = rec.get("card_number", "") or "Unknown"
            slot = rec.get("card_slot", 0)
            slot_label = "Slot 1" if not slot else "Slot 2"
            markers.append((sec_of_day, slot_label, name, True))

            # Build schedule: start/end times for display
            wit_ts = rec.get("withdrawal_time", "")
            if not wit_ts:
                continue
            wit_dt = _parse_iso(wit_ts)
            end_hhmm = wit_dt.strftime("%H:%M") if wit_dt else None
            start_hhmm = ins_dt.strftime("%H:%M")
            slot_schedule.setdefault(slot_label, []).append((start_hhmm, end_hhmm, name))

        # Build oos_events
        oos_events = []
        for sc in (data.get("specific_conditions") or []):
            if not isinstance(sc, dict):
                continue
            ts = sc.get("timestamp", "")
            try:
                sc_dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                if sc_dt.date().isoformat() != iso_date:
                    continue
                sec_of_day = sc_dt.hour * 3600 + sc_dt.minute * 60 + sc_dt.second
                cond = sc.get("condition", "")
                oos_events.append((sec_of_day, cond, sc_dt.astimezone(timezone.utc)))
            except (ValueError, AttributeError):
                continue

        day_vehicles = self._day_vehicles_info(vehicles)

        initial_slot = 2 if (is_vu and getattr(
            self, "_vu_slot_filter", "Slot 1") == "Slot 2") else 1
        _live.DayDetailWindow(self, date_str, changes, day_km, changes_count,
                        driver_name, slot_schedule, markers, oos_events,
                        day_vehicles, data, is_vu=is_vu, initial_slot=initial_slot,
                        recorded_until=recorded_until_seconds(day_data))

    def _on_dashboard_motion(self, event):
        drv_col = getattr(self, "_dashboard_drv_col", -1)
        ev_col = getattr(self, "_dashboard_ev_col", -1)
        drive_col = getattr(self, "_dashboard_drive_col", -1)
        heading_tips = getattr(self, "_dashboard_heading_tips", {}) or {}
        if drv_col < 0 and ev_col < 0 and drive_col < 0 and not heading_tips:
            return
        # The label is owned by the current dashboard and destroyed when that
        # view goes away (see _cleanup_dashboard): a motion event delivered
        # after the switch has nothing to show and must not raise.
        tooltip_lbl = getattr(self, "_tooltip_lbl", None)
        if tooltip_lbl is None:
            return
        row_id = self.table.tv.identify_row(event.y)
        col_id = self.table.tv.identify_column(event.x)
        col_idx = int(col_id.replace("#", "")) - 1 if col_id else -1
        if self.table.tv.identify_region(event.x, event.y) == "heading":
            # A heading that names a threshold says what the threshold is.
            tip = heading_tips.get(col_idx, "")
            if tip:
                tooltip_lbl.config(text=tip, justify=tk.LEFT, wraplength=380)
                tooltip_lbl.place(x=event.x + 16, y=event.y + 16)
            else:
                tooltip_lbl.place_forget()
            return
        if not row_id or col_idx not in (drv_col, ev_col, drive_col):
            tooltip_lbl.place_forget()
            return
        # Look the row up by its stable key, never by its display position: the
        # table is sortable and filterable, so position i after a header click
        # is a different day than position i when the tooltips were built.
        key = self.table.row_key(row_id)
        if col_idx == drv_col:
            tip = self._dashboard_tooltips.get(key, "")
        elif col_idx == ev_col:
            ev_tips = getattr(self, "_dashboard_ev_tips", {}) or {}
            tip = ev_tips.get(key, "")
        else:
            rule_tips = getattr(self, "_dashboard_rule_tips", {}) or {}
            tip = rule_tips.get(key, "")
        if tip:
            tooltip_lbl.config(text=tip, justify=tk.LEFT, wraplength=380)
            tooltip_lbl.place(x=event.x + 16, y=event.y + 16)
        else:
            tooltip_lbl.place_forget()

    def _cleanup_dashboard(self):
        """Drop what only the previous view (dashboard or summary) needed."""
        if getattr(self, "_kpi_frame", None) is not None:
            self._kpi_frame.destroy()
            self._kpi_frame = None
        if getattr(self, "_slot_toggle_frame", None) is not None:
            self._slot_toggle_frame.destroy()
            self._slot_toggle_frame = None
        # Destroy the row tooltip, do not just hide it: the label is a child of
        # the treeview, so a dashboard visited n times used to leave n labels
        # behind (the summary panel's own label is destroyed the same way, see
        # _cleanup_summary_tooltip).
        tooltip_lbl = getattr(self, "_tooltip_lbl", None)
        if tooltip_lbl is not None:
            try:
                tooltip_lbl.destroy()
            except tk.TclError:      # widget already destroyed
                pass
            self._tooltip_lbl = None
        bind_id = getattr(self, "_dashboard_motion_bind", None)
        if bind_id is not None:
            try:
                self.table.tv.unbind("<Motion>", bind_id)
            except Exception:
                pass
            self._dashboard_motion_bind = None
        # The day-detail handler is bound by _show_daily_summary and used to
        # outlive the dashboard: it stayed armed on every later table, closing
        # over the previous dashboard's _dashboard_data and day list, so a
        # double-click in an ordinary table of another file ran the handler
        # against the file that was open before. Drop it (and the state it
        # reads) with the view that created it.
        if getattr(self, "_dashboard_double_click_bound", False):
            try:
                self.table.tv.unbind("<Double-1>")
            except Exception:
                pass
            self._dashboard_double_click_bound = False
        # A daily-totals computation still running belongs to the view that
        # asked for it: its result is not drawn over the next one (E03).
        self._daily_request = None
        for attribute, empty in (("_dashboard_activity_list", None),
                                 ("_dashboard_data", None),
                                 ("_dashboard_is_vu", None),
                                 ("_dashboard_tooltips", {}),
                                 ("_dashboard_ev_tips", {}),
                                 ("_dashboard_rule_tips", {}),
                                 ("_dashboard_heading_tips", {}),
                                 ("_dashboard_card_day_km", {}),
                                 ("_dashboard_drv_col", -1),
                                 ("_dashboard_ev_col", -1),
                                 ("_dashboard_drive_col", -1)):
            if hasattr(self, attribute):
                setattr(self, attribute, empty)
        # Every view switch comes through here, so the summary panel's own
        # reveal label (and its bindings on the table) is dropped here too.
        self._cleanup_summary_tooltip()
        self._cleanup_regulation_view()
        self._cleanup_working_time_view()
        self._drop_judgment_note()

    def _show_daily_summary(self, activity_list, data, _fast_refresh=False):
        """Dashboard for the 'Daily Activities' parent node.

        The figures (:func:`app.gui_daily_summary.build`) and, when it is not
        there yet, the Reg. 561/2006 analysis for the chosen transport type
        are computed on a worker thread (E03): a long file no longer freezes
        the window while its days are added up. Until they are back the pane
        says "Loading…", or, when this dashboard is already on screen (slot
        toggle, transport type, time zone of the weeks), it stays with its
        controls disabled. A result already computed for this file, slot,
        transport type and time zone is drawn at once.

        When ``_fast_refresh=True``, skips the full layout rebuild and only
        updates table rows and KPI labels in place (used by the slot toggle)."""
        slot_label = getattr(self, "_vu_slot_filter", "Slot 1")
        is_vu = bool((data.get("metadata") or {}).get("is_vu", False))
        show_infractions = bool(_live.SHOW_DRIVING_INFRACTIONS)
        state = (self._regulation_state(data)
                 if show_infractions and not is_vu else None)
        transport = state["transport"] if state is not None else None
        # The time zone of the weeks changes the results too (F05).
        key = (slot_label, transport, state["zone"] if state is not None else None,
               show_infractions)

        cache = self.__dict__.get("_daily_cache")
        if (cache is None or cache["data"] is not data
                or cache["activities"] is not activity_list):
            cache = {"data": data, "activities": activity_list, "summaries": {}}
            self._daily_cache = cache
        if key in cache["summaries"]:
            self._draw_daily_summary(cache["summaries"][key], activity_list,
                                     data, _fast_refresh)
            return

        on_screen = (self.__dict__.get("_dashboard_data") is data
                     and self.__dict__.get("_dashboard_activity_list") is activity_list)
        had_focus = self._daily_control_with_focus()
        if on_screen:
            self._set_daily_controls(False)
            self.table.count_lbl.config(text=_("Loading\u2026"))
        else:
            self._show_empty(_("Daily Activities"), _("Loading\u2026"))
            _fast_refresh = False
        token = object()
        self._daily_request = token
        selection = tuple(self.tree.selection())

        known = state is not None and transport in state["reports"]
        report = state["reports"].get(transport) if known else None
        zone = state["zone"] if state is not None else reg.UTC

        def job():
            found = report if known or state is None else reg.analyse(data, transport, zone)
            return found, gui_daily_summary.build(
                activity_list, data, slot_label, found, show_infractions)

        results = queue.Queue()

        def work():
            try:
                results.put((True, job()))
            except Exception as error:  # drawn as an empty pane, logged
                results.put((False, error))

        threading.Thread(target=work, daemon=True).start()

        def poll():
            if self._destroyed:
                return
            try:
                ok, value = results.get_nowait()
            except queue.Empty:
                self.after(30, poll)
                return
            current = (self.__dict__.get("_daily_request") is token
                       and tuple(self.tree.selection()) == selection)
            if current:
                self._daily_request = None
            if not ok:
                _log.error("Daily totals failed: %s", value)
                if current:
                    self._show_empty(_("Daily Activities"),
                                     _("No activity data available."))
                return
            found, summary = value
            if state is not None and not known:
                state["reports"][transport] = found
            if self.__dict__.get("_daily_cache") is cache:
                cache["summaries"][key] = summary
            if not current:
                return
            self._draw_daily_summary(summary, activity_list, data,
                                     _fast_refresh and on_screen)
            self._restore_daily_focus(had_focus)
        self.after(30, poll)

    def _set_daily_controls(self, enabled):
        """Enable or disable the dashboard's slot toggle and its two menus."""
        toggle = self.__dict__.get("_slot_toggle_button")
        if toggle is not None:
            try:
                toggle.config(state=tk.NORMAL if enabled else tk.DISABLED)
            except tk.TclError:
                pass
        for name in ("_transport_menu", "_week_menu"):
            menu = self.__dict__.get(name)
            if menu is not None:
                try:
                    menu.state(["!disabled"] if enabled else ["disabled"])
                except tk.TclError:
                    pass

    def _daily_control_with_focus(self):
        """The name of the dashboard control that has the focus, or ``None``."""
        try:
            focus = self.focus_get()
        except (KeyError, tk.TclError):
            return None
        for name in ("_transport_menu", "_week_menu", "_slot_toggle_button"):
            widget = self.__dict__.get(name)
            if focus is not None and widget is not None and focus is widget:
                return name
        return None

    def _restore_daily_focus(self, name):
        """Give the focus back to the control *name* had before the redraw.

        A full redraw builds a new transport menu, and the toggle was disabled
        while the totals were computed: without this the keyboard user would
        land nowhere after choosing a transport type or switching the slot.
        """
        widget = self.__dict__.get(name) if name else None
        if widget is not None:
            try:
                widget.focus_set()
            except tk.TclError:
                pass

    def _draw_daily_summary(self, summary, activity_list, data, _fast_refresh=False):
        """Draw a :class:`app.gui_daily_summary.DailySummary` (window thread)."""
        if summary is None:
            self._show_empty(_("Daily Activities"), _("No activity data available."))
            return
        is_vu = summary.is_vu
        # GUI-DISTANCE-FALLBACK (XG-F9): expose the per-day card distance the
        # dashboard shows, so the day-detail popup (opened by double-click) can
        # display the SAME number instead of falling back to the absolute
        # odometer.
        self._dashboard_card_day_km = summary.card_day_km
        date_range, kpis = summary.date_range, summary.kpis
        columns, table_rows, row_tags = summary.columns, summary.table_rows, summary.row_tags
        tooltips, ev_tooltips = summary.tooltips, summary.ev_tooltips
        rule_tips = summary.rule_tips
        if _fast_refresh:
            self._update_dashboard_in_place(
                date_range, kpis, table_rows, row_tags,
                columns, tooltips, ev_tooltips, activity_list, data,
                rule_tips=rule_tips)
            self._set_daily_controls(True)
        else:
            self._show_dashboard(_("Daily Activities"),
                                 date_range, kpis, columns, table_rows,
                                 row_tags=row_tags, tooltips=tooltips,
                                 ev_tooltips=ev_tooltips, rule_tips=rule_tips)

            self._dashboard_activity_list = activity_list
            self._dashboard_data = data
            self._dashboard_is_vu = is_vu
            self.table.tv.unbind("<Double-1>")
            self.table.tv.bind("<Double-1>",
                               lambda e: self._on_dashboard_double_click(e))
            # Remembered so _cleanup_dashboard unbinds it when this view goes
            # away: the handler closes over this dashboard's day list and data.
            self._dashboard_double_click_bound = True

            # ── Slot toggle for VU files ──
            if is_vu:
                self._build_vu_slot_toggle(activity_list, data)

            # ── Reg. 561/2006 (P-5) ──
            if summary.analysed:
                self._attach_regulation_view(summary.regulation_rows,
                                             summary.regulation_first)
            elif is_vu and _live.SHOW_DRIVING_INFRACTIONS:
                # A vehicle unit's activity is per vehicle and card slot, not
                # one driver's: not analysed, and the window says so (P5-15).
                self.table.set_note(reg.vehicle_unit_note())

    def _update_dashboard_in_place(
            self, date_range, kpis, table_rows, row_tags,
            columns, tooltips, ev_tooltips, activity_list, data,
            rule_tips=None):
        """Update just the table rows, KPI labels, and toggle without destroying layout."""
        self.table.count_lbl.config(text=date_range)

        # Update KPI cards
        kpi_frame = getattr(self, "_kpi_frame", None)
        if kpi_frame is not None:
            for child in kpi_frame.winfo_children():
                if isinstance(child, tk.Frame):
                    labels = [w for w in child.winfo_children() if isinstance(w, tk.Label)]
                    if len(labels) >= 2:
                        label_text = labels[0].cget("text")
                        for lbl, val, accent in kpis:
                            if lbl == label_text:
                                # The value colour can depend on the value ("Days
                                # over 9 h" is DANGER only while a day is
                                # flagged), so keep both in sync. That card is
                                # only built while :data:`SHOW_DRIVING_INFRACTIONS`
                                # is on; the loop simply finds nothing for it
                                # otherwise.
                                labels[1].config(text=val, fg=accent)
                                break

        # Refresh table (tags and stable row keys travel with the rows, so the
        # tint and the tooltips survive a later sort or filter)
        self.table.set_rows(table_rows, tags=row_tags,
                            keys=list(range(len(table_rows))))

        # Tooltips
        self._dashboard_tooltips = tooltips or {}
        self._dashboard_ev_tips = ev_tooltips or {}
        self._dashboard_rule_tips = rule_tips or {}

        # Update slot label in toggle bar
        slot_frame = getattr(self, "_slot_toggle_frame", None)
        if slot_frame is not None:
            slot_label = getattr(self, "_vu_slot_filter", "Slot 1")
            for child in slot_frame.winfo_children():
                if isinstance(child, tk.Label):
                    child.config(text=_(slot_label))
                    break

    def _build_vu_slot_toggle(self, activity_list, data):
        """Add a Slot 1 / Slot 2 toggle button above the daily activities table."""
        slot_label = getattr(self, "_vu_slot_filter", "Slot 1")
        if getattr(self, "_slot_toggle_frame", None) is not None:
            self._slot_toggle_frame.destroy()
        btn_frame = tk.Frame(self.table, bg=SURFACE)
        self._slot_toggle_frame = btn_frame
        btn_frame.pack(fill=tk.X, padx=8, pady=(0, 4), before=self.table.tv.master)

        tk.Label(btn_frame, text=_(slot_label), font=FONT_HEADING,
                 fg=ACCENT, bg=SURFACE).pack(side=tk.LEFT)

        def _toggle():
            current = getattr(self, "_vu_slot_filter", "Slot 1")
            new_slot = "Slot 2" if current == "Slot 1" else "Slot 1"
            self._vu_slot_filter = new_slot
            self._show_daily_summary(activity_list, data, _fast_refresh=True)

        toggle = tk.Button(btn_frame, text="\u21c4", font=FONT_BODY,
                           bg=TOGGLE_BG, fg=TEXT_SECONDARY, relief=tk.FLAT,
                           padx=8, pady=0, activebackground=ACTIVE_BG,
                           activeforeground=ACCENT, cursor="hand2",
                           command=_toggle)
        # A Tk button answers Space only; Enter must switch the slot too, and
        # the focus ring is the accent colour, as on the other controls.
        make_keyboard_button(toggle, _toggle, ring_background=SURFACE)
        self._slot_toggle_button = toggle
        toggle.pack(side=tk.RIGHT)

    def _show_speed_summary(self, raw_blocks, data):
        """Dashboard for the 'Detailed Speed' parent node."""
        all_blocks = list(raw_blocks or [])
        all_blocks += list(data.get("speed_blocks") or [])

        by_day = _live.detailed_speed_by_day(data)
        if not by_day:
            self._show_empty(_("Detailed Speed"), _("No detailed speed samples available."))
            return

        total_samples = 0
        global_max = 0
        total_speed_sum = 0
        overspeed_seconds = 0
        overspeed_events = 0
        max_daily_avg = 0.0
        min_daily_avg = float("inf")
        table_rows = []

        for day_iso in sorted(by_day, reverse=True):
            samples = by_day[day_iso]
            if not samples:
                continue
            speeds = [sample for _second, sample in samples if isinstance(sample, (int, float))]
            if not speeds:
                continue
            n = len(speeds)
            total_samples += n
            day_max = max(speeds)
            if day_max > global_max:
                global_max = day_max
            day_avg = sum(speeds) / n
            total_speed_sum += sum(speeds)
            if day_avg > max_daily_avg:
                max_daily_avg = day_avg
            if day_avg < min_daily_avg:
                min_daily_avg = day_avg

            # Time above the fixed 90 km/h reference (not a speed limit)
            over_secs = sum(1 for _s, sample in samples
                            if isinstance(sample, (int, float)) and sample > 90)
            overspeed_seconds += over_secs

            # Periods above 90 km/h (contiguous runs); not the overspeeding
            # events the unit records, which have their own threshold
            events = 0
            in_over = False
            for _s, s in samples:
                if isinstance(s, (int, float)) and s > 90:
                    if not in_over:
                        events += 1
                        in_over = True
                else:
                    in_over = False
            overspeed_events += events

            # Format date: yyyy-mm-dd → dd/mm/yyyy
            try:
                parts = day_iso.split("-")
                date_fmt = f"{parts[2]}/{parts[1]}/{parts[0]}"
            except (IndexError, ValueError):
                date_fmt = day_iso

            table_rows.append([
                date_fmt,
                f"{day_max:.0f}",
                f"{day_avg:.1f}",
                str(n),
                # GUI-SPEED-ROUNDING (G-F5): seconds, not truncated minutes.
                _fmt_seconds_duration(over_secs),
                str(events),
            ])

        global_avg = total_speed_sum / total_samples if total_samples else 0
        if min_daily_avg == float("inf"):
            min_daily_avg = 0
        days = sorted(by_day, reverse=True)
        day_count = len(days)
        date_range = _("{first}  \u2192  {last}  \u00b7  {days} days").format(
            first=days[-1], last=days[0], days=day_count)

        kpis = [
            (_("Days"), str(day_count), TEXT_SECONDARY),
            (_("Max speed"), f"{global_max:.0f} km/h", ACCENT),
            (_("Avg speed"), f"{global_avg:.1f} km/h", TEXT_SECONDARY),
            (_("Samples"), f"{total_samples:,}".replace(",", " "), TEXT_SECONDARY),
            # A fixed 90 km/h the program picked, not this vehicle's or this
            # road's limit: no red (kept for a Reg. 561/2006 infringement)
            # and a tip that says so (P-2b).
            (_("Time above 90 km/h"), _fmt_seconds_duration(overspeed_seconds),
             TEXT_PRIMARY, threshold_tip()),
            (_("Periods above 90 km/h"), str(overspeed_events), TEXT_PRIMARY,
             threshold_tip()),
            (_("Max avg / day"), f"{max_daily_avg:.1f} km/h", ACCENT),
            (_("Min avg / day"), f"{min_daily_avg:.1f} km/h", SLATE),
        ]

        above, periods = _("Above 90 km/h"), _("Periods")
        columns = [_("Date"), _("Max km/h"), _("Avg km/h"), _("Samples"),
                   above, periods]
        self._show_dashboard(_("Detailed Speed"),
                             date_range, kpis, columns, table_rows,
                             heading_tips={above: threshold_tip(),
                                           periods: threshold_tip()})
        if note_shown(DETAILED_SPEED):
            self._show_judgment_note(self.table)

    def _show_table(self, title, cols, rows, meta="", alternate=None):
        self._cleanup_dashboard()
        self._hide_empty_state()
        self.speed_chart.pack_forget()
        self.activity_chart.pack_forget()
        if not self.table.winfo_manager():
            self.table.pack(fill=tk.BOTH, expand=True)
        self.table.show(title, cols, rows, meta, alternate=alternate)

    def _show_empty(self, title, message):
        """Render an explicit empty-state so a data-less node does not leave
        the previously selected table on screen."""
        self._show_table(title, ["Info"], [[message]])

    def _authorised_speed_limit(self):
        """Return the vehicle's authorised speed (km/h) from the most recent
        calibration, or None to fall back to the default SPEED_LIMIT_KMH."""
        if not self.current_data:
            return None
        for cal in reversed(self.current_data.get("calibrations") or []):
            if isinstance(cal, dict):
                spd = cal.get("authorised_speed_kmh")
                if isinstance(spd, (int, float)) and spd > 0:
                    return int(spd)
        return None

    def _show_speed_chart(self, day, samples, overspeeding_events=None):
        self._cleanup_dashboard()
        self._hide_empty_state()
        self.table.pack_forget()
        self.activity_chart.pack_forget()
        self.speed_chart.pack(fill=tk.BOTH, expand=True)
        self.speed_chart.show(day, samples, overspeeding_events,
                              speed_limit=self._authorised_speed_limit())
        if note_shown(SPEED_DAY):
            self._show_judgment_note(self.speed_chart)

    def _show_activity_chart(self, day, is_vu, activities, day_km,
                             changes_count, driver_info, slot_schedule, markers,
                             oos_events=None, vehicle_info=None, recorded_until=None):
        self._cleanup_dashboard()
        self._hide_empty_state()
        self.table.pack_forget()
        self.speed_chart.pack_forget()
        self.activity_chart.pack(fill=tk.BOTH, expand=True)
        self.activity_chart.show(day, is_vu, activities, day_km,
                                 changes_count, driver_info, slot_schedule, markers,
                                 vehicle_info, oos_events,
                                 data=getattr(self, "_opened_data", None) or {},
                                 recorded_until=recorded_until)
