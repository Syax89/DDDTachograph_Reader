"""``TachoExplorer`` — the Export menu: PDF, Excel, CSV, JSON, GPX and KML.

Methods moved unchanged out of ``app/gui.py``; ``TachoExplorer`` inherits them
from :class:`ExportMixin`. Names the test-suite replaces on ``app.gui`` are read
through ``_live`` (see ``app.gui_base._LiveGuiNames``).
"""
from app.gui_base import (  # noqa: F401
    BytesEncoder,
    ExportManager,
    _,
    _live,
    json,
    os,
    queue,
    threading,
    tk,
)
from datetime import date

from app.gui_errors import export_error_message, missing_export_message
from core.utils.pseudonymise import PseudonymisationError, pseudonymise
from core.utils.safe_output import atomic_target

#: Exports whose own text (headings, notes, column names) is written in
#: English whatever the window's language: the dialog says so.
ENGLISH_EXPORTS = frozenset({"PDF", "Excel", "CSV"})


def _count(number):
    """``63412`` → ``63 412`` (a no-break space keeps the number on one line)."""
    return f"{number:,}".replace(",", "\u00a0")


def export_done_message(kind, path, row_limits=None, pseudonymised=False):
    """Text of the "Export Complete" dialog.

    *row_limits* is what the export returned: one ``RowLimit`` per section it
    cut at the program's row limit (Excel 50 000, PDF 1 500 rows). Each one is
    named with its counts, so a cut table is not taken for the whole record.
    """
    parts = [_("{kind} saved to:\n{path}").format(kind=kind, path=path)]
    for limit in row_limits or ():
        parts.append(_("The section \u201c{section}\u201d contains the first {exported} "
                       "of {available} rows (the program's limit for {kind}).").format(
                           section=_(limit.section), exported=_count(limit.exported),
                           available=_count(limit.available), kind=kind))
    if pseudonymised:
        parts.append(_("The file is pseudonymised, not anonymised: names, card numbers, "
                       "plates, VIN and serial numbers are replaced by placeholders, but "
                       "dates and activities can still identify a person."))
    if kind in ENGLISH_EXPORTS:
        parts.append(_("The texts in the exported file are in English."))
    return "\n\n".join(parts)


