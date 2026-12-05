"""The legal-notice bar (A05) and the "What is not assessed" window.

The bar sits under the toolbar and is always shown: the program is not
official control software, whatever file is open. It has two texts:

* the base one (P2-1), while the window shows no Regulation (EC) No 561/2006
  result: a vehicle-unit file, no file, or the 561 analysis switched off;
* the analysis one (P2-2), while 561 results are on screen
  (:meth:`LegalNoticeBar.show_analysis`).

Its link opens :class:`NotAssessedWindow`: what the 561 analysis does not
assess (N1–N14). Every text here was agreed with DDD Normativa
(``testi-gui-P2-P5.md``); a change of wording goes through them first.
"""
import tkinter as tk
from tkinter import ttk

from app.gui_base import (
    ACCENT,
    BORDER,
    FONT_BODY,
    FONT_HEADING,
    LINK_BUTTON_BG,
    SURFACE_ALT,
    TEXT_PRIMARY,
    _,
    _px,
)

#: Width of the focus ring around the link, in pixels. It is drawn in the
#: bar's colour while the link has no focus, so the focus moves nothing.
FOCUS_RING = 2

#: Keys that follow the link once it has the focus, as on a button.
ACTIVATE_KEYS = ("<Return>", "<KP_Enter>", "<space>")


def notice_text(analysis_shown):
    """The bar's text: P2-2 with 561 results on screen, P2-1 otherwise."""
    if analysis_shown:
        return _("Indicative analysis of the recorded tachograph data only; not a "
                 "legal determination and not official control software. Some "
                 "provisions of Regulation (EC) No 561/2006 are not assessed, and "
                 "unrecorded periods can make a result indeterminate.")
    return _("Not official control software: what is shown here has no legal "
             "value. The original .ddd download is the reference.")


def not_assessed_items():
    """``(title, sentence)`` of each point the 561 analysis does not assess."""
    return (
        (_("Two drivers (crew mode)."),
         _("The 9 h daily rest within 30 h and breaks taken while the other driver "
           "drives are not assessed; in crew-mode periods, break, daily driving and "
           "daily rest results are “To be checked”.")),
        (_("Occasional passenger services."),
         _("The break split into two breaks of at least 15 min each (45 min in "
           "total), the daily rest within 25 h and the weekly rest postponed up to "
           "12 consecutive 24-hour periods depend on the kind of service, which the "
           "card does not record.")),
        (_("Two reduced weekly rests in a row (international goods transport)."),
         _("Allowed when they start outside both the employer's Member State of "
           "establishment and the country of the driver's residence; the card does "
           "not record that context. The four-week condition (four weekly rests, "
           "two of them regular) is checked.")),
        (_("Compensation of reduced weekly rests."),
         _("Whether each reduction was made up en bloc by the end of the third "
           "following week, and attached to a rest of at least 9 h, is not "
           "checked.")),
        (_("Where the rest is taken."),
         _("The card does not record where a rest was taken: whether a regular "
           "weekly rest, or one over 45 h taken as compensation, was spent outside "
           "the vehicle, and whether the driver could return every four weeks to "
           "the employer's operational centre or home.")),
        (_("Ferry and train."),
         _("Access to a sleeper cabin, bunk or couchette, and the conditions for a "
           "regular weekly rest on board, are not recorded. Rests around a recorded "
           "crossing are assessed both with and without the interruptions allowed "
           "(at most two, 1 h in total).")),
        (_("Travel to take charge of a vehicle."),
         _("Time spent travelling to or from a vehicle that is not at home or at "
           "the operating centre is not assessed.")),
        (_("Exceptional departures."),
         _("Exceeding the limits to reach a suitable stopping place, or up to "
           "1 h / 2 h to get home or to the operating centre, needs a reason "
           "written by hand; the card does not hold it.")),
        (_("Exemptions and out-of-scope driving (OUT)."),
         _("National exemptions and exemptions under arts. 13–14 are not "
           "assessed. Driving recorded as OUT is never counted as driving time; "
           "whether it was other work or free time is not known.")),
        (_("Working time."),
         _("Weekly working time limits and the recording of other work are not "
           "assessed.")),
        (_("Unrecorded periods."),
         _("When the card was not inserted, or days are missing, the program never "
           "assumes driving: those periods can only make a result “To be "
           "checked”.")),
        (_("Vehicle-unit downloads."),
         _("They are not analysed: their data belong to a vehicle and its card "
           "slots, not to one driver.")),
        (_("Week and time zone."),
         _("Weeks run from Monday 00:00 to Sunday 24:00 in UTC, the time the "
           "tachograph records; the Regulation does not state a time zone, so "
           "results near the start or end of a week may differ.")),
        (_("Severity and penalties."),
         _("Infringements are not classified by seriousness and no penalty is "
           "indicated.")),
    )


