"""``TachoExplorer`` — the Regulation (EC) No 561/2006 results of a driver card (P-5).

The Daily Activities dashboard of a driver card shows the results of
:func:`core.analysis.regulation_561.analyse_result` — the analysis of the CLI
and the exports — in a "Reg. 561/2006" column, two KPI cards and a panel under
the table that explains the selected day's results. A menu chooses the
transport type; the analysis then runs again on a worker thread. A
vehicle-unit file gets one sentence instead (P5-15).

The data and the texts are in :mod:`app.gui_regulation` (no Tk); this mixin
builds the widgets. ``TachoExplorer`` inherits it from :class:`RegulationMixin`.
"""
import queue
import threading

from app import gui_regulation as reg
from app.gui_notice import DAILY_ACTIVITIES, note_shown
from app.gui_base import (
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
    def _set_regulation(self, data):
        """Hold the 561 analysis of a newly loaded file, transport "Not specified".

        The load thread has normally run it already (``_parse_worker``); a
        result loaded another way is analysed here.
        """
        pending = self.__dict__.get("_regulation_from_worker")
        self._regulation_from_worker = None
        if pending is not None and pending[0] is data:
            report = pending[1]
        else:
            report = reg.analyse(data)
        self._regulation = {"data": data, "transport": None, "reports": {None: report}}

    def _regulation_report(self, data):
        """The report for *data* with the chosen transport type (``None`` if none)."""
        state = self.__dict__.get("_regulation")
        if state is None or state["data"] is not data:
            self._set_regulation(data)
            state = self._regulation
        return state["reports"].get(state["transport"])

    def _regulation_transport(self):
        state = self.__dict__.get("_regulation")
        return state["transport"] if state else None

    def _choose_transport(self, transport):
        """Analyse again for *transport*, on a worker thread, then redraw.

        The window stays responsive: the menu is disabled until the result is
        back. A report already computed for that transport is reused.
        """
        state = self.__dict__.get("_regulation")
        if state is None or transport not in reg.TRANSPORTS:
            return
        if transport == state["transport"]:
            return
        state["transport"] = transport
        if transport in state["reports"]:
            self._redraw_regulation(state)
            return
        menu = self.__dict__.get("_transport_menu")
        if menu is not None:
            menu.state(["disabled"])
        results = queue.Queue()
        data = state["data"]
        worker = threading.Thread(
            target=lambda: results.put(reg.analyse(data, transport)), daemon=True)
        worker.start()

        def poll():
            if self._destroyed:
                return
            try:
                report = results.get_nowait()
            except queue.Empty:
                self.after(50, poll)
                return
            state["reports"][transport] = report
            if self.__dict__.get("_regulation") is state and state["transport"] == transport:
                self._redraw_regulation(state)
        self.after(50, poll)

    def _redraw_regulation(self, state):
        """Rebuild the dashboard if it shows the file *state* belongs to."""
        data = self.__dict__.get("_dashboard_data")
        activity_list = self.__dict__.get("_dashboard_activity_list")
        if data is not state["data"] or activity_list is None:
            return
        menu = self.__dict__.get("_transport_menu")
        had_focus = menu is not None and self.focus_get() is menu
        self._show_daily_summary(activity_list, data)
        menu = self.__dict__.get("_transport_menu")
        if had_focus and menu is not None:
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
        for i, (status, heading, paragraphs) in enumerate(reg.panel(found)):
            if i:
                text.insert(tk.END, "\n")
            text.insert(tk.END, heading, (status, "gap") if i else (status,))
            for paragraph in paragraphs:
                text.insert(tk.END, "\n" + paragraph, ("body",))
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
        for name in ("_transport_tip", "_transport_frame", "_regulation_frame"):
            widget = self.__dict__.get(name)
            if widget is not None:
                try:
                    widget.destroy()
                except tk.TclError:
                    pass
            setattr(self, name, None)
        bind_id = self.__dict__.get("_regulation_select_bind")
        if bind_id is not None:
            try:
                self.table.tv.unbind("<<TreeviewSelect>>", bind_id)
            except tk.TclError:
                pass
        self._regulation_select_bind = None
        self._transport_menu = None
        self._regulation_text = None
        self._regulation_rows = {}
        self._regulation_shown = None
