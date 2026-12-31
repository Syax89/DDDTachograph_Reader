"""``TachoExplorer`` — integrity verdict, warning banner and the status bar.

Methods moved unchanged out of ``app/gui.py``; ``TachoExplorer`` inherits them
from :class:`StatusMixin`. Names the test-suite replaces on ``app.gui`` are read
through ``_live`` (see ``app.gui_base._LiveGuiNames``).
"""
from app.gui_base import (  # noqa: F401
    ACTIVE_BG,
    CAUTION,
    DANGER,
    DASHBOARD_TOOLTIP_BG,
    FONT_SMALL,
    GEN_COLORS,
    MUTED,
    SURFACE,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    VERDICT_CORRUPT,
    VERDICT_PARTIAL,
    VERDICT_VERIFIED,
    WARNING,
    _,
    _BADGE_WORDS,
    _WARN_POLL_MS,
    __version__,
    _bring_to_front,
    _elide_to_width,
    _envelope_notice,
    _header_notice,
    _icon,
    _integrity_bullets,
    _live,
    _pack_padx,
    _px,
    _right_padding,
    integrity_verdict,
    load_trace,
    os,
    tk,
    tkfont,
)
from app.i18n import ngettext
from app.integrity_findings import (
    CATEGORY_INCOMPLETE,
    CATEGORY_MISMATCH,
    CATEGORY_UNCHECKED,
    KIND_INCOMPLETE,
    KIND_MISMATCH,
    KIND_REVOKED,
    KIND_UNCHECKED,
    category_label,
    integrity_findings,
    signature_category,
)


#: The kinds of problem, defined with the verdict they make
#: (:mod:`app.integrity_findings`).
_KIND_INCOMPLETE = KIND_INCOMPLETE
_KIND_MISMATCH = KIND_MISMATCH
_KIND_UNCHECKED = KIND_UNCHECKED
_KIND_REVOKED = KIND_REVOKED


def _integrity_message(header, kinds, bullets):
    """The integrity warning: plain sentences first, the technical list last.

    One sentence per kind of problem found, in a fixed order, then the scope
    note (a technical check, not an official one), then the technical bullets
    under their own label. The bullets keep their English diagnostic wording
    (sections, EFs, TREPs), as every catalog header states for parser
    diagnostics; the sentences above them are what a fleet manager reads.
    The wording of the signature sentences and of the note was agreed with
    the compliance review: a certificate chain that does not validate is
    "could not be checked", never "altered".
    """
    plain = []
    if _KIND_INCOMPLETE in kinds:
        plain.append(_("Part of the file could not be read or is missing. "
                       "The data shown may be incomplete."))
    if _KIND_MISMATCH in kinds:
        plain.append(_("Some data does not match its digital signature: it may "
                       "have been altered or damaged after it was downloaded, "
                       "or this reader may not handle it correctly. Do not rely "
                       "on it without checking the original download."))
    if _KIND_UNCHECKED in kinds:
        plain.append(_("Some digital signatures could not be checked, so this "
                       "reader cannot confirm that the data is authentic."))
    if _KIND_REVOKED in kinds:
        plain.append(_("A certificate in the signature chain is on the list of "
                       "revoked certificates built into this program. A revoked "
                       "certificate does not by itself mean that the data is "
                       "false, and the program does not know the date of the "
                       "revocation, so it cannot tell whether the file was "
                       "signed before or after it."))
    parts = plain + [
        _("This is a technical check made by this program, not an official or "
          "legal verification. Certificate revocation is checked only against "
          "the list built into this version of the program, which may be out "
          "of date."),
        _("Technical details:") + "\n" + "\n".join(bullets),
    ]
    return header + "\n\n".join(parts)


