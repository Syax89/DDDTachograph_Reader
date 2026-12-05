"""Plain-language error messages for the window's dialogs.

A fleet manager who opens or exports a file must read what went wrong and
what to do next, not a Python traceback or ``[Errno 13] Permission denied``.
Every dialog built here has the same shape:

* the file name (when there is one),
* one plain sentence saying what failed,
* when the cause is known, one sentence saying what to do,
* the technical detail, on one line and last, for a bug report.

The full traceback still goes to the log (the callers log it); it never
reaches a dialog. Nothing here touches Tk, so it is tested without a display.
"""
import errno
import os
import re
import sys

from app.i18n import _

#: The technical line is for a bug report, not for reading: one line, capped.
_DETAIL_MAX = 300

#: A file extension: one to eight letters and digits with at least one
#: letter (``.ddd``, ``.xlsx``, ``.7z``). "2.5" has no letter, so "1.5/2.5" is
#: not a path.
_EXTENSION = r"""\.(?=[A-Za-z0-9]{0,7}[A-Za-z])[A-Za-z0-9]{1,8}\b"""
#: Characters that never start or end a relative path component: brackets
#: around a path ("failed (rossi/a.ddd)") stay where they are.
_NOT_IN_RELATIVE = r"""\s'"\\/:()\[\]{}<>"""

#: A quoted string that contains a path separator: ``'/home/x/a.xlsx'``,
#: ``"C:\\Users\\x\\a.xlsx"``. Quoted first, because a quoted path may hold
#: spaces ("My Documents") that the unquoted patterns below stop at. Only a
#: content that :data:`_QUOTED_IS_PATH` accepts is cut: 'TCP/IP', '24/7',
#: '0x40/0x80' and '3/4' are quoted too, and stay as they are.
_QUOTED_PATH = re.compile(r"""(['"])([^'"\n]*[\\/][^'"\n]*)\1""")
#: What makes a quoted string a path: an absolute start (``/``, ``~/``,
#: ``X:\`` or ``X:/``, ``\\``), a ``./`` or ``../`` start, or at least one
#: folder and a last component with a file extension.
_QUOTED_IS_PATH = re.compile(
    r"""(?:~?/|[A-Za-z]:[\\/]|\\\\|\.{1,2}[\\/]).*"""
    r"""|(?:[^\\/:]+[\\/]+)+[^\\/:]*?""" + _EXTENSION, re.DOTALL)
#: Unquoted absolute paths: POSIX (``/a/b``, ``~/a``), a Windows drive
#: (``C:\a``, ``C:/a``) and UNC (``\\server\share``). A folder may hold
#: spaces ("Mario Rossi/") as long as a separator follows it; the last
#: component may not, since nothing marks where it ends. A folder never
#: holds ":" and never continues over the word "to" or "->", so two paths in
#: one message ("copy /a/x.ddd to C:\b\y.ddd") are cut one by one.
_BARE_PATH = re.compile(
    r"""(?<![\w.:/\\])(?:~?/|[A-Za-z]:[\\/]|\\\\)"""
    r"""(?:[^\s'"\\/:]+(?: +(?!(?:to|->) )[^\s'"\\/:]+)*[\\/]+)*[^\s'"\\/]*""")
#: Unquoted relative paths that start with ``./`` or ``../`` (``.\`` and
#: ``..\`` too): the dots say it is a path, so any last component is cut.
_DOT_RELATIVE_PATH = re.compile(
    r"""(?<![\w.:/\\])\.{1,2}[\\/]+(?:[^""" + _NOT_IN_RELATIVE + r"""]+[\\/]+)*"""
    r"""[^""" + _NOT_IN_RELATIVE + r"""]*""")
#: Other unquoted relative paths: at least one folder and a last component
#: with a file extension (``rossi/AB123CD/c.ddd``, ``rossi\AB123CD\c.ddd``).
#: Without the extension "0x40/0x80" and "3/4" would be paths too; a URL is
#: left alone because its parts follow ``:`` or ``/``.
_RELATIVE_PATH = re.compile(
    r"""(?<![\w.:/\\~-])(?:[^""" + _NOT_IN_RELATIVE + r"""]+[\\/]+)+"""
    r"""[^""" + _NOT_IN_RELATIVE + r"""]*?""" + _EXTENSION)

# Known limits of the patterns, none of which shows a folder name:
# * Without the known path (see _without_folders), a relative folder with a
#   space keeps the words before the space: "Mario Rossi/x.ddd" becomes
#   "Mario x.ddd". The callers pass the path of the file in use, so the real
#   cases are cut whole before any pattern runs.
# * An unquoted absolute path whose *last* component holds a space is cut at
#   the space ("/a/My file.ddd" becomes "My file.ddd": the name, no folder).
# * A relative path without "./" and without an extension stays as it is
#   ("rossi/notes"): with no mark of a path, it cannot be told from "TCP/IP".


