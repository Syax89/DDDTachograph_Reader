"""``TachoExplorer`` — the working-time views (Directive 2002/15/EC).

The data and the texts are in :mod:`app.gui_working_time` (no Tk); this mixin
draws the two views and the panel that explains the selected result.

A short window, or a large display scale, does not leave room for the sentence
under the title, the panel and the table together: the table keeps at least two
whole rows, and the explanation moves to a window of its own, opened by a button
on the filter row. A tree label of this section that the pane cuts is shown in
full in a tip, for the keyboard as for the pointer.
"""
from app import gui_working_time as view
from app.gui_base import (
    ACCENT,
    BORDER,
    DANGER,
    DASHBOARD_TOOLTIP_BG,
    FONT_BODY,
    FONT_HEADING,
    FONT_TITLE,
    SURFACE_ALT,
    SURFACE_RAISED,
    TEXT_PRIMARY,
    WARNING,
    _,
    _icon,
    _px,
    _ui_scale,
    tk,
    tkfont,
    ttk,
)
from app.gui_keys import press_on_enter
from app.gui_notice import WORKING_TIME, _NoticeWindow, note_shown
from core.analysis import working_time as wt

#: Lines of the explanation panel: a short window keeps the table's rows.
PANEL_LINES = 7
PANEL_COMPACT_LINES = 3
#: Table height under which the panel is compact (pixels at 96 DPI).
COMPACT_BELOW = 520
#: Whole rows the table keeps before anything else gets room.
MIN_ROWS = 2


def _tag_statuses(text):
    """The tags :func:`_write_explanation` writes with."""
    text.tag_configure(wt.STATUS_INFRINGEMENT, font=FONT_HEADING, foreground=DANGER)
    text.tag_configure(wt.STATUS_INDETERMINATE, font=FONT_HEADING, foreground=WARNING)
    text.tag_configure("body", spacing1=_px(2))
    text.tag_configure("gap", spacing1=_px(8))


def _write_explanation(text, report, finding):
    """The selected result, then what holds for all of them."""
    if finding is None:
        text.insert(tk.END, view.nothing_found(), ("body",))
    else:
        heading = f"{view.status_text(finding['status'])} · {view.rule_name(finding['rule'])}"
        text.insert(tk.END, heading, (finding["status"],))
        text.insert(tk.END, "\n" + view.explanation(finding), ("body",))
    for i, line in enumerate(view.about(report)):
        text.insert(tk.END, "\n" + line, ("body",) if i else ("body", "gap"))


class WorkingTimeWindow(_NoticeWindow):
    """The explanation, for a window that has no room for it under the table.

    *write* puts the text into the box. The window is no larger than the main
    one, the list scrolls, and Tab reaches it.
    """

    _open_window: "_NoticeWindow | None" = None

    def __init__(self, parent, title, write):
        super().__init__(parent, title)
        font = tkfont.Font(font=FONT_BODY)
        width = int(parent.winfo_width() * 0.8) // max(1, font.measure("0"))
        height = int(parent.winfo_height() * 0.55) // max(1, font.metrics("linespace"))
        self.text = self._text(max(4, min(height, 18)))
        self.text.configure(width=max(24, min(width, 72)), takefocus=1,
                            highlightthickness=_px(1), highlightcolor=ACCENT,
                            highlightbackground=SURFACE_ALT)
        _tag_statuses(self.text)
        write(self.text)
        self.text.configure(state=tk.DISABLED)
        self._finish(parent)


