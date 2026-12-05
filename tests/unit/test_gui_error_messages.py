"""GUI-PLAIN-ERRORS: dialogs say what went wrong in words, never a traceback.

Before: the render-error dialog showed a full Python traceback, a parse or
export failure showed ``str(exc)`` (``[Errno 13] Permission denied: …`` when the
Excel file was still open), and a packaged build told the user to run
``pip install reportlab``. Each dialog now has a plain sentence first, what to
do when the cause is known, and one technical line last.
"""
import errno
import sys

import pytest

from app import gui_errors
from app.gui_errors import (
    export_error_message,
    missing_export_message,
    read_error_message,
    render_error_message,
    technical_detail,
)


def _boom():
    try:
        raise ValueError("bad\nrecord   at 0x40")
    except ValueError as exc:
        return exc


# ── the message builders ──────────────────────────────────────────────────

def test_excel_still_open_says_close_it():
    exc = PermissionError(errno.EACCES, "Permission denied", "/tmp/report.xlsx")
    text = export_error_message(exc, "report.xlsx")
    lines = text.split("\n\n")
    assert lines[0] == "report.xlsx"
    assert lines[1] == "The export could not be saved."
    assert "open in another program" in lines[2]
    assert "Excel" in lines[2]
    assert lines[-1].startswith("Technical detail: PermissionError: [Errno 13]")
    assert not text.startswith("[Errno")


@pytest.mark.parametrize("exc, words", [
    (FileNotFoundError(errno.ENOENT, "No such file"), "could not be found"),
    (OSError(errno.ENOSPC, "No space left on device"), "not enough free space"),
    (OSError(errno.EROFS, "Read-only file system"), "cannot be written to"),
    (MemoryError(), "not enough memory"),
])
def test_known_export_causes_get_a_reason(exc, words):
    assert words in export_error_message(exc, "x.pdf")


def test_unknown_export_cause_keeps_headline_and_detail_only():
    text = export_error_message(RuntimeError("reportlab exploded"), "x.pdf")
    assert text.split("\n\n") == [
        "x.pdf", "The export could not be saved.",
        "Technical detail: RuntimeError: reportlab exploded"]


@pytest.mark.parametrize("parse_error, words", [
    ({"code": "file_not_found", "message": "File not found"}, "could not be found"),
    ({"code": "empty_file", "message": "File is empty"}, "download it again"),
    ({"code": "file_too_large", "message": "File is too large (9 bytes)"},
     "too large to be a tachograph download"),
    ({"code": "too_many_sections", "message": "more than 512 sections"},
     "damaged or is not a tachograph download"),
    ({"code": "parse_exception", "message": "[Errno 13] Permission denied",
      "exception_type": "PermissionError"}, "permission to open this file"),
])
def test_engine_parse_errors_read_as_words(parse_error, words):
    text = read_error_message(parse_error, "card.ddd")
    assert text.startswith("card.ddd\n\nThe file could not be read.")
    assert words in text
    assert text.endswith("Technical detail: " + parse_error["message"])


def test_unexpected_parse_failure_has_no_invented_reason():
    text = read_error_message({"code": "parse_exception", "message": "broken parser",
                               "exception_type": "RuntimeError"})
    assert text == ("The file could not be read.\n\n"
                    "Technical detail: broken parser")


def test_a_worker_exception_is_turned_into_words():
    text = read_error_message(PermissionError(errno.EACCES, "Permission denied"), "a.ddd")
    assert "You do not have permission to open this file." in text


def test_render_error_has_no_traceback():
    text = render_error_message(_boom(), "vu.ddd")
    assert "Traceback" not in text and 'File "' not in text
    assert "could not be displayed" in text
    assert text.endswith("Technical detail: ValueError: bad record at 0x40")


def test_technical_detail_is_one_short_line():
    detail = technical_detail(RuntimeError("x" * 1000 + "\nsecond line"))
    assert "\n" not in detail
    assert len(detail) <= 300
    assert technical_detail(KeyError()) == "KeyError"