class StatusMixin:
    """Integrity verdict, warning banner and the status bar."""

    def _check_integrity(self, data, path):
            """Warn the user when a file shows signs of corruption or data loss."""
            # The kinds of problem (for the plain sentences put above the
            # technical list, see _integrity_message) and the bullets come
            # from the same function as the verdict label, so the two agree.
            kinds, warnings, notices = integrity_findings(data)
            bullets = warnings + notices

            self._integrity_warnings = bullets
            self._integrity_notices = notices
            self._integrity_kinds = kinds
            self._integrity_file = os.path.basename(path)
            if warnings:
                self.integrity_banner.config(
                    text=ngettext("{count} integrity warning \u2014 click for details",
                                  "{count} integrity warnings \u2014 click for details",
                                  len(warnings)).format(count=len(warnings)),
                    foreground=WARNING, takefocus=True, background=SURFACE,
                    image=_icon("status-warning", 16, self.integrity_banner) or "")
                header = _("The file may be incomplete or corrupted.\n\n{filename}\n\n").format(
                    filename=os.path.basename(path))
                self._warn_when_idle(_("File Integrity Warning"),
                                     _integrity_message(header, kinds, bullets))
            elif notices:
                # Nothing is wrong with the file: it is a card image relayed
                # through the vehicle unit, which other tools report as corrupt.
                # Neutral wording and a neutral icon already used elsewhere (the
                # File Info document mark) — never the warning triangle.
                self.integrity_banner.config(
                    text=ngettext("{count} note \u2014 click for details",
                                  "{count} notes \u2014 click for details",
                                  len(notices)).format(count=len(notices)),
                    foreground=MUTED, takefocus=True, background=SURFACE,
                    image=_icon("file-info", 16, self.integrity_banner) or "")
                header = _("Note about this file.\n\n{filename}\n\n").format(
                    filename=os.path.basename(path))
                self._warn_when_idle(_("File Note"), header + "\n".join(bullets),
                                     kind="showinfo")
            else:
                # Valid file: no green tick, no banner — the absence of a warning
                # is the "all good" signal. The image is cleared with the text: a
                # label keeps the image it was configured with, and a lone warning
                # triangle over an empty label is a warning about nothing. An empty
                # banner also leaves the tab chain, and loses the focus tint a
                # previous file's warnings may have left on it.
                self._release_banner_focus()
                self.integrity_banner.config(text="", image="", takefocus=False,
                                             background=SURFACE)

    def _warn_when_idle(self, title, message, kind="showwarning"):
        """Show a warning box, but never while a file is still being opened.

        The box is modal. Opened from inside the render, it froze the window in
        its busy state — progress bar running, Open and Export disabled, the pane
        still on its "Loading…" placeholder — until the box was closed; when it
        opened behind the window (after a drag & drop from another application)
        the program looked stuck loading for good. Deferred to the idle loop it
        appears over a finished window, with the file already on screen.

        The wait is a *timer*, and that is the difference between a box on the
        owner's macOS build and no box at all. An idle callback is not a quiet
        place to park: ``update_idletasks()`` — the pump of the macOS render —
        runs the whole idle queue, re-armed callbacks included, so an idle
        ``_warn_when_idle`` fires *during* the render, sees the flags still set,
        and re-arms itself inside the same drain; each of those re-entries can
        also be swallowed by a Tk that is mid-redraw, and a queue that is busy
        for the whole render is a queue the notice can be lost in. A 50 ms timer
        cannot run inside an idle drain and leaves the box where it belongs:
        after the render has finished, with nothing left to re-enter.

        Before the box opens the window is flushed and raised
        (:func:`_bring_to_front`), because a modal box parented to a window that
        is still unmapped, behind the browser or not yet laid out can open where
        nobody sees it — and the notice is worth nothing if it is not on screen.
        """
        if self._parsing or self._rendering:
            if not self._destroyed:
                self.after(_WARN_POLL_MS, self._warn_when_idle, title, message, kind)
            return
        _bring_to_front(self)
        with load_trace.dialog(kind, title):
            getattr(_live.messagebox, kind)(title, message)

    def _activate_integrity_banner(self):
        """Return/space on the banner: the same dialog a click opens."""
        if self.integrity_banner.cget("text"):
            self._show_integrity_details()
        return "break"

    def _release_banner_focus(self):
        """Keyboard focus must not stay on a banner that has just been emptied."""
        try:
            if self.focus_get() is self.integrity_banner:
                self.tree.focus_set()
        except Exception:             # popdown Tk cannot name, or a half-built window
            pass

    def _on_banner_focus_in(self, _event=None):
        """Draw the banner's keyboard focus without losing its text's contrast.

        The status bar is a sunken frame, so a focus *ring* would move the
        label by a pixel; a filled background marks the focused control
        without touching the layout. The tint is the palette's own active-
        background colour, and it is dark enough to be seen, which is exactly
        why the warning orange (4.7:1 on the bar, 4.0:1 on the tint) gives way
        to the body foreground while the control has focus. The words and the
        warning icon do not change.
        """
        self.integrity_banner.configure(background=ACTIVE_BG,
                                       foreground=TEXT_PRIMARY)

    def _on_banner_focus_out(self, _event=None):
        self.integrity_banner.configure(background=SURFACE, foreground=WARNING)

    def _show_integrity_details(self):
        """Show the collected integrity warnings on demand (banner click).

        A file whose only bullet is the transfer-header note is not announced as a
        warning: it gets the neutral title, header and icon level.
        """
        bullets = getattr(self, "_integrity_warnings", None) or []
        notices = getattr(self, "_integrity_notices", None) or []
        if not bullets:
            _live.messagebox.showinfo(
                _("File Integrity"),
                _("{filename}\n\nNo integrity issues detected.").format(
                    filename=getattr(self, "_integrity_file", "")))
            return
        if not [bullet for bullet in bullets if bullet not in notices]:
            header = _("Note about this file.\n\n{filename}\n\n").format(
                filename=getattr(self, "_integrity_file", ""))
            _live.messagebox.showinfo(_("File Note"), header + "\n".join(bullets))
            return
        header = _("The file may be incomplete or corrupted.\n\n{filename}\n\n").format(
            filename=getattr(self, "_integrity_file", ""))
        _live.messagebox.showwarning(
            _("File Integrity Warning"),
            _integrity_message(header, getattr(self, "_integrity_kinds", None) or set(),
                               bullets))

    def _update_top_bar(self, data):
        """Refresh filename, generation badge and status badge."""
        meta = data.get("metadata", {})
        gen = meta.get("generation", "Unknown")
        self.lbl_file.config(text=os.path.basename(self.current_file))
        self.lbl_gen.config(text=f"\u25cf {gen}",
                            foreground=GEN_COLORS.get(gen, GEN_COLORS["Unknown"]))
        self._update_status_badge(data)

    def _integrity_label(self, data):
        """The signature verdict in words, for the top bar, File Info and overview.

        One of four labels (:data:`app.integrity_findings.CATEGORY_LABELS`),
        built from the same kinds of problem as the integrity window's plain
        sentences, so the label and the window always say the same thing. The
        detailed technical reason is a bullet of that window. Uses no instance
        state: tests call it as ``StatusMixin._integrity_label(None, data)``.
        """
        return category_label(signature_category(data))

    def _update_status_badge(self, data):
        """Compose the colour-coded verdict label. Only problems are shown;
        a verified file displays no badge (its absence is the OK signal)."""
        category = signature_category(data)
        # The badge is a status *icon* plus its words: the four status glyphs of
        # the commissioned set are told apart by shape (circle/check,
        # triangle/!, circle/cross, circle/?), so the meaning does not hang on
        # the colour alone. One glyph per category: a cross for data that
        # contradict a signature, a triangle for data missing, a question mark
        # for signatures not checked.
        text, color, badge = {
            CATEGORY_MISMATCH: (category_label(category), DANGER, "status-error"),
            CATEGORY_INCOMPLETE: (category_label(category), WARNING, "status-warning"),
            CATEGORY_UNCHECKED: (category_label(category), WARNING, "status-unknown"),
        }.get(category, ("", MUTED, None))

        # An empty image name clears a previous badge: a label keeps the image
        # it was configured with, and a clean file must not inherit the last
        # file's warning icon.
        self._set_status_text(text, _icon(badge, 16, self) if badge else None,
                              foreground=color)
        # Also update the window title with a compact status (problems only).
        # The window title is plain text: it has no icon slot, so it carries the
        # short word for the badge instead of a glyph.
        parts = [f"Tacho Explorer v{__version__}",
                 _BADGE_WORDS.get(badge or "", ""),
                 os.path.basename(self.current_file or "")]
        self.title("  ".join(p for p in parts if p))

    def _set_status_text(self, text, image, foreground=None):
        """Store the whole verdict (and its icon) and show as much as fits."""
        self._status_text = text or ""
        self._status_icon = image
        options = {"text": self._status_text, "image": image or "",
                   "compound": tk.LEFT}
        if foreground is not None:
            options["foreground"] = foreground
        self.lbl_status.config(**options)
        self._fit_status()

    def _status_label_font(self):
        """The font the verdict is drawn with, for measuring it."""
        if self._status_font is None:
            self._status_font = tkfont.Font(font=self.lbl_status.cget("font"))
        return self._status_font

    def _status_available_width(self):
        """How many pixels the verdict may use, with the right-hand block kept.

        Everything here is deliberately independent of the label's current
        text, because the answer decides that text: an elided label is narrower
        than the space it was given, so measuring *its* width would elide it
        again on the next pass, and each pass would find a different number
        (pack squeezes the generation badge out of the bar at one width and
        lets it back in at another — the two widths then oscillate forever).
        So the width is the window's, minus the fixed left block the label
        starts after, minus what the right-hand block *asks* for.
        """
        reserved = 0
        for neighbour in (self.lbl_gen, self.btn_lang, self.btn_help):
            if neighbour is None:        # no Help button on macOS (native menu)
                continue
            try:
                # What it asks for plus the padx it is packed with, on both
                # sides: the badge is packed with padx=8, which is 16 px.
                reserved += neighbour.winfo_reqwidth() + _pack_padx(neighbour)
            except tk.TclError:          # a window that is being torn down
                continue
        # The label's x is relative to the *bar* it is packed in, which is
        # inset by the frame's padding; the window's width is not. Mixing the
        # two overstated the budget by that padding.
        left = self.lbl_status.winfo_rootx() - self.winfo_rootx()
        bar = self.lbl_status.master
        available = (self.winfo_width() - left - reserved
                     - _right_padding(bar))
        # What the label adds around its text (the icon, its gap and the
        # widget's own padding) is read off the label itself: the difference
        # between what it asks for and what its current text measures does not
        # depend on which text that is.
        font = self._status_label_font()
        available -= (self.lbl_status.winfo_reqwidth()
                      - font.measure(self.lbl_status.cget("text")))
        return available

    def _fit_status(self):
        """Show the whole verdict, or as much of it as ends in an ellipsis.

        Runs on every resize of the label and whenever the verdict changes, so
        a longer translation, a narrower window or a new file is reflected
        immediately instead of staying clipped.
        """
        label = self.lbl_status
        if not self._status_text:
            # Nothing to reveal any more: a tip left on screen would describe a
            # file that is no longer loaded.
            self._hide_status_tip()
        if not self._status_text or not isinstance(label, tk.Widget):
            # No window to measure (a stub in a test): the plain text stands.
            return
        if label.winfo_width() <= 1:
            # Not laid out yet — the <Configure> that follows the first pack
            # fits it.
            return
        available = self._status_available_width()
        font = self._status_label_font()
        shown = self._status_text
        if available <= 0:
            # No room at all: keep a mark of the cut, so the label stays
            # something to hover (and reaches its tooltip) instead of blank.
            shown = "\u2026"
        elif font.measure(shown) > available:
            shown = _elide_to_width(shown, font, available)
        if label.cget("text") != shown:
            label.config(text=shown)
            self._hide_status_tip()

    def _show_status_tip(self, _event=None):
        """Reveal the whole verdict when the label had to shorten it."""
        if not self._status_text or self.lbl_status.cget("text") == self._status_text:
            self._hide_status_tip()
            return
        if self._status_tip is None:
            self._status_tip = tk.Label(self, text="", bg=DASHBOARD_TOOLTIP_BG,
                                        relief=tk.SOLID, borderwidth=1,
                                        font=FONT_SMALL, fg=TEXT_SECONDARY,
                                        padx=6, pady=2, justify=tk.LEFT)
        tip = self._status_tip
        tip.config(text=self._status_text, wraplength=_px(420))
        tip.update_idletasks()
        # Under the label, kept inside the window: a tooltip that runs off the
        # right edge would hide the very words it exists to show. Both edges
        # are measured from the window's own origin, because the label's
        # winfo_x/y are relative to the toolbar frame it is packed in.
        x = min(self.lbl_status.winfo_rootx() - self.winfo_rootx(),
                max(0, self.winfo_width() - tip.winfo_reqwidth() - _px(4)))
        y = (self.lbl_status.winfo_rooty() - self.winfo_rooty()
             + self.lbl_status.winfo_height())
        tip.place(x=x, y=y)
        tip.lift()

    def _hide_status_tip(self):
        """Hide the verdict reveal, if one is showing."""
        try:
            if self._status_tip is not None:
                self._status_tip.place_forget()
        except Exception:             # a half-built or torn-down window
            pass