class WorkingTimeMixin:
    """The working-time section: results, weeks and the explanation panel."""

    def _populate_working_time(self, data):
        # Tree node -> the note of its table (``None``: the results, which make their own).
        self._working_time_sections = {}
        self._hide_working_time_tip()
        report = view.analyse(data)
        if report is None:
            return
        columns, rows = view.result_table(report)
        node = self.tree.insert("", tk.END, text=view.section_title(),
                                image=_icon("date-range", 16, self.tree) or "")
        self._payloads[node] = ("__working_time__", report, columns, rows)
        self._section_notes[node] = view.section_note(report)
        self._working_time_sections[node] = None
        columns, rows = view.week_table(report)
        child = self._add_section(node, view.weeks_title(), columns, rows,
                                  note=view.section_note())
        self._working_time_sections[child] = view.section_note()
        if report["night_across_days"]:
            columns, rows = view.night_table(report)
            child = self._add_section(node, view.night_title(report), columns, rows,
                                      note=view.night_note(report))
            self._working_time_sections[child] = view.night_note(report)
            # Open, so that the periods left out of the results are in sight.
            self.tree.item(node, open=True)
        self._bind_working_time()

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
            self._show_judgment_note(self.table).bind(
                "<Configure>", self._schedule_working_time_fit, add="+")
        self._start_working_time_layout(
            view.section_note(report),
            view.summary_line(report) if rows else view.nothing_found(),
            view.section_title(), view.section_short_title(), len(rows))

    def _show_working_time_section(self, iid):
        """The table of the weeks or of the periods across days: the same room rule."""
        note = self.__dict__.get("_working_time_sections", {}).get(iid)
        if note is None:
            return
        self._start_working_time_layout(note, "", self.table.title_lbl.cget("text"), None,
                                        len(self.table.tv.get_children("")))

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
        _tag_statuses(text)
        text.bind("<Configure>", self._schedule_working_time_fit, add="+")
        self._working_time_frame = frame
        self._working_time_text = text

    def _fill_working_time_panel(self, finding):
        text = self.__dict__.get("_working_time_text")
        report = self.__dict__.get("_working_time_report")
        if text is None or report is None:
            return
        self._working_time_finding = finding
        text.configure(state=tk.NORMAL)
        text.delete("1.0", tk.END)
        _write_explanation(text, report, finding)
        text.configure(state=tk.DISABLED)
        text.yview_moveto(0)
        self._schedule_working_time_fit()

    # ── room ────────────────────────────────────────────────────────────
    def _bind_working_time(self):
        """Once per window: ``unbind`` would take the other bindings with it."""
        if self.__dict__.get("_working_time_bound"):
            return
        self._working_time_bound = True
        self.table.bind("<Configure>", self._schedule_working_time_fit, add="+")
        for sequence, handler in (
                ("<<TreeviewSelect>>", self._schedule_working_time_tip),
                ("<FocusIn>", self._schedule_working_time_tip),
                ("<FocusOut>", self._hide_working_time_tip),
                ("<Escape>", self._hide_working_time_tip),
                ("<ButtonPress>", self._hide_working_time_tip),
                ("<MouseWheel>", self._hide_working_time_tip),
                ("<Motion>", self._hover_working_time_tip),
                ("<Leave>", self._hide_working_time_tip)):
            self.tree.bind(sequence, handler, add="+")

    def _start_working_time_layout(self, full_note, short_note, title, short_title, rows):
        button = ttk.Button(self.table.filt_bar, text=_("Explanation") + " ›",
                            command=self._open_working_time_window)
        self._working_time_button = press_on_enter(button)
        self._working_time_layout = (full_note, short_note, title, short_title, rows)
        self._fit_working_time()

    def _schedule_working_time_fit(self, _event=None):
        if (self.__dict__.get("_working_time_layout") is not None
                and self.__dict__.get("_working_time_fit_id") is None):
            self._working_time_fit_id = self.after_idle(self._fit_working_time)

    def _working_time_note_height(self, note):
        """Height the table's note would take with *note*, packing included."""
        if not note:
            return 0
        probe = ttk.Label(self.table, text=note, justify=tk.LEFT,
                          wraplength=max(_px(200), self.table.winfo_width() - _px(20)))
        probe.update_idletasks()
        height = probe.winfo_reqheight() + 4
        probe.destroy()
        return height

    def _working_time_room(self, rows, filter_height, judgment):
        """Pixels left once the head, the filter, the note under the results
        (*judgment* high) and the table's first rows have theirs."""
        table = self.table
        tv = table.tv
        style = str(tv.cget("style")) or "Treeview"
        row = int(ttk.Style(self).lookup(style, "rowheight")
                  or ttk.Style(self).lookup("Treeview", "rowheight") or 20)
        heading = max(row, tv.winfo_reqheight() - int(str(tv.cget("height"))) * row)
        used = table._head.winfo_reqheight() + 10
        used += filter_height + 4
        if judgment:
            used += judgment + 6
        used += heading + min(rows, MIN_ROWS) * row + table._xsb.winfo_reqheight() + 8
        return table.winfo_height() - used

    def _fit_working_time(self):
        """The note and the panel in the room the table's rows leave; else a button."""
        self._working_time_fit_id = None
        layout = self.__dict__.get("_working_time_layout")
        if layout is None:
            return
        full_note, short_note, title, short_title, rows = layout
        try:
            table = self.table
            table.update_idletasks()
            if table.winfo_height() <= 1 or table.winfo_width() <= 1:
                return
            if short_title:
                wide = tkfont.Font(font=FONT_TITLE).measure(title) + _px(20)
                table.title_lbl.configure(
                    text=short_title if wide > table.winfo_width() else title)
            else:
                # The weeks and the periods across days have no shorter name: two lines.
                table.title_lbl.configure(wraplength=max(_px(200),
                                                         table.winfo_width() - _px(20)))
            button = self._working_time_button
            entry = table.filter_entry.winfo_reqheight()
            text = self.__dict__.get("_working_time_text")
            frame = self.__dict__.get("_working_time_frame")
            note = self.__dict__.get("_judgment_note")
            beside, under = (note.heights(table.winfo_width() - 16)
                             if note is not None else (0, 0))
            need = self._working_time_note_height(full_note)
            if text is not None:
                line = tkfont.Font(font=text.cget("font")).metrics("linespace")
                chrome = frame.winfo_reqheight() - int(text.cget("height")) * line + 8
                need += chrome + PANEL_COMPACT_LINES * line
            spare = self._working_time_room(rows, entry, beside) - need
            if spare >= 0:
                if note is not None:
                    note.set_stacked(False)
                button.pack_forget()
                table.set_note(full_note)
                if text is not None:
                    if not frame.winfo_manager():
                        frame.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=(0, 8),
                                   before=table.tv.master)
                    self._fit_working_time_panel(PANEL_COMPACT_LINES + spare // line)
                return
            if frame is not None:
                frame.pack_forget()
            button.pack(side=tk.RIGHT, padx=(8, 0), before=table.filter_entry)
            filters = max(entry, button.winfo_reqheight())
            short = self._working_time_note_height(short_note)
            stacked = (note is not None and under < beside
                       and self._working_time_room(rows, filters, beside) < short)
            if note is not None:
                note.set_stacked(stacked)
            room = self._working_time_room(rows, filters, under if stacked else beside)
            table.set_note(short_note if short <= room else "")
        except tk.TclError:
            return

    def _fit_working_time_panel(self, limit):
        """Fewer lines on a short window, never more than the text needs or *limit*."""
        text = self._working_time_text
        if text.winfo_width() <= 1:
            return
        compact = self.table.winfo_height() < COMPACT_BELOW * _ui_scale(self)
        pixels = text.count("1.0", "end", "ypixels")
        linespace = tkfont.Font(font=text.cget("font")).metrics("linespace")
        pixels = pixels[0] if isinstance(pixels, tuple) else pixels
        high = PANEL_COMPACT_LINES if compact else PANEL_LINES
        needed = -(-int(pixels) // linespace) if pixels and linespace else high
        height = max(PANEL_COMPACT_LINES, min(high, needed, limit))
        if int(text.cget("height")) != height:
            text.configure(height=height)

    def _open_working_time_window(self):
        """What the panel and the full note say, in a window that scrolls."""
        full_note = self._working_time_layout[0]
        report = self.__dict__.get("_working_time_report")
        finding = self.__dict__.get("_working_time_finding")
        results = self.__dict__.get("_working_time_text") is not None

        def write(text):
            text.insert(tk.END, full_note, ("body",))
            if results:
                text.insert(tk.END, "\n", ("body",))
                _write_explanation(text, report, finding)

        self._close_working_time_window()
        return WorkingTimeWindow(self, self._working_time_layout[2], write)

    def _close_working_time_window(self):
        window = WorkingTimeWindow._open_window
        if window is not None:
            try:
                window._on_close()
            except tk.TclError:
                WorkingTimeWindow._open_window = None

    # ── the tip of a cut tree label ─────────────────────────────────────
    def _schedule_working_time_tip(self, _event=None):
        self.after_idle(self._show_selected_working_time_tip)

    def _show_selected_working_time_tip(self):
        try:
            selected = self.tree.selection()
            if selected and self.focus_get() is self.tree:
                self._show_working_time_tip(selected[0])
            else:
                self._hide_working_time_tip()
        except (tk.TclError, KeyError):   # the window is closing
            return

    def _hover_working_time_tip(self, event):
        iid = self.tree.identify_row(event.y)
        if iid:
            self._show_working_time_tip(iid)
        else:
            self._hide_working_time_tip()

    def _working_time_label_cut(self, iid):
        """Whether the pane shows the label of *iid* only in part."""
        box = self.tree.bbox(iid, "#0")
        if not box:
            return False
        style = ttk.Style(self)
        depth, parent = 0, self.tree.parent(iid)
        while parent:
            depth, parent = depth + 1, self.tree.parent(parent)
        font = tkfont.Font(font=style.lookup("Treeview", "font") or "TkDefaultFont")
        indent = int(float(style.lookup("Treeview", "indent") or 20))
        width = indent * (depth + 1) + font.measure(self.tree.item(iid, "text")) + _px(8)
        image = self.tree.item(iid, "image")
        if image:
            image = image[0] if isinstance(image, (tuple, list)) else image
            width += int(self.tk.call("image", "width", str(image))) + _px(4)
        return box[0] < 0 or box[0] + width > self.tree.winfo_width()

    def _show_working_time_tip(self, iid):
        if (iid not in self.__dict__.get("_working_time_sections", {})
                or not self._working_time_label_cut(iid)):
            self._hide_working_time_tip()
            return
        tip = self.__dict__.get("_working_time_tip")
        if tip is None:
            tip = tk.Label(self, background=DASHBOARD_TOOLTIP_BG, foreground=TEXT_PRIMARY,
                           font=FONT_BODY, justify=tk.LEFT, anchor=tk.W, relief=tk.SOLID,
                           borderwidth=1, padx=_px(6), pady=_px(3))
            self._working_time_tip = tip
        box = self.tree.bbox(iid, "#0")
        x = self.tree.winfo_rootx() - self.winfo_rootx() + _px(8)
        y = self.tree.winfo_rooty() - self.winfo_rooty() + box[1] + box[3] + _px(2)
        tip.configure(text=self.tree.item(iid, "text"),
                      wraplength=max(_px(200), self.winfo_width() - x - _px(24)))
        tip.place(x=x, y=y)
        tip.lift()

    def _hide_working_time_tip(self, _event=None):
        tip = self.__dict__.get("_working_time_tip")
        if tip is not None:
            try:
                tip.place_forget()
            except tk.TclError:
                pass

    def _on_working_time_select(self, _event=None):
        found = self.__dict__.get("_working_time_found") or {}
        for iid in self.table.tv.selection():
            finding = found.get(self.table.row_key(iid))
            if finding:
                self._fill_working_time_panel(finding)
                return

    def _cleanup_working_time_view(self):
        fit_id = self.__dict__.get("_working_time_fit_id")
        if fit_id is not None:
            self.after_cancel(fit_id)
            self._working_time_fit_id = None
        if self.__dict__.get("_working_time_layout") is not None:
            self._working_time_layout = None
            self._close_working_time_window()
            try:
                self.table.title_lbl.configure(wraplength=0)
                self._working_time_button.destroy()
            except tk.TclError:
                pass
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
        self._working_time_finding = None
        self._working_time_found = {}