class LegalNoticeBar(tk.Frame):
    """The always-visible notice under the toolbar, with its link.

    *on_link* is called when the link is followed (mouse, Enter, keypad Enter
    or Space): the window opens :class:`NotAssessedWindow`.
    """

    def __init__(self, parent, on_link):
        super().__init__(parent, background=LINK_BUTTON_BG,
                         highlightthickness=1, highlightbackground=BORDER,
                         highlightcolor=BORDER)
        self._on_link = on_link
        self._analysis_shown = False
        pad = _px(8)
        self.icon = tk.Label(self, text="i", font=FONT_HEADING, foreground=ACCENT,
                             background=LINK_BUTTON_BG)
        self.icon.pack(side=tk.LEFT, anchor=tk.N, padx=(pad + _px(4), pad), pady=pad)
        self.link = tk.Label(
            self, text=_("What is not assessed ›"), font=FONT_BODY + ("underline",),
            foreground=ACCENT, background=LINK_BUTTON_BG, cursor="hand2", takefocus=1,
            highlightthickness=FOCUS_RING, highlightcolor=ACCENT,
            highlightbackground=LINK_BUTTON_BG)
        self.link.pack(side=tk.RIGHT, padx=pad, pady=pad)
        self.text = tk.Label(self, text=notice_text(False), font=FONT_BODY,
                             foreground=TEXT_PRIMARY, background=LINK_BUTTON_BG,
                             justify=tk.LEFT, anchor=tk.W)
        self.text.pack(side=tk.LEFT, fill=tk.X, expand=True, pady=pad)

        self.link.bind("<Button-1>", self._follow)
        for sequence in ACTIVATE_KEYS:
            self.link.bind(sequence, self._follow)
        self.bind("<Configure>", self._rewrap)

    @property
    def analysis_shown(self):
        return self._analysis_shown

    def show_analysis(self, shown):
        """P2-2 while 561 results are on screen (*shown*), P2-1 otherwise."""
        self._analysis_shown = bool(shown)
        self.text.configure(text=notice_text(self._analysis_shown))

    def _follow(self, _event=None):
        self._on_link()
        return "break"

    def _rewrap(self, event):
        """Wrap the text in the width the icon and the link leave free."""
        free = (event.width - self.icon.winfo_reqwidth() - self.link.winfo_reqwidth()
                - _px(48))
        self.text.configure(wraplength=max(_px(200), free))


class NotAssessedWindow(tk.Toplevel):
    """What the 561 analysis does not assess (N1–N14), opened from the bar.

    One window at a time, like Help: following the link again lifts it.
    Escape or Close shut it.
    """

    _open_window = None  # type: "NotAssessedWindow | None"

    def __init__(self, parent):
        super().__init__(parent)
        NotAssessedWindow._open_window = self
        self.title(_("What this analysis does not assess"))
        self.transient(parent)
        self.configure(background=SURFACE_ALT)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        body = tk.Frame(self, background=SURFACE_ALT, padx=_px(18), pady=_px(16))
        body.pack(fill=tk.BOTH, expand=True)
        self.close_button = ttk.Button(body, text=_("Close"), command=self._on_close)
        self.close_button.pack(side=tk.BOTTOM, anchor=tk.E, pady=(_px(12), 0))

        frame = tk.Frame(body, background=SURFACE_ALT)
        frame.pack(fill=tk.BOTH, expand=True)
        self.list = tk.Text(frame, wrap=tk.WORD, font=FONT_BODY, width=72, height=24,
                            foreground=TEXT_PRIMARY, background=SURFACE_ALT,
                            relief=tk.FLAT, borderwidth=0, highlightthickness=0,
                            padx=0, pady=0, cursor="arrow", takefocus=0)
        scrollbar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self.list.yview)
        self.list.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.list.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, _px(8)))
        self.list.tag_configure("title", font=FONT_HEADING)
        self.list.tag_configure("item", spacing1=_px(8), lmargin1=0, lmargin2=0)
        self.list.insert(tk.END, _(
            "The program checks the driving and rest limits of Regulation (EC) No "
            "561/2006 on the data recorded on the driver card. It does not assess "
            "the points below. Where one of them could change a result, the result "
            "is shown as “To be checked”, not as an infringement."))
        for title, sentence in not_assessed_items():
            self.list.insert(tk.END, "\n")
            self.list.insert(tk.END, title, ("title", "item"))
            self.list.insert(tk.END, " " + sentence, ("item",))
        self.list.configure(state=tk.DISABLED)

        self.bind("<Escape>", lambda _event: self._on_close())
        self._centre_on(parent)
        self.close_button.focus_set()

    def _centre_on(self, parent):
        """Place the window over *parent*, never off screen."""
        try:
            self.update_idletasks()
            width, height = self.winfo_reqwidth(), self.winfo_reqheight()
            x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
            y = parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 4)
            self.geometry(f"+{max(0, x)}+{max(0, y)}")
        except tk.TclError:                     # no geometry yet: let Tk place it
            pass

    def _on_close(self):
        if NotAssessedWindow._open_window is self:
            NotAssessedWindow._open_window = None
        self.destroy()


def show_not_assessed(parent):
    """Open the one "What is not assessed" window (lifting the open one)."""
    existing = NotAssessedWindow._open_window
    if existing is not None:
        try:
            if existing.winfo_exists():
                existing.lift()
                existing.focus_force()
                return existing
        except tk.TclError:                     # a Tk interpreter that is gone
            pass
        NotAssessedWindow._open_window = None
    return NotAssessedWindow(parent)
