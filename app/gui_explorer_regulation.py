"""``TachoExplorer`` — the Regulation (EC) No 561/2006 results of a driver card (P-5).

The Daily Activities dashboard of a driver card shows the results of
:func:`core.analysis.regulation_561.analyse_result` — the analysis of the CLI
and the exports — in a "Reg. 561/2006 + 165/2014" column, two KPI cards and a panel under
the table that explains the selected day's results. Two menus choose the
transport type and the time zone the weeks are counted in (F05); the analysis
then runs again on a worker thread. A vehicle-unit file gets one sentence
instead (P5-15).

The data and the texts are in :mod:`app.gui_regulation` (no Tk); this mixin
builds the widgets. ``TachoExplorer`` inherits it from :class:`RegulationMixin`.
"""

from app import gui_regulation as reg
from app import i18n
from app.gui_notice import DAILY_ACTIVITIES, note_shown, show_card_gaps
from app.gui_base import (
    ACCENT,
    ACTIVE_BG,
    BORDER,
    DANGER,
    FONT_BODY,
    FONT_HEADING,
    FONT_SMALL,
    SURFACE,
    SURFACE_RAISED,
    TEXT_PRIMARY,
    TOOLTIP_BG,
    TOOLTIP_BORDER,
    TOOLTIP_FG,
    WARNING,
    _px,
    tk,
    tkfont,
    ttk,
)

#: Height of the explanation panel, in text lines: it grows with what it
#: explains, so the closing sentence (P5-11) is on screen, up to the most, after
#: which it scrolls (the table keeps the rest of the window).
PANEL_MIN_LINES = 3
PANEL_MAX_LINES = 10
#: The panel's height on a short window (compact KPI cards): it scrolls.
PANEL_COMPACT_LINES = 2


