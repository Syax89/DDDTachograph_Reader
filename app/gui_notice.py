"""The note under computed judgments (P-2b), the Legal notice and "What is not assessed".

Wherever the window shows a judgment it computed and that can read as a legal
one, :class:`AnalysisNote` sits under it: P5-11 ("Indicative only; not a legal
determination.") and the link P2-3. :func:`note_shown` is the one rule that
says where (DDD Normativa, ``testi-avviso-legale.md`` §2): the Reg. (EC) No
561/2006 results of a driver card, the Detailed Speed views (time over a fixed
90 km/h threshold) and a summary that shows the calibration status computed
against today. Nowhere else is a notice shown: no bar under the toolbar any
more (it showed P2-1/P2-2 on every screen until P-2b). One note per screen; it
cannot be closed.

The link opens :class:`NotAssessedWindow`: P2-5b, then what the 561 analysis
does not assess (N1–N14). Help › Legal notice opens :class:`LegalNoticeWindow`.
Every text here was agreed with DDD Normativa (``testi-gui-P2-P5.md``,
``testi-avviso-legale.md``); a change of wording goes through them first.
"""
import tkinter as tk
from tkinter import ttk

from app import gui_regulation as reg
from app.gui_keys import press_on_enter
from app.gui_base import (
    ACCENT,
    FONT_BODY,
    FONT_HEADING,
    FONT_SMALL,
    SURFACE,
    SURFACE_ALT,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    _,
    _px,
)

#: Width of the focus ring around the link, in pixels. It is drawn in the
#: note's colour while the link has no focus, so the focus moves nothing.
FOCUS_RING = 2

#: Keys that follow the link once it has the focus, as on a button.
ACTIVATE_KEYS = ("<Return>", "<KP_Enter>", "<space>")


def link_text():
    """The link to the "What is not assessed" window (P2-3)."""
    return _("What is not assessed ›")


#: The screens that can show a computed judgment (see :func:`note_shown`).
DAILY_ACTIVITIES = "daily_activities"   # the Daily Activities dashboard
DETAILED_SPEED = "detailed_speed"       # the Detailed Speed dashboard
SPEED_DAY = "speed_day"                 # one day's speed chart
SUMMARY = "summary"                     # a summary panel (overview, vehicle)


def note_shown(surface, report=None, calibration=False, daily_rules=False):
    """Whether *surface* gets the note (P5-11 and P2-3): the one rule.

    It follows the screen, not the kind of file (``testi-avviso-legale.md``
    §2, display rules):

    * :data:`DAILY_ACTIVITIES` — with every Reg. 561/2006 result of an
      analysed driver card (*report*): infringements, "To be checked" and
      nothing found ("—", 0) alike; and with the older per-day check
      (*daily_rules*) if a screen ever shows it again.
    * :data:`DETAILED_SPEED`, :data:`SPEED_DAY` — always: their time over
      90 km/h, overspeed events and limit line are judged on a fixed
      threshold.
    * :data:`SUMMARY` — when it shows the calibration status ("EXPIRED …",
      "Due in …"), computed against today (*calibration*).

    Anything else — raw data, the integrity verdict (it has SCOPE_NOTE), a
    vehicle unit's Daily Activities — has no note.
    """
    if surface == DAILY_ACTIVITIES:
        return reg.is_analysed(report) or bool(daily_rules)
    if surface in (DETAILED_SPEED, SPEED_DAY):
        return True
    if surface == SUMMARY:
        return bool(calibration)
    return False


def legal_notice_label():
    """Help › Legal notice, and the title of its window."""
    return _("Legal notice")


def not_official_paragraph():
    """P2-5b: "not official control software", in the link's window."""
    return _("This program is not official control software, and what it shows has "
             "no legal value. The original .ddd download is the reference.")


def legal_notice_paragraphs():
    """The body of the Legal notice window (``testi-avviso-legale.md`` §1.2)."""
    return (
        _("DDD Tachograph Reader is open-source software. It is not official control "
          "software, and what it shows has no legal value: it shows what the program "
          "decoded from the file. The original .ddd download is the reference."),
        _("Where the program judges the data, its result is indicative and is not a "
          "legal determination. Some provisions are not assessed, and unrecorded "
          "periods can make a result indeterminate (“To be checked”)."),
        _("For legal questions, see the official texts on EUR-Lex: Regulation (EC) "
          "No 561/2006 and Regulation (EU) No 165/2014."),
    )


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


