"""``TachoExplorer`` — the working-time views (Directive 2002/15/EC).

The data and the texts are in :mod:`app.gui_working_time` (no Tk); this mixin
draws the two views and the panel that explains the selected result.
"""
from app import gui_working_time as view
from app.gui_base import (
    ACCENT,
    BORDER,
    DANGER,
    FONT_BODY,
    FONT_HEADING,
    SURFACE_RAISED,
    TEXT_PRIMARY,
    WARNING,
    _icon,
    _px,
    tk,
    tkfont,
    ttk,
)
from app.gui_notice import WORKING_TIME, note_shown
from core.analysis import working_time as wt

#: Lines of the explanation panel: a short window keeps the table's rows.
PANEL_LINES = 7
PANEL_COMPACT_LINES = 3
#: Table height under which the panel is compact (pixels at 96 DPI).
COMPACT_BELOW = 520


class WorkingTimeMixin:
    """The working-time section: results, weeks and the explanation panel."""

    def _populate_working_time(self, data):
        report = view.analyse(data)
        if report is None:
            return
        columns, rows = view.result_table(report)
        node = self.tree.insert("", tk.END, text=view.section_title(),
                                image=_icon("date-range", 16, self.tree) or "")
        self._payloads[node] = ("__working_time__", report, columns, rows)
        self._section_notes[node] = view.section_note(report)
        columns, rows = view.week_table(report)
        self._add_section(node, view.weeks_title(), columns, rows, note=view.section_note())
        if report["night_across_days"]:
            columns, rows = view.night_table(report)
            self._add_section(node, view.night_title(report), columns, rows,
                              note=view.night_note(report))
            # Open, so that the periods left out of the results are in sight.
            self.tree.item(node, open=True)

    def _show_working_time(self, report, columns, rows):
        self._show_table(view.section_title(), columns, rows)
        keys = [f"working-time-{i}" for i in range(len(rows))]
        self.table.set_rows(rows, keys=keys)
        self._working_time_found = dict(zip(keys, report["findings"], strict=True))
        self._working_time_report = report
        self._build_working_time_panel()
        if keys:
            self.table.tv.selection_set(keys[0])
            self.table.tv.focus(keys[0])
        self._fill_working_time_panel(report["findings"][0] if rows else None)
        self._working_time_bind = self.table.tv.bind(
            "<<TreeviewSelect>>", self._on_working_time_select, add="+")
        if note_shown(WORKING_TIME):
            self._show_judgment_note(self.table)

    def _build_working_time_panel(self):
        frame = tk.Frame(self.table, bg=SURFACE_RAISED, highlightthickness=1,
                         highlightbackground=BORDER, highlightcolor=BORDER)
        # Served before the table's body: a short window shrinks the table.
        frame.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(0, 8), before=self.table.tv.master)
        text = tk.Text(frame, height=PANEL_LINES, wrap=tk.WORD, relief=tk.FLAT, borderwidth=0,
                       background=SURFACE_RAISED, foreground=TEXT_PRIMARY, font=FONT_BODY,
                       padx=_px(10), pady=_px(8), cursor="arrow", takefocus=1,
                       highlightthickness=_px(1), highlightcolor=ACCENT,
                       highlightbackground=SURFACE_RAISED)
        bar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=text.yview)
        text.configure(yscrollcommand=bar.set)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        text.tag_configure(wt.STATUS_INFRINGEMENT, font=FONT_HEADING, foreground=DANGER)
        text.tag_configure(wt.STATUS_INDETERMINATE, font=FONT_HEADING, foreground=WARNING)
        text.tag_configure("body", spacing1=_px(2))
        text.tag_configure("gap", spacing1=_px(8))
        text.bind("<Configure>", lambda _e: self._fit_working_time_panel(), add="+")
        self._working_time_frame = frame
        self._working_time_text = text

    def _fill_working_time_panel(self, finding):
        """The selected result, then what holds for all of them."""
        text = self.__dict__.get("_working_time_text")
        report = self.__dict__.get("_working_time_report")
        if text is None or report is None:
            return
        text.configure(state=tk.NORMAL)
        text.delete("1.0", tk.END)
        if finding is None:
            text.insert(tk.END, view.nothing_found(), ("body",))
        else:
            heading = f"{view.status_text(finding['status'])} · {view.rule_name(finding['rule'])}"
            text.insert(tk.END, heading, (finding["status"],))
            text.insert(tk.END, "\n" + view.explanation(finding), ("body",))
        for i, line in enumerate(view.about(report)):
            text.insert(tk.END, "\n" + line, ("body",) if i else ("body", "gap"))
        text.configure(state=tk.DISABLED)
        text.yview_moveto(0)
        self._fit_working_time_panel()

    def _fit_working_time_panel(self):
        """Fewer lines on a short window, never more than the text needs."""
        text = self.__dict__.get("_working_time_text")
        if text is None:
            return
        try:
            if self.table.winfo_height() <= 1 or text.winfo_width() <= 1:
                return
            compact = self.table.winfo_height() < _px(COMPACT_BELOW)
            pixels = text.count("1.0", "end", "ypixels")
            linespace = tkfont.Font(font=text.cget("font")).metrics("linespace")
            pixels = pixels[0] if isinstance(pixels, tuple) else pixels
            high = PANEL_COMPACT_LINES if compact else PANEL_LINES
            needed = -(-int(pixels) // linespace) if pixels and linespace else high
            height = max(PANEL_COMPACT_LINES, min(high, needed))
            if int(text.cget("height")) != height:
                text.configure(height=height)
        except tk.TclError:
            return

    def _on_working_time_select(self, _event=None):
        found = self.__dict__.get("_working_time_found") or {}
        for iid in self.table.tv.selection():
            finding = found.get(self.table.row_key(iid))
            if finding:
                self._fill_working_time_panel(finding)
                return

    def _cleanup_working_time_view(self):
        frame = self.__dict__.get("_working_time_frame")
        if frame is not None:
            try:
                frame.destroy()
            except tk.TclError:
                pass
        bind_id = self.__dict__.get("_working_time_bind")
        if bind_id is not None:
            try:
                self.table.tv.unbind("<<TreeviewSelect>>", bind_id)
            except tk.TclError:
                pass
        self._working_time_frame = None
        self._working_time_text = None
        self._working_time_bind = None
        self._working_time_report = None
        self._working_time_found = {}