class RegulationMixin:
    """The 561 results of the Daily Activities dashboard: state, menu and panel."""

    # ── The analysis of the open file ────────────────────────────────────
    def _week_zone(self):
        """The time zone the weeks are counted in: the one saved last time, else UTC.

        A saved name this computer does not know is not used: the weeks are
        counted in UTC and the menu says why (:meth:`_build_week_menu`).
        """
        zone = self.__dict__.get("_week_timezone")
        if zone is None:
            saved = i18n.saved_week_timezone()
            try:
                zone = reg.checked_zone(saved)
            except ValueError:
                zone = reg.UTC
                self._week_zone_problem = reg.saved_zone_error(saved)
            self._week_timezone = zone
        return zone

    def _set_regulation(self, data):
        """Hold the 561 analysis of a newly loaded file, transport "Not specified".

        The load thread has normally run it already (``_parse_worker``). For
        a result loaded another way nothing is analysed here, on the window's
        thread: the Daily Activities dashboard runs the analysis on its own
        worker thread when it needs it (E03). The reports are kept by time
        zone, then by transport type; ``reports`` is the chosen zone's.
        """
        pending = self.__dict__.get("_regulation_from_worker")
        self._regulation_from_worker = None
        zone = self._week_zone()
        reports = {}
        if pending is not None and pending[0] is data and pending[2] == zone:
            reports[None] = pending[1]
        self._regulation = {"data": data, "transport": None, "zone": zone,
                            "zones": {zone: reports}, "reports": reports}

    def _regulation_state(self, data):
        """The 561 state of *data* (reports by transport type, the chosen one)."""
        state = self.__dict__.get("_regulation")
        if state is None or state["data"] is not data:
            self._set_regulation(data)
            state = self._regulation
        return state

    def _regulation_report(self, data):
        """The report for *data* with the chosen transport type.

        ``None`` when there is none, or when it has not been computed yet.
        """
        state = self._regulation_state(data)
        return state["reports"].get(state["transport"])

    def _regulation_transport(self):
        state = self.__dict__.get("_regulation")
        return state["transport"] if state else None

    def _choose_transport(self, transport):
        """Show the dashboard again for *transport*.

        A report not computed yet is computed with the dashboard's figures,
        on a worker thread (:meth:`_show_daily_summary`): the window stays
        responsive and the menu is disabled until the result is drawn. A
        report already computed for that transport is reused.
        """
        state = self.__dict__.get("_regulation")
        if state is None or transport not in reg.TRANSPORTS:
            return
        if transport == state["transport"]:
            return
        state["transport"] = transport
        self._redraw_regulation(state)

    def _choose_week_zone(self, name):
        """Count the weeks in *name*; ``False`` (and a message) when it is not a zone.

        A valid choice is saved for the next session and the dashboard is
        drawn again (the analysis runs on a worker thread, as for the
        transport type). A name the analysis refuses changes nothing: the menu
        goes back to the zone in use and says why, beside it.
        """
        current = self._week_zone()
        try:
            zone = reg.checked_zone(name)
        except ValueError:
            self._show_zone_error(reg.zone_error(str(name).strip(), current))
            menu = self.__dict__.get("_week_menu")
            if menu is not None:
                menu.set(reg.zone_display(current))
            return False
        self._week_zone_problem = None
        self._show_zone_error(None)
        menu = self.__dict__.get("_week_menu")
        if menu is not None:
            menu.set(reg.zone_display(zone))
        if zone == current:
            return True
        self._week_timezone = zone
        i18n.save_week_timezone(zone)
        state = self.__dict__.get("_regulation")
        if state is not None:
            state["zone"] = zone
            state["reports"] = state["zones"].setdefault(zone, {})
            self._redraw_regulation(state)
        return True

    def _redraw_regulation(self, state):
        """Rebuild the dashboard if it shows the file *state* belongs to."""
        data = self.__dict__.get("_dashboard_data")
        activity_list = self.__dict__.get("_dashboard_activity_list")
        if data is not state["data"] or activity_list is None:
            return
        focused = None
        for name in ("_transport_menu", "_week_menu"):
            menu = self.__dict__.get(name)
            if menu is not None and self.focus_get() is menu:
                focused = name
        self._show_daily_summary(activity_list, data)
        menu = self.__dict__.get(focused) if focused else None
        if menu is not None:
            menu.focus_set()

    # ── The widgets ──────────────────────────────────────────────────────
    def _build_transport_menu(self):
        """"Transport type:" and its menu, above the table (P5-16, P5-17)."""
        frame = tk.Frame(self.table, bg=SURFACE)
        frame.pack(fill=tk.X, padx=8, pady=(0, 4), before=self.table.tv.master)
        self._transport_frame = frame
        label = ttk.Label(frame, text=reg.transport_label())
        label.pack(side=tk.LEFT)
        names = reg.transport_names()
        menu = ttk.Combobox(frame, values=names, state="readonly",
                            width=max(len(name) for name in names) + 2)
        menu.current(reg.TRANSPORTS.index(self._regulation_transport()))
        menu.pack(side=tk.LEFT, padx=(6, 0))
        self._transport_menu = menu

        def chosen(_event=None):
            menu.selection_clear()
            self._choose_transport(reg.TRANSPORTS[menu.current()])
        menu.bind("<<ComboboxSelected>>", chosen)

        # P5-17 as a tooltip, on hover and on keyboard focus alike: a keyboard
        # user reaches the menu with Tab and must read it too.
        tip = tk.Label(self.table, text=reg.transport_tip(), bg=TOOLTIP_BG, fg=TOOLTIP_FG,
                       font=FONT_SMALL, justify=tk.LEFT, relief=tk.FLAT,
                       highlightthickness=1, highlightbackground=TOOLTIP_BORDER,
                       padx=6, pady=3, wraplength=_px(420))
        self._transport_tip = tip

        def show(_event=None):
            tip.place(in_=menu, relx=0, rely=1.0, y=_px(4))
            tip.lift()

        def hide(_event=None):
            if self.focus_get() is not menu:
                tip.place_forget()
        for widget in (menu, label):
            widget.bind("<Enter>", show, add="+")
            widget.bind("<Leave>", hide, add="+")
        menu.bind("<FocusIn>", show, add="+")
        menu.bind("<FocusOut>", lambda _e: tip.place_forget(), add="+")
        self._build_week_menu(frame)

    def _build_week_menu(self, frame):
        """"Weeks in:" beside the transport type (F05): UTC, a listed zone, or a typed one."""
        label = ttk.Label(frame, text=reg.zone_label())
        label.pack(side=tk.LEFT, padx=(_px(16), 0))
        names = reg.zone_names()
        menu = ttk.Combobox(frame, values=names, width=max(len(n) for n in names) + 2)
        menu.set(reg.zone_display(self._week_zone()))
        menu.pack(side=tk.LEFT, padx=(6, 0))
        self._week_menu = menu
        error = tk.Label(self.table, text="", bg=SURFACE, fg=DANGER, font=FONT_SMALL,
                         justify=tk.LEFT, anchor="w", wraplength=_px(400))
        self._zone_error_label = error
        problem = self.__dict__.get("_week_zone_problem")
        if problem:
            self._show_zone_error(problem)

        def chosen(_event=None):
            menu.selection_clear()
            self._choose_week_zone(menu.get())
        menu.bind("<<ComboboxSelected>>", chosen)
        menu.bind("<Return>", chosen)
        menu.bind("<KP_Enter>", chosen)

        def left(_event=None):
            # A name typed and left without Enter is not a choice: the menu
            # shows the zone in use again.
            tip.place_forget()
            menu.set(reg.zone_display(self._week_zone()))
        tip = tk.Label(self.table, text=reg.zone_tip(), bg=TOOLTIP_BG, fg=TOOLTIP_FG,
                       font=FONT_SMALL, justify=tk.LEFT, relief=tk.FLAT,
                       highlightthickness=1, highlightbackground=TOOLTIP_BORDER,
                       padx=6, pady=3, wraplength=_px(420))
        self._week_tip = tip

        def show(_event=None):
            tip.place(in_=menu, relx=0, rely=1.0, y=_px(4))
            tip.lift()

        def hide(_event=None):
            if self.focus_get() is not menu:
                tip.place_forget()
        for widget in (menu, label):
            widget.bind("<Enter>", show, add="+")
            widget.bind("<Leave>", hide, add="+")
        menu.bind("<FocusIn>", show, add="+")
        menu.bind("<FocusOut>", left, add="+")

    def _show_zone_error(self, text):
        """Show *text* under the menus (red), or hide the line when ``None``."""
        label = self.__dict__.get("_zone_error_label")
        if label is None:
            return
        try:
            if text:
                label.config(text=text)
                frame = self.__dict__.get("_transport_frame")
                where = {"after": frame} if frame is not None else {
                    "before": self.table.tv.master}
                label.pack(fill=tk.X, padx=8, pady=(0, 4), **where)
            else:
                label.config(text="")
                label.pack_forget()
        except tk.TclError:
            pass

    def _show_not_analysed(self, report):
        """The stretches the analysis left out, under the menus (P-11).

        A long run of days with no record is not judged (the report's
        ``not_analysed``); the table has no row for those days, so the window
        says it once per stretch, with the reason, above the table.
        """
        lines = reg.not_analysed(report)
        if not lines:
            return
        frame = self.__dict__.get("_transport_frame")
        label = tk.Label(self.table, text="\n".join(lines), bg=SURFACE, fg=TEXT_PRIMARY,
                         font=FONT_SMALL, justify=tk.LEFT, anchor="w", wraplength=_px(900))
        where = {"after": frame} if frame is not None else {"before": self.table.tv.master}
        label.pack(fill=tk.X, padx=8, pady=(0, 4), **where)
        self._not_analysed_label = label

    def _show_card_gaps(self, report):
        """One line in the status bar for the periods with the card out and no manual entry.

        Information the card gives (art. 34(3)), not a result: it is in no
        count and no panel. The line takes no room from the table: it sits at
        the right end of the status bar and says the longest of three forms
        that fits beside the rest of the bar (the whole note, its first
        sentence, or a sign, the article and the count; the whole note is then
        its tip). The packer serves it first, so it is never cut: when the bar
        is too narrow the status text gives way first, then the integrity
        link. A click, Return or space opens the periods in a window.
        """
        full = reg.card_gap_note(report)
        short = reg.card_gap_note_short(report)
        compact = reg.card_gap_note_compact(report)
        if full is None or short is None or compact is None:
            return
        bar = self.integrity_banner.master
        font = FONT_SMALL + ("underline",)
        label = ttk.Label(bar, text=full, font=font, foreground=ACCENT, cursor="hand2",
                          padding=(6, 2), takefocus=True)
        # Packing order is who gets room first: the note, the integrity link,
        # the status text. _cleanup_regulation_view gives the status its place back.
        label.pack(side=tk.RIGHT, before=self.status)
        self.status.pack_configure(after=self.integrity_banner)

        def fit(_event=None):
            if not label.winfo_exists():
                return
            others = sum(child.winfo_reqwidth() for child in bar.pack_slaves()
                         if child is not label)
            room = bar.winfo_width() - others - _px(16)
            for text in (full, short, compact):
                label.configure(text=text)
                if label.winfo_reqwidth() <= room:     # the font's own width
                    break

        # The whole note as a tip, on hover and on keyboard focus: the short forms
        # leave words out, so what they stand for is read here, in the current
        # language. Above the label (it is at the bottom edge), kept inside the window.
        tip = tk.Label(self, text=full, bg=TOOLTIP_BG, fg=TOOLTIP_FG, font=FONT_SMALL,
                       justify=tk.LEFT, relief=tk.FLAT, highlightthickness=1,
                       highlightbackground=TOOLTIP_BORDER, padx=6, pady=3,
                       wraplength=_px(420))

        def show_tip(_event=None):
            if not label.winfo_exists() or str(label.cget("text")) == full:
                return              # the whole note is already on screen
            tip.update_idletasks()
            # Above the label, from its left edge, pulled back inside the window.
            x = label.winfo_rootx() - self.winfo_rootx()
            x = max(0, min(x, self.winfo_width() - tip.winfo_reqwidth()))
            y = label.winfo_rooty() - self.winfo_rooty() - tip.winfo_reqheight() - _px(4)
            tip.place(x=x, y=max(0, y))
            tip.lift()

        def hide_tip(_event=None):
            try:
                if self.focus_get() is not label:
                    tip.place_forget()
            except (tk.TclError, KeyError):
                tip.place_forget()

        def open_periods(_event=None):
            tip.place_forget()
            show_card_gaps(self, report)
            return "break"

        label.bind("<Button-1>", open_periods)
        for sequence in ("<Return>", "<KP_Enter>", "<space>"):
            label.bind(sequence, open_periods)
        label.bind("<FocusIn>", lambda _e: (label.configure(background=ACTIVE_BG), show_tip()))
        label.bind("<FocusOut>", lambda _e: (label.configure(background=SURFACE), tip.place_forget()))
        label.bind("<Enter>", show_tip, add="+")
        label.bind("<Leave>", hide_tip, add="+")
        label.bind("<Escape>", lambda _e: tip.place_forget(), add="+")
        label.bind("<Destroy>", lambda e: tip.destroy() if e.widget is label else None, add="+")
        if not self.__dict__.get("_card_gaps_bound"):
            # Once for the window: the handler follows whichever line is current.
            bar.bind("<Configure>", lambda e: (self.__dict__.get("_card_gaps_fit") or (lambda: None))(),
                     add="+")
            self._card_gaps_bound = True
        self._card_gaps_label = label
        self._card_gaps_tip = tip
        self._card_gaps_fit = fit
        self._card_gaps_open = open_periods
        self.after_idle(fit)

    def _build_regulation_panel(self):
        """The explanation panel under the table (read-only, focusable text)."""
        frame = tk.Frame(self.table, bg=SURFACE_RAISED, highlightthickness=1,
                         highlightbackground=BORDER, highlightcolor=BORDER)
        # Packed at the bottom *before* the table's body: the packer serves
        # the panel before the table, so a short window shrinks the table.
        # (The note under it, P5-11, is served before both.)
        frame.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(0, 8),
                   before=self.table.tv.master)
        text = tk.Text(frame, height=PANEL_MIN_LINES, wrap=tk.WORD, relief=tk.FLAT,
                       borderwidth=0, background=SURFACE_RAISED, foreground=TEXT_PRIMARY,
                       font=FONT_BODY, padx=_px(10), pady=_px(8), cursor="arrow",
                       takefocus=1, highlightthickness=0)
        bar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=text.yview)
        text.configure(yscrollcommand=bar.set)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        text.tag_configure(reg.INFRINGEMENT, font=FONT_HEADING, foreground=DANGER,
                           spacing1=_px(2))
        text.tag_configure(reg.TO_BE_CHECKED, font=FONT_HEADING, foreground=WARNING,
                           spacing1=_px(2))
        text.tag_configure("body", spacing1=_px(2))
        text.tag_configure("gap", spacing1=_px(8))
        text.configure(state=tk.DISABLED)
        text.bind("<Configure>", lambda _e: self._fit_regulation_panel(), add="+")
        self._regulation_frame = frame
        self._regulation_text = text

    def _show_regulation_panel(self, found):
        """Fill the panel with *found* (one row's results).

        P5-11 is not in the text, which can scroll: it is the fixed note under
        the view (``_show_judgment_note``), in view with or without a selection.
        """
        text = self.__dict__.get("_regulation_text")
        if text is None or not found:
            return
        text.configure(state=tk.NORMAL)
        text.delete("1.0", tk.END)
        state = self.__dict__.get("_regulation") or {}
        zone = state.get("zone", reg.UTC)
        for i, (status, heading, paragraphs) in enumerate(reg.panel(found, zone)):
            if i:
                text.insert(tk.END, "\n")
            text.insert(tk.END, heading, (status, "gap") if i else (status,))
            for paragraph in paragraphs:
                text.insert(tk.END, "\n" + paragraph, ("body",))
        line = reg.zone_line(found, zone)
        if line:
            text.insert(tk.END, "\n" + line, ("body", "gap"))
        text.configure(state=tk.DISABLED)
        text.yview_moveto(0)
        self._regulation_shown = found
        self._fit_regulation_panel()

    def _fit_regulation_panel(self):
        """Give the panel the height of its text, between the two limits."""
        text = self.__dict__.get("_regulation_text")
        if text is None:
            return
        try:
            text.update_idletasks()
            if text.winfo_width() <= 1:
                return      # not laid out yet: its <Configure> measures it again
            pixels = text.count("1.0", "end", "ypixels")
            linespace = tkfont.Font(font=text.cget("font")).metrics("linespace")
        except tk.TclError:
            return
        pixels = pixels[0] if isinstance(pixels, tuple) else pixels
        if not pixels or not linespace:
            return
        # The headings' spacing is in pixels, so the height is measured in
        # pixels and rounded up to whole lines of the body font.
        lines = -(-int(pixels) // linespace)
        if self.__dict__.get("_dashboard_compact"):
            # A short window: the table keeps its rows, the panel scrolls.
            low = high = PANEL_COMPACT_LINES
        else:
            low, high = PANEL_MIN_LINES, PANEL_MAX_LINES
        height = max(low, min(high, int(lines)))
        if int(text.cget("height")) != height:
            text.configure(height=height)

    def _on_regulation_select(self, _event=None):
        """A row with results selected: the panel explains them."""
        rows = self.__dict__.get("_regulation_rows") or {}
        for iid in self.table.tv.selection():
            found = rows.get(self.table.row_key(iid))
            if found:
                self._show_regulation_panel(found)
                return

    def _attach_regulation_view(self, rows, first):
        """After the dashboard is drawn: note, menu, panel, selection.

        *rows* maps a row key to the results on that row; *first* is the
        results the panel shows before a row is selected (the first row of the
        table that has any).

        Any 561 widgets still attached are dropped first: the render pumps
        the event loop, so a queued selection can draw the view again from
        inside this draw, and each draw used to leave its own menu and panel.
        """
        self._cleanup_regulation_view()
        self._regulation_rows = rows
        self._build_transport_menu()
        self._show_not_analysed(self._regulation_report(self._dashboard_data))
        self._show_card_gaps(self._regulation_report(self._dashboard_data))
        if first:
            self._build_regulation_panel()
            self._show_regulation_panel(first)
            self._regulation_select_bind = self.table.tv.bind(
                "<<TreeviewSelect>>", self._on_regulation_select, add="+")
        # One fixed note under the view, with "—" and 0 too (P-2b).
        report = self._regulation_report(self._dashboard_data)
        if note_shown(DAILY_ACTIVITIES, report=report):
            self._show_judgment_note(self.table)

    def _cleanup_regulation_view(self):
        """Drop the 561 widgets with the dashboard they belong to."""
        if self.__dict__.get("_card_gaps_label") is not None:
            try:        # the status bar as it was: status text before the link
                self.status.pack_configure(before=self.integrity_banner)
            except tk.TclError:
                pass
        for name in ("_transport_tip", "_week_tip", "_zone_error_label", "_transport_frame",
                     "_not_analysed_label", "_card_gaps_label", "_card_gaps_tip", "_regulation_frame"):
            widget = self.__dict__.get(name)
            if widget is not None:
                try:
                    widget.destroy()
                except tk.TclError:
                    pass
            setattr(self, name, None)
        self._card_gaps_fit = None
        bind_id = self.__dict__.get("_regulation_select_bind")
        if bind_id is not None:
            try:
                self.table.tv.unbind("<<TreeviewSelect>>", bind_id)
            except tk.TclError:
                pass
        self._regulation_select_bind = None
        self._transport_menu = None
        self._week_menu = None
        self._regulation_text = None
        self._regulation_rows = {}
        self._regulation_shown = None
