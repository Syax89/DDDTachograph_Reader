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

#: A quoted string that contains a path separator: ``'/home/x/a.xlsx'``,
#: ``"C:\\Users\\x\\a.xlsx"``. Quoted first, because a quoted path may hold
#: spaces ("My Documents") that the unquoted patterns below stop at. Only a
#: content that :data:`_QUOTED_IS_PATH` accepts is cut: 'TCP/IP', '24/7',
#: '0x40/0x80' and '3/4' are quoted too, and stay as they are.
_QUOTED_PATH = re.compile(r"""(['"])([^'"\n]*[\\/][^'"\n]*)\1""")
#: What makes a quoted string a path: an absolute start (``/``, ``~/``,
#: ``X:\`` or ``X:/``, ``\\``), a ``./`` or ``../`` start, or at least one
#: folder and a last component with a file extension that starts with a letter.
_QUOTED_IS_PATH = re.compile(
    r"""(?:~?/|[A-Za-z]:[\\/]|\\\\|\.{1,2}[\\/]).*"""
    r"""|(?:[^\\/:]+[\\/]+)+[^\\/:]*\.[A-Za-z][A-Za-z0-9]{0,7}""", re.DOTALL)
#: Unquoted absolute paths: POSIX (``/a/b``, ``~/a``), a Windows drive
#: (``C:\a``, ``C:/a``) and UNC (``\\server\share``). A folder may hold
#: spaces ("Mario Rossi/") as long as a separator follows it; the last
#: component may not, since nothing marks where it ends.
_BARE_PATH = re.compile(
    r"""(?<![\w.:/\\])(?:~?/|[A-Za-z]:[\\/]|\\\\)"""
    r"""(?:[^\s'"\\/]+(?: +[^\s'"\\/]+)*[\\/]+)*[^\s'"\\/]*""")
#: Unquoted relative paths that start with ``./`` or ``../`` (``.\`` and
#: ``..\`` too): the dots say it is a path, so any last component is cut.
_DOT_RELATIVE_PATH = re.compile(
    r"""(?<![\w.:/\\])\.{1,2}[\\/]+(?:[^\s'"\\/:]+[\\/]+)*[^\s'"\\/:]*""")
#: Other unquoted relative paths: at least one folder and a last component
#: with a file extension that starts with a letter (``rossi/AB123CD/c.ddd``,
#: ``rossi\AB123CD\c.ddd``). Without the extension "0x40/0x80" and "3/4" would
#: be paths too; a URL is left alone because its parts follow ``:`` or ``/``.
#: A relative folder with a space keeps the words before the space: only
#: absolute paths have a start that tells where such a folder begins.
_RELATIVE_PATH = re.compile(
    r"""(?<![\w.:/\\~-])(?:[^\s'"\\/:]+[\\/]+)+[^\s'"\\/:]*?\.[A-Za-z][A-Za-z0-9]{0,7}\b""")


def _basename(path):
    """The last component of a POSIX or Windows path (``\\`` and ``/`` alike)."""
    return re.split(r"[\\/]+", path.rstrip("\\/"))[-1]


def _without_folders(text, error=None):
    """*text* with every path cut to its file name.

    A folder can name the driver or the vehicle
    (``/home/rossi/AB123CD/report.xlsx``), and the dialog is often shown on a
    shared screen or pasted into a bug report. The exception type, the errno
    and the file name stay: they are what support needs.
    """
    if isinstance(error, OSError):
        for path in (error.filename, error.filename2):
            if isinstance(path, bytes):
                path = os.fsdecode(path)
            if isinstance(path, str) and path:
                name = _basename(path)
                text = text.replace(repr(path), repr(name)).replace(path, name)
    def _quoted(match):
        quote, content = match.group(1), match.group(2)
        if not _QUOTED_IS_PATH.fullmatch(content):
            return match.group(0)
        return quote + _basename(content) + quote

    text = _QUOTED_PATH.sub(_quoted, text)
    for pattern in (_BARE_PATH, _DOT_RELATIVE_PATH, _RELATIVE_PATH):
        text = pattern.sub(lambda m: _basename(m.group(0)), text)
    return text


def technical_detail(error):
    """One line describing *error* (an exception or an engine message).

    No folder ever reaches it: see :func:`_without_folders`.
    """
    if isinstance(error, BaseException):
        text = _without_folders(str(error).strip(), error)
        name = type(error).__name__
        text = f"{name}: {text}" if text else name
    else:
        text = _without_folders(str(error or "").strip())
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


def read_error_message(error, filename=None):
    """Dialog text for a file that could not be opened.

    *error* is an exception raised by the parse, an engine ``parse_error``
    dict (``code``/``message``/``exception_type``) or a plain message.
    """
    if isinstance(error, dict):
        reason = _engine_reason(error.get("code"))
        if reason is None:
            stand_in = _ENGINE_EXCEPTIONS.get(str(error.get("exception_type") or ""))
            reason = _os_reason(stand_in, writing=False) if stand_in else None
        detail = technical_detail(error.get("message") or error.get("code") or "")
    elif isinstance(error, BaseException):
        reason = _os_reason(error, writing=False)
        detail = technical_detail(error)
    else:
        reason, detail = None, technical_detail(error)
    return _compose(_("The file could not be read."), reason, detail, filename)


def export_error_message(error, filename=None):
    """Dialog text for an export that could not be saved."""
    return _compose(_("The export could not be saved."),
                    _os_reason(error, writing=True),
                    technical_detail(error), filename)


def render_error_message(error, filename=None):
    """Dialog text for a parsed file whose display failed."""
    return _compose(_("The file was read, but it could not be displayed "
                      "completely."), None, technical_detail(error), filename)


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
