"""The note under computed judgments (P-2b), the Legal notice and "What is not assessed".

Wherever the window shows a judgment it computed and that can read as a legal
one, :class:`AnalysisNote` sits under it: P5-11 ("Indicative only; not a legal
determination.") and the link P2-3. :func:`note_shown` is the one rule that
says where (DDD Normativa, ``testi-avviso-legale.md`` §2): the Reg. (EC) No
561/2006 results of a driver card, its working-time results, the Detailed Speed views (time over a fixed
90 km/h threshold) and a summary that shows the calibration status computed
against today or the download interval (B06). Nowhere else is a notice shown: no bar under the toolbar any
more (it showed P2-1/P2-2 on every screen until P-2b). One note per screen; it
cannot be closed.

The link opens :class:`NotAssessedWindow`: P2-5b, then what the 561 analysis
does not assess (N1–N14, the border crossings of art. 34(7) and the card-out
gaps of art. 34(3)). Help › Legal notice opens :class:`LegalNoticeWindow`.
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
WORKING_TIME = "working_time"           # the working-time results (Dir. 2002/15/EC)


def note_shown(surface, report=None, calibration=False, download_interval=False):
    """Whether *surface* gets the note (P5-11 and P2-3): the one rule.

    It follows the screen, not the kind of file (``testi-avviso-legale.md``
    §2, display rules):

    * :data:`DAILY_ACTIVITIES` — with every Reg. 561/2006 result of an
      analysed driver card (*report*): infringements, "To be checked" and
      nothing found ("—", 0) alike.
    * :data:`WORKING_TIME` — always: the view exists only for an analysed
      driver card.
    * :data:`DETAILED_SPEED`, :data:`SPEED_DAY` — always: their time over
      90 km/h, overspeed events and limit line are judged on a fixed
      threshold.
    * :data:`SUMMARY` — when it shows the calibration status ("EXPIRED …",
      "Due in …"), computed against today (*calibration*), or the download
      interval past the legal maximum (*download_interval*, B06).

    Anything else — raw data, the integrity verdict (it has SCOPE_NOTE), a
    vehicle unit's Daily Activities — has no note.
    """
    if surface == DAILY_ACTIVITIES:
        return reg.is_analysed(report)
    if surface in (WORKING_TIME, DETAILED_SPEED, SPEED_DAY):
        return True
    if surface == SUMMARY:
        return bool(calibration or download_interval)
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
        download_limits_paragraph(),
    )


def download_limits_paragraph():
    """B06 §2.4: the 28 / 90 / 56 days, the fourth paragraph of the Legal notice.

    A reminder, not a computation: the exports' ``DOWNLOAD_LIMITS_NOTE``, in the
    interface language.
    """
    return _("Download limits: data must be downloaded from a driver card within 28 days "
             "and from a vehicle unit within 90 days, counting only days with a recorded "
             "activity (Regulation (EU) No 581/2010, art. 1 and recital 3). At a roadside "
             "check a driver must be able to show the card and the records of the current "
             "day and the preceding 56 days (Regulation (EU) No 165/2014, art. 36, as "
             "amended by Regulation (EU) 2020/1054, from 31 December 2024).")


def download_interval_label():
    """B06 §2.1: the label of the Summary row."""
    return _("  Download interval")


def download_interval_value(fact):
    """B06 §2.2: one whole sentence per case of ``download_interval_facts``.

    Whole sentences, never words put together: the grammar changes with the
    language. The number stands after a colon, so no language has to make a
    noun agree with it (31 is singular in Russian, 32 is not). The date has the
    Summary's own day format.
    """
    date = f"{fact['previous']:%d/%m/%Y}"
    if fact["kind"] == "calendar":
        return _("Calendar days since the previous download ({date}): {days}. The file "
                 "does not reach back to it, so days with activity cannot be counted: "
                 "no conclusion.").format(days=fact["days"], date=date)
    if fact["what"] == "vu":
        return _("Days with recorded activity since the previous download ({date}): "
                 "{days}; maximum for a vehicle unit: {limit}").format(
                     days=fact["days"], date=date, limit=fact["limit"])
    return _("Days with recorded activity since the previous download ({date}): {days}; "
             "maximum for a driver card: {limit}").format(
                 days=fact["days"], date=date, limit=fact["limit"])


def download_interval_tip():
    """B06 §2.3: shown with the row, on hover and when the row is selected."""
    return _("Measured on the data recorded in this file, not on the actual download "
             "dates: check the company's download records. Regulation (EU) No 581/2010, "
             "art. 1(3) and recital 3: only days with a recorded activity count.")


def download_interval_not_assessed():
    """B06 §2.5: the "What is not assessed" entry, in a group of its own."""
    return (_("Download intervals."),
            _("The program counts the days with a recorded activity after the previous "
              "download recorded in the file. It does not know the actual download "
              "dates, the company's records or the days not in the file; where the file "
              "does not reach back to the previous download, it draws no conclusion."))


def not_assessed_items():
    """``(title, sentence)`` of each point the 561 analysis does not assess."""
    return (
        (_("Two drivers (crew mode)."),
         _("Only the crew mode recorded on the card is read. Whether the driver helped "
           "the one driving and whether the vehicle was moving are not known, and "
           "entries made by hand without the card do not show whether there was a second "
           "driver: results that depend on this are “To be checked”.")),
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
        (_("Country after a border crossing."),
         _("The country to be entered after crossing a border (art. 34(7) of Regulation "
           "(EU) No 165/2014, from 2 February 2022) is not checked: a card does not show "
           "when a border was crossed unless a smart tachograph (version 2) recorded it, "
           "and such a tachograph records the crossing by itself. Version 2 vehicle "
           "units record crossings from 21 August 2023 (Regulation (EU) 2021/1228), "
           "and only version 2 cards (G2.2) can hold that record.")),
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
         _("Weekly working time limits and the recording of other work are not part of "
           "the Regulation (EC) No 561/2006 results. Under Directive 2002/15/EC, the "
           "Working time section reads only the breaks, the weekly hours and the night "
           "limit from the activity on the card; rest periods, derogations, work for "
           "other employers and the employer's records are not assessed.")),
        (_("Unrecorded periods."),
         _("When the card was not inserted, or days are missing, the program never "
           "assumes driving: those periods can only make a result “To be "
           "checked”.")),
        (_("Card out, time not entered."),
         _("When the card was out of the tachograph and a manual entry covers none or "
           "only part of that time (art. 34(3) of Regulation (EU) No 165/2014, from "
           "2 March 2015), an entry may have been due. The program shows the gap only "
           "as a note, never as an infringement and not among the results, because the "
           "card does not show what the driver did. It does not read the gap as rest or "
           "as a break, and applies no tolerance. The card shows the withdrawals but "
           "not the authorisation for them (art. 34(1)); driving without a card and "
           "vehicle-unit data are not assessed.")),
        (_("Vehicle-unit downloads."),
         _("They are not analysed: their data belong to a vehicle and its card "
           "slots, not to one driver.")),
        (_("Week and time zone."),
         # The same words as the core's NOT_MODELLED entry (F05, #100).
         _("Weeks run from Monday 00:00 to Sunday 24:00 in the time zone chosen "
           "for the analysis (UTC, the time the tachograph records, unless "
           "changed). The Regulation does not state a time zone, and the program "
           "does not know which one a check uses: results near the start or end "
           "of a week may differ. The tachograph's own calculations use UTC weeks "
           "(Annex IC of Regulation (EU) 2016/799).")),
        (_("Severity and penalties."),
         _("Infringements are not classified by seriousness and no penalty is "
           "indicated.")),
    )


class AnalysisNote(tk.Frame):
    """The small note under a computed judgment: P5-11 (*text*) and the link (P2-3).

    9 pt, the type of the KPI captions, which follows the system's scale;
    secondary text and the accent on the window's surface (*background*), all
    above 4.5:1. The sentence wraps to the width it is given, so it is never
    cut; a view short of room can put the link under it (:meth:`set_stacked`). The link is a keyboard control (Tab, Enter, keypad Enter, Space) and
    calls *on_link*; its text is its name. The note has no close button: it
    belongs to the results.
    """

    def __init__(self, parent, text, on_link, background=SURFACE):
        super().__init__(parent, background=background)
        self._on_link = on_link
        self.stacked = False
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

    def _beside(self, width):
        """The width the link leaves free for the sentence."""
        free = width - self.link.winfo_reqwidth() - _px(6) - 2 * FOCUS_RING
        return max(_px(120), free)

    def _rewrap(self, event):
        """Wrap the sentence in the width it has."""
        self.text.configure(
            wraplength=event.width if self.stacked else self._beside(event.width))

    def heights(self, width):
        """Height at *width* with the link beside the sentence, and under it."""
        probe = tk.Label(self, text=self.text.cget("text"), font=self.text.cget("font"),
                         justify=tk.LEFT, wraplength=self._beside(width))
        probe.update_idletasks()
        beside = max(probe.winfo_reqheight(), self.link.winfo_reqheight())
        probe.configure(wraplength=width)
        probe.update_idletasks()
        under = probe.winfo_reqheight() + self.link.winfo_reqheight()
        probe.destroy()
        return beside, under

    def set_stacked(self, stacked):
        """Put the link under the sentence, or back beside it."""
        if stacked == self.stacked:
            return
        self.stacked = stacked
        side = tk.TOP if stacked else tk.LEFT
        self.text.pack_configure(side=side)
        self.link.pack_configure(side=side, padx=0 if stacked else (_px(6), 0))
        width = self.winfo_width()
        if width > 1:
            self.text.configure(wraplength=width if stacked else self._beside(width))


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
    """P2-5b, then what the analysis does not assess (N1–N14, border crossings).

    Opened from the note's link (P2-3) and from the Legal notice window.
    """

    _open_window: "_NoticeWindow | None" = None

    def __init__(self, parent):
        super().__init__(parent, _("What this analysis does not assess"))
        self.list = self._text(24)
        self.list.insert(tk.END, not_official_paragraph() + "\n")
        # B06: a general opening, since the list is not only about 561 any more.
        self.list.insert(tk.END, _("The program does not assess the points below."),
                         ("item",))
        self.list.insert(tk.END, "\n")
        self.list.insert(tk.END, _(
            "The program checks the driving and rest limits of Regulation (EC) No "
            "561/2006 on the data recorded on the driver card. Where one of the "
            "points below could change a result, the result is shown as “To be "
            "checked”, not as an infringement."), ("item",))
        for title, sentence in not_assessed_items():
            self.list.insert(tk.END, "\n")
            self.list.insert(tk.END, title, ("title", "item"))
            self.list.insert(tk.END, " " + sentence, ("item",))
        # B06: the last point, the only one that is not about 561.
        title, sentence = download_interval_not_assessed()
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


class CardGapsWindow(_NoticeWindow):
    """The periods with the card out and no manual entry (art. 34(3)): the explanation, then one line each.

    Opened from the note in the status bar. Information the card gives, not a
    result: it is in no count. The list scrolls.
    """

    _open_window: "_NoticeWindow | None" = None

    def __init__(self, parent, report):
        super().__init__(parent, reg.card_gap_note_short(report) or "")
        lines = reg.card_gap_lines(report)
        self.list = self._text(min(len(lines) + 4, 18))
        self.list.insert(tk.END, reg.card_gap_explanation(report) or "")
        for line in lines:
            self.list.insert(tk.END, "\n" + line, ("item",))
        self.list.configure(state=tk.DISABLED)
        # The explanation wraps, in some languages over many rows: size the box by the rows
        # it really takes, so the first period is in view; a long list scrolls.
        try:
            self.update_idletasks()
            rows = self.list.count("1.0", "end-1c", "displaylines")
            rows = int(rows[0]) if rows else len(lines) + 1
            self.list.configure(height=max(4, min(rows + 1, 18)))
        except (tk.TclError, TypeError, ValueError):
            pass
        self._finish(parent)


def show_card_gaps(parent, report):
    """Open the one window of the card-out periods (lifting the open one)."""
    existing = CardGapsWindow._open_window
    if existing is not None:
        try:
            existing.destroy()
        except tk.TclError:
            pass
        CardGapsWindow._open_window = None
    return CardGapsWindow(parent, report)


def show_not_assessed(parent):
    """Open the one "What is not assessed" window (lifting the open one)."""
    return NotAssessedWindow.show(parent)


def show_legal_notice(parent):
    """Open the one Legal notice window (lifting the open one)."""
    return LegalNoticeWindow.show(parent)