def test_packaged_build_never_suggests_pip(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    text = missing_export_message("PDF", ImportError("No module named 'reportlab'"),
                                  "pip install reportlab")
    assert "pip" not in text
    assert "PDF export is not included in this version of the program." in text


def test_flatpak_counts_as_packaged(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setenv("FLATPAK_ID", "io.github.Syax89.TachoReader")
    assert gui_errors.is_packaged()


def test_source_checkout_still_names_the_package(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delenv("FLATPAK_ID", raising=False)
    text = missing_export_message("PDF", ImportError("reportlab"),
                                  "pip install reportlab")
    assert "pip install reportlab" in text


def test_messages_follow_the_installed_language():
    import app.i18n as i18n
    assert i18n.install("it") == "it"
    text = export_error_message(PermissionError(errno.EACCES, "x"), "r.xlsx")
    assert "The export could not be saved." not in text
    assert "Technical detail" not in text


# ── the window ────────────────────────────────────────────────────────────

class _Dialogs:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *args, **kwargs: self.calls.append((name, args))


@pytest.fixture
def explorer(monkeypatch):
    tkinter = pytest.importorskip("tkinter")
    import app.gui as gui
    dialogs = _Dialogs()
    monkeypatch.setattr(gui, "messagebox", dialogs)
    try:
        app = gui.TachoExplorer()
    except tkinter.TclError:
        pytest.skip("no display available")
    app._test_dialogs = dialogs
    try:
        yield app
    finally:
        try:
            for after_id in app.tk.call("after", "info"):
                app.tk.call("after", "cancel", after_id)
        except gui.tk.TclError:
            pass
        try:
            app.destroy()
        except gui.tk.TclError:
            pass


def _wait_for(app, predicate, timeout=5.0):
    import time
    end = time.monotonic() + timeout
    while time.monotonic() < end and not predicate():
        app.update()
        time.sleep(0.01)
    assert predicate()


def test_export_to_an_open_excel_file_reads_as_words(explorer, monkeypatch, tmp_path):
    import app.gui as gui
    target = tmp_path / "report.xlsx"
    explorer.current_data = {"metadata": {}}
    explorer.current_file = str(tmp_path / "card.ddd")
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **_k: str(target))

    def locked(_data, path):
        raise PermissionError(errno.EACCES, "Permission denied", path)

    explorer._run_export("Excel", ".xlsx", [], locked)
    _wait_for(explorer, lambda: explorer._test_dialogs.calls)

    name, (title, message) = explorer._test_dialogs.calls[-1]
    assert (name, title) == ("showerror", "Export Error")
    assert message.startswith("report.xlsx\n\nThe export could not be saved.")
    assert "Excel" in message


def test_parse_exception_reaches_the_dialog_as_words(explorer):
    explorer._parsing = True
    explorer._parse_queue.put(
        ("/x/card.ddd", None, PermissionError(errno.EACCES, "Permission denied")))
    explorer._poll_parse_queue()

    name, (title, message) = explorer._test_dialogs.calls[-1]
    assert (name, title) == ("showerror", "Parsing Error")
    assert message.startswith("card.ddd\n\nThe file could not be read.")
    assert "permission" in message


def test_render_failure_dialog_has_no_traceback(explorer, monkeypatch):
    def broken(_data):
        raise ValueError("unexpected record")

    monkeypatch.setattr(explorer, "_populate_tree", broken)
    explorer._parse_done({"metadata": {}, "raw_tags": {}}, "/x/vu.ddd")
    _wait_for(explorer, lambda: explorer._test_dialogs.calls)

    name, (title, message) = explorer._test_dialogs.calls[-1]
    assert (name, title) == ("showerror", "Rendering Error")
    assert "Traceback" not in message
    assert message.endswith("Technical detail: ValueError: unexpected record")


def test_source_checkout_message_is_short_and_instruction_first(monkeypatch):
    """Review #59: a multi-line ImportError used to come whole, before the hint."""
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delenv("FLATPAK_ID", raising=False)
    long_error = ImportError("cannot import name 'x'\n" + "  File \"/a/b.py\"\n" * 40)
    text = missing_export_message("PDF", long_error, "pip install reportlab")
    parts = text.split("\n\n")
    assert parts[0] == "PDF export is unavailable. pip install reportlab"
    assert parts[-1].startswith("Technical detail: ImportError: ")
    assert "\n" not in parts[-1]
    assert len(text) < 400


# ── no folder in any dialog (review of #59: QA and Revisore) ──────────────
#
# A folder can name the driver or the vehicle, and the dialog is shown on a
# shared screen or pasted into a bug report: only the file name may appear.
# The exception type and the errno stay, for support.

#: Folder names that must never reach a dialog, whatever the path syntax.
_PRIVATE = ("home", "rossi", "private", "AB123CD", "Users", "Mario Rossi",
            "server", "flotta", "scratch")


def _assert_no_folder(text):
    for folder in _PRIVATE:
        assert folder not in text, (folder, text)
    for separator in ("/", "\\"):
        assert separator not in text.replace("0x40/0x80", ""), text


@pytest.mark.parametrize("builder", [export_error_message, read_error_message])
@pytest.mark.parametrize("exc, name", [
    (PermissionError(errno.EACCES, "Permission denied",
                     "/home/rossi/private/AB123CD/report.xlsx"), "report.xlsx"),
    (PermissionError(errno.EACCES, "Permission denied",
                     "C:\\Users\\Mario Rossi\\AB123CD\\report.xlsx"), "report.xlsx"),
    (FileNotFoundError(errno.ENOENT, "No such file or directory",
                       "\\\\server\\flotta\\rossi\\card.ddd"), "card.ddd"),
    (FileNotFoundError(errno.ENOENT, "No such file or directory",
                       b"/home/rossi/AB123CD/card.ddd"), "card.ddd"),
])
def test_an_os_error_shows_the_file_name_never_its_folder(builder, exc, name):
    text = builder(exc, name)
    _assert_no_folder(text)
    detail = text.split("\n\n")[-1]
    assert detail.startswith(f"Technical detail: {type(exc).__name__}: [Errno ")
    assert name in detail


def test_filename2_is_cut_to_its_name_too():
    exc = OSError(errno.EXDEV, "Invalid cross-device link",
                  "/var/scratch/report.tmp", None, "/home/rossi/AB123CD/report.xlsx")
    text = export_error_message(exc, "report.xlsx")
    _assert_no_folder(text)
    assert text.endswith("Technical detail: OSError: [Errno 18] Invalid cross-device "
                         "link: 'report.tmp' -> 'report.xlsx'")


@pytest.mark.parametrize("message, kept", [
    ("File not found: /home/rossi/private/AB123CD/card.ddd", "File not found: card.ddd"),
    ("File not found: C:\\Users\\Mario Rossi\\AB123CD\\card.ddd", "File not found: card.ddd"),
    ("cannot read C:/Users/Mario Rossi/AB123CD/card.ddd now", "cannot read card.ddd now"),
    ("cannot read \\\\server\\flotta\\rossi\\card.ddd", "cannot read card.ddd"),
    ("[Errno 13] Permission denied: '/home/rossi/My Docs/AB123CD/card.ddd'",
     "[Errno 13] Permission denied: 'card.ddd'"),
])
def test_an_engine_message_with_a_path_shows_only_the_file_name(message, kept):
    text = read_error_message({"code": "parse_exception", "message": message,
                               "exception_type": "PermissionError"}, "card.ddd")
    _assert_no_folder(text)
    assert text.endswith("Technical detail: " + kept)


@pytest.mark.parametrize("message, kept", [
    # Review of #59 (Revisore): unquoted relative paths kept their folders.
    ("File not found: rossi/AB123CD/file.ddd", "File not found: file.ddd"),
    ("rossi\\AB123CD\\file.ddd", "file.ddd"),
    ("./rossi/AB123CD/file.ddd", "file.ddd"),
    ("../rossi/AB123CD/file.ddd", "file.ddd"),
    # With ./ or ../ the dots mark a path, so no extension is needed.
    ("cannot open ./rossi/AB123CD/notes now", "cannot open notes now"),
    ("cannot open ..\\rossi\\AB123CD\\notes", "cannot open notes"),
    # Review of #59 (QA): the same paths in a sentence, unquoted and quoted.
    ("cannot read rossi/AB123CD/card.ddd now", "cannot read card.ddd now"),
    ("cannot read 'rossi/AB123CD/card.ddd' now", "cannot read 'card.ddd' now"),
    ("cannot read './rossi/AB123CD/notes'", "cannot read 'notes'"),
    ("cannot read '../rossi/AB123CD/card.ddd'", "cannot read 'card.ddd'"),
    ("cannot read 'rossi\\AB123CD\\card.ddd'", "cannot read 'card.ddd'"),
    ("cannot read '~/rossi/AB123CD/card.ddd'", "cannot read 'card.ddd'"),
])
def test_a_relative_path_shows_only_the_file_name(message, kept):
    text = read_error_message({"code": "parse_exception", "message": message,
                               "exception_type": "RuntimeError"}, "file.ddd")
    _assert_no_folder(text)
    assert text.endswith("Technical detail: " + kept)


@pytest.mark.parametrize("message", [
    "bad value at 0x40/0x80, ratio 3/4",
    "ratio 1.5/2.5 out of range",
    "see https://example.org/docs/help.html for the format",
    "input and/or output",
    # Review of #59 (QA): a slash inside quotes is not a path either.
    "protocol 'TCP/IP' not supported",
    "service '24/7' expected",
    "mask '0x40/0x80' invalid",
    "ratio '3/4' too high",
    "TCP/IP 24/7 0x40/0x80 3/4",
    'values "TCP/IP" and "3/4"',
])
def test_text_that_only_looks_like_a_path_is_left_alone(message):
    assert technical_detail(RuntimeError(message)) == "RuntimeError: " + message


def test_the_export_dialog_in_the_window_names_no_folder(explorer, monkeypatch, tmp_path):
    import app.gui as gui
    folder = tmp_path / "rossi" / "AB123CD"
    folder.mkdir(parents=True)
    target = folder / "report.xlsx"
    explorer.current_data = {"metadata": {}}
    explorer.current_file = str(tmp_path / "card.ddd")
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **_k: str(target))

    def locked(_data, path):
        raise PermissionError(errno.EACCES, "Permission denied", path)

    explorer._run_export("Excel", ".xlsx", [], locked)
    _wait_for(explorer, lambda: explorer._test_dialogs.calls)

    _name, (_title, message) = explorer._test_dialogs.calls[-1]
    assert str(folder) not in message and "AB123CD" not in message
    assert message.endswith("Technical detail: PermissionError: [Errno 13] "
                            "Permission denied: 'report.xlsx'")


# ── last review round of #59 (QA and Revisore) ────────────────────────────

@pytest.mark.parametrize("message, kept", [
    # (a) brackets around a relative path stay where they are
    ("failed (rossi/AB123CD/file.ddd)", "failed (file.ddd)"),
    ("failed [rossi/AB123CD/file.ddd]", "failed [file.ddd]"),
    ("failed {rossi/AB123CD/file.ddd}", "failed {file.ddd}"),
    ("failed <rossi/AB123CD/file.ddd>", "failed <file.ddd>"),
    # (c) an extension may start with a digit, if it has a letter
    ("archive rossi/AB123CD/backup.7z ready", "archive backup.7z ready"),
    ("archive 'rossi/AB123CD/backup.7z'", "archive 'backup.7z'"),
    # (b) two absolute paths in one message are cut one by one
    ("copy /home/rossi/a.ddd to C:\\Users\\bianchi\\b.ddd", "copy a.ddd to b.ddd"),
    ("copy /home/rossi/a.ddd -> /mnt/bianchi/b.ddd", "copy a.ddd -> b.ddd"),
    ("error: /home/rossi/a.ddd: permission denied", "error: a.ddd: permission denied"),
])
def test_last_round_paths_are_cut_and_the_text_around_them_kept(message, kept):
    assert technical_detail(message) == kept
    _assert_no_folder(technical_detail(message).replace("bianchi", ""))
    assert "bianchi" not in technical_detail(message)


@pytest.mark.parametrize("message", [
    "speed 90 km/h, 25 m/s on 01/05/2025",
    "versions 1.5/2.5, mask 0x40/0x80",
])
def test_units_dates_and_numbers_stay(message):
    assert technical_detail(message) == message


@pytest.mark.parametrize("builder, error, path, kept", [
    # (d) the path of the file in use, from the caller: cut whole, even with
    # spaces in a folder and no quotes, in either separator style
    (read_error_message, {"code": "parse_exception",
                          "message": "cannot read Mario Rossi/AB123CD/card.ddd",
                          "exception_type": "RuntimeError"},
     "Mario Rossi/AB123CD/card.ddd", "cannot read card.ddd"),
    (read_error_message, RuntimeError("bad record in /home/Mario Rossi/AB123CD/card"),
     "/home/Mario Rossi/AB123CD/card", "RuntimeError: bad record in card"),
    (export_error_message,
     PermissionError(errno.EACCES, "Permission denied", "C:/Users/Mario Rossi/AB123CD/r.xlsx"),
     "C:\\Users\\Mario Rossi\\AB123CD\\r.xlsx",
     "PermissionError: [Errno 13] Permission denied: 'r.xlsx'"),
    (export_error_message, OSError(errno.ENOSPC, "cannot write to /home/Mario Rossi/AB123CD"),
     "/home/Mario Rossi/AB123CD/r.xlsx", "OSError: [Errno 28] cannot write to \u2026"),
    (render_error_message, ValueError("record of Mario Rossi/AB123CD/card.ddd at 0x40"),
     "Mario Rossi/AB123CD/card.ddd", "ValueError: record of card.ddd at 0x40"),
])
def test_the_known_path_is_cut_whole(builder, error, path, kept):
    text = builder(error, "card.ddd", path)
    _assert_no_folder(text)
    assert text.endswith("Technical detail: " + kept)


@pytest.mark.parametrize("message, path, kept", [
    # A folder above the file in use, named on its own (QA, after #59)
    ("cannot access /home/Mario Rossi", "/home/Mario Rossi/AB123CD/card.ddd",
     "cannot access \u2026"),
    ("cannot access '/home/Mario Rossi'", "/home/Mario Rossi/AB123CD/card.ddd",
     "cannot access '\u2026'"),
    ("no access to C:\\Users\\Mario Rossi.", "C:\\Users\\Mario Rossi\\AB123CD\\r.xlsx",
     "no access to \u2026."),
    ("no access to C:/Users/Mario Rossi", "C:\\Users\\Mario Rossi\\AB123CD\\r.xlsx",
     "no access to \u2026"),
    ("Mario Rossi is locked", "Mario Rossi/AB123CD/card.ddd", "\u2026 is locked"),
    # ... but only where the path ends: a different path that starts with it
    # is cut to its file name by the patterns, not turned into "…/other/x".
    ("see /home/Mario Rossi/AB123CD/notes.txt", "/home/Mario Rossi/AB123CD/card.ddd",
     "see notes.txt"),
    ("see /home/other/notes.txt", "/home/Mario Rossi/AB123CD/card.ddd", "see notes.txt"),
    ("see /home/Mario Rossi/other/notes.txt", "/home/Mario Rossi/AB123CD/card.ddd",
     "see notes.txt"),
    ("see Mario Rossi/AB123CD/notes.txt", "Mario Rossi/AB123CD/card.ddd", "see notes.txt"),
    ("see C:\\Users\\Mario Rossi\\x\\n", "C:\\Users\\Mario Rossi\\AB123CD\\r.xlsx",
     "see n"),
    # A name that only starts with it is not cut short: the same text as with
    # no known path (the last component is cut at its space, a known limit).
    ("see /home/Mario Rossiello", "/home/Mario Rossi/AB123CD/card.ddd",
     "see Mario Rossiello"),
])
def test_a_folder_above_the_known_path_is_cut(message, path, kept):
    text = read_error_message(RuntimeError(message), "card.ddd", path)
    assert text.endswith("Technical detail: RuntimeError: " + kept)


@pytest.mark.parametrize("path", ["./card.ddd", "../card.ddd", "card.ddd", "/card.ddd",
                                  "C:\\card.ddd", "../../x/card.ddd"])
def test_dot_folders_and_roots_are_not_cut(path):
    """A caller may pass "./card.ddd": its folder "." must not turn every dot
    of the message into an ellipsis (Revisore, after #59). Neither ".." nor a
    bare root or drive is a folder to cut."""
    text = read_error_message(
        ValueError("record 1.2 at offset 0x40. Version 2.11.0 C: .. ."), "card.ddd", path)
    assert text.endswith("Technical detail: ValueError: record 1.2 at offset 0x40. "
                         "Version 2.11.0 C: .. .")


def test_a_dot_relative_known_path_is_still_cut():
    text = read_error_message(RuntimeError("cannot decode ./AB123CD/card.ddd v1.2"),
                              "card.ddd", "./AB123CD/card.ddd")
    assert text.endswith("Technical detail: RuntimeError: cannot decode card.ddd v1.2")


def test_the_window_passes_the_path_it_opened(explorer):
    explorer._parsing = True
    explorer._parse_queue.put(
        ("/x/Mario Rossi/AB123CD/card.ddd", None,
         RuntimeError("cannot decode Mario Rossi/AB123CD/card.ddd")))
    explorer._poll_parse_queue()
    _name, (_title, message) = explorer._test_dialogs.calls[-1]
    assert "Mario" not in message and "AB123CD" not in message
    assert message.endswith("Technical detail: RuntimeError: cannot decode card.ddd")