class ExportMixin:
    """The Export menu: PDF, Excel, CSV, JSON, GPX and KML."""

    def _pseudonymising(self):
        """Whether "Pseudonymise personal data" is ticked in the Export menu (F03)."""
        variable = getattr(self, "_pseudonymise_var", None)
        try:
            return bool(variable.get()) if variable is not None else False
        except tk.TclError:
            return False

    def _toggle_pseudonymise(self):
        """Grey out GPX and KML while the option is on: a route identifies a person."""
        state = tk.DISABLED if self._pseudonymising() else tk.NORMAL
        for index in getattr(self, "_map_export_entries", ()):
            self._export_menu.entryconfigure(index, state=state)

    def _export_name(self, extension):
        """The name the save dialog proposes.

        A pseudonymised export does not take the .ddd's name: a download is
        often named after the driver, the card or the plate.
        """
        if self._pseudonymising():
            return f"export_pseudonymised_{date.today():%Y-%m-%d}{extension}"
        return (os.path.splitext(os.path.basename(self.current_file))[0]
                + "_export" + extension)

    def _run_export(self, kind, extension, filetypes, export_fn, requirement=""):
        """Shared export flow: pick the destination, run, report the outcome.

        Refused while a render runs: the destination picker opens a modal dialog,
        which would hold the render (and the busy bar) for as long as the user
        leaves it open — the very freeze the render pump exists to remove. The
        toolbar disables Export for a parse, but the translate-data rebuild
        (:meth:`_refresh_data_text`) leaves it enabled, so the guard is here.
        Like every other busy refusal (Open, drop, the language menu) it is
        silent: the window is busy for a fraction of a second, and the click can
        simply be repeated.

        Refused too while another export runs (E04): the Export menu stayed
        enabled, so a second export could start while the first was writing,
        and the two finished in whichever order — the first poll could report
        the second file as its own and stop the busy bar of the one still
        running. Each export now has its own result queue, and the menu is
        disabled until the running export has reported.
        """
        if self._rendering or self._exporting:
            return
        if not self.current_data:
            return
        if ExportManager is None:
            _live.messagebox.showwarning(
                _("Export Unavailable"), missing_export_message(kind, "", requirement))
            return
        # The busy flag is taken before the picker, not after it: the picker
        # and update_idletasks() both run the event loop, and a second export
        # request delivered there must already be refused (review of #69).
        self._begin_export()
        try:
            path = _live.filedialog.asksaveasfilename(
                defaultextension=extension,
                filetypes=filetypes + [(_("All Files"), "*.*")],
                initialfile=self._export_name(extension))
            if not path:
                self._end_export()
                return
            self._start_export_worker(
                _("Exporting to {kind}\u2026").format(kind=kind),
                kind, requirement, path, lambda data: export_fn(data, path),
                pseudonymised=self._pseudonymising())
        except BaseException:
            self._end_export()
            raise

    def _start_export_worker(self, status_text, kind, requirement, path, write,
                             pseudonymised=False):
        """Show the busy state, start *write(data)* on a worker, poll its result.

        Called with the export flag already held; a failure before the worker
        runs propagates to the caller, which releases the flag. With
        *pseudonymised* the worker writes a pseudonymised copy of the data
        (:func:`core.utils.pseudonymise.pseudonymise`); the copy is made before
        anything is written, so a value it cannot replace leaves no file.
        """
        source = getattr(self, "current_file", None)
        self.status.config(text=status_text)
        self.progress.pack(side=tk.RIGHT)
        self.progress.start(12)
        self.update_idletasks()
        results = queue.Queue()

        # Capture on the main thread: the worker must serialize the data this
        # export was started with, not whatever _parse_done assigns to
        # self.current_data while the worker is running.
        data = self.current_data

        def _worker():
            try:
                # PDF and Excel return the sections they cut (RowLimit list).
                outcome = write(pseudonymise(data, source) if pseudonymised else data)
                results.put((kind, requirement, None, path, outcome))
            except Exception as exc:
                results.put((kind, requirement, exc, path, None))

        def _poll():
            if self._destroyed:
                return
            try:
                kind_err, req, exc, export_path, outcome = results.get_nowait()
            except queue.Empty:
                self.after(50, _poll)
                return
            self._end_export()
            if exc is not None:
                if isinstance(exc, PseudonymisationError):
                    self.status.config(text=_("Export failed"))
                    _live.messagebox.showerror(
                        _("Export Error"),
                        _("The pseudonymised export was not written: a personal value "
                          "could not be replaced. No file was saved."))
                elif isinstance(exc, ImportError):
                    self.status.config(text=_("Export failed"))
                    _live.messagebox.showwarning(
                        _("Export Unavailable"),
                        missing_export_message(kind_err, exc, req))
                else:
                    self.status.config(text=_("Export failed"))
                    _live.messagebox.showerror(
                        _("Export Error"),
                        export_error_message(exc, os.path.basename(export_path), export_path))
            else:
                self.status.config(text=_("Exported: {filename}").format(
                    filename=os.path.basename(export_path)))
                _live.messagebox.showinfo(
                    _("Export Complete"),
                    export_done_message(kind_err, export_path,
                                        outcome if isinstance(outcome, list) else None,
                                        pseudonymised))

        # Build the worker first, then arm the result poll, then start: if the
        # Thread cannot be built or the timer cannot be registered, nothing is
        # writing and no timer is left; if the worker cannot start, the timer
        # is cancelled. The caller releases the flag (review of #69).
        worker = threading.Thread(target=_worker, daemon=True)
        poll_id = self.after(50, _poll)
        try:
            worker.start()
        except BaseException:
            self.after_cancel(poll_id)
            raise

    def _export_pdf(self):
        self._run_export("PDF", ".pdf", [(_("PDF Document"), "*.pdf")],
                         lambda d, p: ExportManager.export_to_pdf(d, p),
                         requirement="pip install reportlab")

    def _export_excel(self):
        self._run_export("Excel", ".xlsx", [(_("Excel Workbook"), "*.xlsx")],
                         lambda d, p: ExportManager.export_to_excel(d, p),
                         requirement="pip install openpyxl")

    def _export_csv(self):
        self._run_export("CSV", ".csv", [(_("CSV Files"), "*.csv")],
                         lambda d, p: ExportManager.export_to_csv(d, p))

    def _export_gpx(self):
        """GNSS positions (route + places + border crossings) as GPX."""
        from app.geo_export import export_positions
        if self._pseudonymising():
            return          # greyed out in the menu: positions identify a person
        self._run_export("GPX", ".gpx", [(_("GPX (.gpx)"), "*.gpx")],
                         lambda d, p: export_positions(d, p, "gpx"))

    def _export_kml(self):
        """GNSS positions as KML (Google Earth and most map tools)."""
        from app.geo_export import export_positions
        if self._pseudonymising():
            return
        self._run_export("KML", ".kml", [(_("KML (.kml)"), "*.kml")],
                         lambda d, p: export_positions(d, p, "kml"))

    def _begin_export(self):
        """Mark an export as running: busy flag set, Export menu disabled."""
        self._exporting = True
        try:
            self.btn_export.config(state=tk.DISABLED)
        except (AttributeError, tk.TclError):
            pass            # a widget-less test double, or a closing window

    def _end_export(self):
        """Undo :meth:`_begin_export` once the worker has reported.

        The busy bar is shared with a parse: it stays on while a parse is
        still running, and Export comes back only when there is data to export
        and no parse holds the toolbar (``_finish_parse`` re-enables it then).
        """
        self._exporting = False
        try:
            if not (self._parsing or self._rendering):
                self.progress.stop()
                self.progress.pack_forget()
                if self.current_data:
                    self.btn_export.config(state=tk.NORMAL)
        except (AttributeError, tk.TclError):
            pass

    def _export_json(self):
        if self._rendering or self._exporting:
            # Same reasons as _run_export: no modal picker on top of a render,
            # and never two exports at once.
            return
        if not self.current_data:
            return
        self._begin_export()          # before the picker (see _run_export)
        try:
            path = _live.filedialog.asksaveasfilename(
                defaultextension=".json",
                filetypes=[(_("JSON Files"), "*.json"), (_("All Files"), "*.*")],
                initialfile=self._export_name(".json"))
            if not path:
                self._end_export()
                return

            def write(data):
                # Written whole under a temporary name, then moved into place:
                # a failure half-way keeps the file that was there before.
                with atomic_target(path) as temp:
                    with open(temp, 'w', encoding='utf-8') as f:
                        json.dump(data, f, indent=2, ensure_ascii=False,
                                  cls=BytesEncoder)

            self._start_export_worker(_("Exporting to JSON\u2026"), "JSON", "",
                                      path, write, pseudonymised=self._pseudonymising())
        except BaseException:
            self._end_export()
            raise