def _basename(path):
    """The last component of a POSIX or Windows path (``\\`` and ``/`` alike)."""
    return re.split(r"[\\/]+", path.rstrip("\\/"))[-1]


def _cut_known(text, path):
    """*text* with *path* (its tails, and its folder alone) cut, in every spelling.

    The callers know the path of the file in use; replacing it first catches
    the forms no pattern can delimit (a folder with spaces, no extension).
    """
    if isinstance(path, bytes):
        path = os.fsdecode(path)
    if not isinstance(path, str) or not path:
        return text
    name = _basename(path)
    folder = path[:len(path) - len(name)].rstrip("\\/")
    # The whole path, then each shorter tail that still has a folder
    # ("Mario Rossi/AB123CD/card.ddd" of "/home/Mario Rossi/AB123CD/card.ddd"):
    # a message may name the file relative to the working folder.
    parts = [part for part in re.split(r"[\\/]+", path) if part]
    spellings = [path] + ["/".join(parts[i:]) for i in range(len(parts) - 1)]
    for spelling in sorted({form for whole in spellings
                            for form in (whole, whole.replace("/", "\\"),
                                         whole.replace("\\", "/"))},
                           key=len, reverse=True):
        text = text.replace(repr(spelling), repr(name)).replace(spelling, name)
    # The folder, then each folder above it ("/home/Mario Rossi/AB123CD",
    # "/home/Mario Rossi", "/home"), longest first:
    # * named on its own ("cannot write to /home/rossi/AB123CD", "cannot
    #   access /home/Mario Rossi"), it becomes an ellipsis: the file name
    #   would be wrong there;
    # * followed by more path ("/home/Mario Rossi/other/notes.txt"), it
    #   becomes "/", and the patterns below cut the rest to its file name as
    #   for any absolute path.
    # A name that only starts with it ("/home/Mario Rossiello") is left alone.
    for ancestor in ([folder] if _is_named_folder(folder) else []) + _ancestors(folder):
        for spelling in sorted({ancestor, ancestor.replace("\\", "/"),
                                ancestor.replace("/", "\\")}, key=len, reverse=True):
            text = text.replace(repr(spelling), repr("\u2026"))
            text = re.sub(re.escape(spelling) + r"[\\/]+", "/", text)
            text = re.sub(re.escape(spelling) + r"(?![\w\-]|\.\w)", "\u2026", text)
    return text


def _is_named_folder(folder):
    """Whether *folder* names a folder that may be cut from a message.

    Not ``"."`` nor ``".."`` (a caller may pass ``./card.ddd``: every dot of
    the message would become an ellipsis), nor a bare root or drive (``/``,
    ``C:``), which name nobody.
    """
    if not folder:
        return False
    last = _basename(folder)
    return bool(last) and last not in (".", "..") and not re.fullmatch(r"[A-Za-z]:", last)


def _ancestors(folder):
    """The folders above *folder* that :func:`_is_named_folder` accepts."""
    found = []
    while True:
        cut = len(folder) - len(_basename(folder))
        folder = folder[:cut].rstrip("\\/")
        if not _is_named_folder(folder):
            return found
        found.append(folder)


def _without_folders(text, error=None, known_path=None):
    """*text* with every path cut to its file name.

    A folder can name the driver or the vehicle
    (``/home/rossi/AB123CD/report.xlsx``), and the dialog is often shown on a
    shared screen or pasted into a bug report. The exception type, the errno
    and the file name stay: they are what support needs.

    In order: the path of the file in use (*known_path*, from the caller),
    the exception's ``filename``/``filename2``, quoted paths, then unquoted
    absolute and relative paths.
    """
    text = _cut_known(text, known_path)
    if isinstance(error, OSError):
        for path in (error.filename, error.filename2):
            text = _cut_known(text, path) if path != known_path else text

    def _quoted(match):
        quote, content = match.group(1), match.group(2)
        if not _QUOTED_IS_PATH.fullmatch(content):
            return match.group(0)
        return quote + _basename(content) + quote

    text = _QUOTED_PATH.sub(_quoted, text)
    for pattern in (_BARE_PATH, _DOT_RELATIVE_PATH, _RELATIVE_PATH):
        text = pattern.sub(lambda m: _basename(m.group(0)), text)
    return text