class AnalysisNote(tk.Frame):
    """The small note under a computed judgment: P5-11 (*text*) and the link (P2-3).

    9 pt, the type of the KPI captions, which follows the system's scale;
    secondary text and the accent on the window's surface (*background*), all
    above 4.5:1. The sentence wraps to the width it is given, so it is never
    cut. The link is a keyboard control (Tab, Enter, keypad Enter, Space) and
    calls *on_link*; its text is its name. The note has no close button: it
    belongs to the results.
    """

    def __init__(self, parent, text, on_link, background=SURFACE):
        super().__init__(parent, background=background)
        self._on_link = on_link
        self.text = tk.Label(self, text=text, font=FONT_SMALL, foreground=TEXT_SECONDARY,
                             background=background, justify=tk.LEFT, anchor=tk.W)
        self.text.pack(side=tk.LEFT, anchor=tk.W)
        self.link = tk.Label(
            self, text=link_text(), font=FONT_SMALL + ("underline",), foreground=ACCENT,
            background=background, cursor="hand2", takefocus=1,
            highlightthickness=FOCUS_RING, highlightcolor=ACCENT,
            highlightbackground=background)
        self.link.pack(side=tk.LEFT, anchor=tk.W, padx=(_px(6), 0))
        self.link.bind("<Button-1>", self._follow)
        for sequence in ACTIVATE_KEYS:
            self.link.bind(sequence, self._follow)
        self.bind("<Configure>", self._rewrap)

    def _follow(self, _event=None):
        self._on_link()
        return "break"

    def _rewrap(self, event):
        """Wrap the sentence in the width the link leaves free."""
        free = event.width - self.link.winfo_reqwidth() - _px(6) - 2 * FOCUS_RING
        self.text.configure(wraplength=max(_px(120), free))


class _NoticeWindow(tk.Toplevel):
    """A read-only text window over the main window; one of each kind at a time.

    Escape or Close shut it; :meth:`show` lifts the open one instead of
    stacking a copy.
    """

    _open_window: "_NoticeWindow | None" = None

    def __init__(self, parent, title):
        super().__init__(parent)
        type(self)._open_window = self
        self.title(title)
        self.transient(parent)
        self.configure(background=SURFACE_ALT)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.body = tk.Frame(self, background=SURFACE_ALT, padx=_px(18), pady=_px(16))
        self.body.pack(fill=tk.BOTH, expand=True)
        self.close_button = press_on_enter(
            ttk.Button(self.body, text=_("Close"), command=self._on_close))
        self.close_button.pack(side=tk.BOTTOM, anchor=tk.E, pady=(_px(12), 0))

    def _text(self, height):
        frame = tk.Frame(self.body, background=SURFACE_ALT)
        frame.pack(fill=tk.BOTH, expand=True)
        text = tk.Text(frame, wrap=tk.WORD, font=FONT_BODY, width=72, height=height,
                       foreground=TEXT_PRIMARY, background=SURFACE_ALT,
                       relief=tk.FLAT, borderwidth=0, highlightthickness=0,
                       padx=0, pady=0, cursor="arrow", takefocus=0)
        scrollbar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, _px(8)))
        text.tag_configure("title", font=FONT_HEADING)
        text.tag_configure("item", spacing1=_px(8), lmargin1=0, lmargin2=0)
        return text

    def _finish(self, parent):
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
        if type(self)._open_window is self:
            type(self)._open_window = None
        self.destroy()

    @classmethod
    def show(cls, parent):
        """Open the one window of this kind (lifting the open one)."""
        existing = cls._open_window
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    existing.focus_force()
                    return existing
            except tk.TclError:                 # a Tk interpreter that is gone
                pass
            cls._open_window = None
        return cls(parent)


class NotAssessedWindow(_NoticeWindow):
    """P2-5b, then what the 561 analysis does not assess (N1–N14).

    Opened from the note's link (P2-3) and from the Legal notice window.
    """

    _open_window: "_NoticeWindow | None" = None

    def __init__(self, parent):
        super().__init__(parent, _("What this analysis does not assess"))
        self.list = self._text(24)
        self.list.insert(tk.END, not_official_paragraph() + "\n")
        self.list.insert(tk.END, _(
            "The program checks the driving and rest limits of Regulation (EC) No "
            "561/2006 on the data recorded on the driver card. It does not assess "
            "the points below. Where one of them could change a result, the result "
            "is shown as “To be checked”, not as an infringement."), ("item",))
        for title, sentence in not_assessed_items():
            self.list.insert(tk.END, "\n")
            self.list.insert(tk.END, title, ("title", "item"))
            self.list.insert(tk.END, " " + sentence, ("item",))
        self.list.configure(state=tk.DISABLED)
        self._finish(parent)


class LegalNoticeWindow(_NoticeWindow):
    """Help › Legal notice: the full notice, then the link to what is not assessed."""

    _open_window: "_NoticeWindow | None" = None

    def __init__(self, parent):
        super().__init__(parent, legal_notice_label())
        self.link = tk.Label(
            self.body, text=link_text(), font=FONT_BODY + ("underline",),
            foreground=ACCENT, background=SURFACE_ALT, cursor="hand2", takefocus=1,
            highlightthickness=FOCUS_RING, highlightcolor=ACCENT,
            highlightbackground=SURFACE_ALT)
        self.link.pack(side=tk.BOTTOM, anchor=tk.W, pady=(_px(8), 0))
        for sequence in ACTIVATE_KEYS + ("<Button-1>",):
            self.link.bind(sequence, lambda _e: (show_not_assessed(parent), "break")[1])
        self.text = self._text(10)
        for i, paragraph in enumerate(legal_notice_paragraphs()):
            self.text.insert(tk.END, ("\n" if i else "") + paragraph, ("item",) if i else ())
        self.text.configure(state=tk.DISABLED)
        self._finish(parent)


def show_not_assessed(parent):
    """Open the one "What is not assessed" window (lifting the open one)."""
    return NotAssessedWindow.show(parent)


def show_legal_notice(parent):
    """Open the one Legal notice window (lifting the open one)."""
    return LegalNoticeWindow.show(parent)