def technical_detail(error, path=None):
    """One line describing *error* (an exception or an engine message).

    *path* is the file in use, when the caller knows it. No folder ever
    reaches the line: see :func:`_without_folders`.
    """
    if isinstance(error, BaseException):
        text = _without_folders(str(error).strip(), error, path)
        name = type(error).__name__
        text = f"{name}: {text}" if text else name
    else:
        text = _without_folders(str(error or "").strip(), known_path=path)
    text = " ".join(text.split())
    if len(text) > _DETAIL_MAX:
        text = text[:_DETAIL_MAX - 1] + "…"
    return text


def _compose(headline, reason=None, detail=None, filename=None):
    parts = [filename] if filename else []
    parts.append(headline)
    if reason:
        parts.append(reason)
    if detail:
        parts.append(_("Technical detail: {detail}").format(detail=detail))
    return "\n\n".join(parts)


def _os_reason(error, writing):
    """What to do about a file-system error, or ``None`` when it is not one."""
    if isinstance(error, MemoryError):
        return _("There is not enough memory for this file. Close other "
                 "programs and try again.")
    if not isinstance(error, OSError):
        return None
    if isinstance(error, PermissionError) or error.errno in (errno.EACCES, errno.EPERM):
        if writing:
            return _("The file is open in another program, or this folder cannot "
                     "be written to. Close the file (for example in Excel) or "
                     "choose another folder, then try again.")
        return _("You do not have permission to open this file.")
    if error.errno == errno.EROFS:
        return _("The file is open in another program, or this folder cannot "
                 "be written to. Close the file (for example in Excel) or "
                 "choose another folder, then try again.")
    if isinstance(error, FileNotFoundError) or error.errno == errno.ENOENT:
        return _("The file or folder could not be found. If it is on a USB key "
                 "or a network drive, check that it is still connected.")
    if error.errno == errno.ENOSPC:
        return _("There is not enough free space on the disk.")
    return None


def _engine_reason(code):
    """Plain reason for an engine ``parse_error`` code (``app/engine.py``)."""
    if code == "file_not_found":
        return _("The file or folder could not be found. If it is on a USB key "
                 "or a network drive, check that it is still connected.")
    if code == "empty_file":
        return _("The file is empty. The download may not have finished: "
                 "download it again from the card or the vehicle unit.")
    if code == "file_too_large":
        return _("The file is too large to be a tachograph download.")
    if code == "too_many_sections":
        return _("The file is damaged or is not a tachograph download.")
    return None


#: ``exception_type`` names the engine records for an unexpected failure,
#: mapped to the exception class whose plain reason applies.
_ENGINE_EXCEPTIONS = {
    "PermissionError": PermissionError(errno.EACCES, ""),
    "FileNotFoundError": FileNotFoundError(errno.ENOENT, ""),
    "MemoryError": MemoryError(),
}


def read_error_message(error, filename=None, path=None):
    """Dialog text for a file that could not be opened.

    *error* is an exception raised by the parse, an engine ``parse_error``
    dict (``code``/``message``/``exception_type``) or a plain message.
    """
    if isinstance(error, dict):
        reason = _engine_reason(error.get("code"))
        if reason is None:
            stand_in = _ENGINE_EXCEPTIONS.get(str(error.get("exception_type") or ""))
            reason = _os_reason(stand_in, writing=False) if stand_in else None
        detail = technical_detail(error.get("message") or error.get("code") or "", path)
    elif isinstance(error, BaseException):
        reason = _os_reason(error, writing=False)
        detail = technical_detail(error, path)
    else:
        reason, detail = None, technical_detail(error, path)
    return _compose(_("The file could not be read."), reason, detail, filename)


def export_error_message(error, filename=None, path=None):
    """Dialog text for an export that could not be saved."""
    return _compose(_("The export could not be saved."),
                    _os_reason(error, writing=True),
                    technical_detail(error, path), filename)


def render_error_message(error, filename=None, path=None):
    """Dialog text for a parsed file whose display failed."""
    return _compose(_("The file was read, but it could not be displayed "
                      "completely."), None, technical_detail(error, path), filename)


def is_packaged():
    """Whether the app runs from a bundle the user cannot ``pip install`` into."""
    return bool(getattr(sys, "frozen", False) or os.environ.get("FLATPAK_ID"))


def missing_export_message(kind, error, requirement):
    """Dialog text when an export's optional package is missing.

    A source checkout is told which package to install; a packaged build
    (PyInstaller bundle, Flatpak) cannot install anything, so it is told the
    export is not part of this build instead of being shown a ``pip`` command.
    """
    if is_packaged() or not requirement:
        return _compose(_("{kind} export is not included in this version of "
                          "the program.").format(kind=kind),
                        None, technical_detail(error))
    # Same shape as every other dialog here: the instruction first, the
    # ImportError (which can span many lines) as one capped technical line.
    return _compose(_("{kind} export is unavailable. {requirement}").format(
                        kind=kind, requirement=requirement),
                    None, technical_detail(error))
