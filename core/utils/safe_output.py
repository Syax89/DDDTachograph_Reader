"""Safe output for the exports: spreadsheet cells and atomic file writes.

Two concerns that every export shares, kept in one place so that the window's
exports, the command line and the period report behave the same:

* **Spreadsheet cells** (CSV and XLSX). A decoded field is untrusted text: it
  can open with ``=``, ``+``, ``-`` or ``@`` and turn into a live formula when
  the file is opened in a spreadsheet (CWE-1236), and it can carry control
  bytes that XML 1.0 rejects, so openpyxl would abort the whole export.
  :func:`spreadsheet_text` strips those bytes first, then guards the text.
* **Atomic writes.** :func:`atomic_target` lets a writer produce the file under
  a temporary name in the same folder and moves it over the target only when
  it is complete, so a failure half-way never leaves a truncated file, nor
  destroys the file that was there before.
"""

from __future__ import annotations

import contextlib
import functools
import os
import re
import tempfile
from collections.abc import Callable, Iterator
from typing import Any, TypeVar

#: Characters that XML 1.0 (and so XLSX, GPX and KML) does not allow: the
#: control characters other than tab and line breaks, lone surrogates, and
#: the two non-characters U+FFFE and U+FFFF.
ILLEGAL_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")

#: A plain number written as text (``-42``, ``+1.5``, ``1 234``, ``2e3``): it
#: starts with a sign but is not a formula, so it is left as it is.
NUMBER_TEXT_RE = re.compile(
    r"^[+-]?(?:\d{1,3}(?: \d{3})+|\d+)(?:\.\d+)?(?:[eE][+-]?\d+)?$"
)

_FORMULA_START = ("=", "+", "-", "@")


def cell_safe(value: Any) -> Any:
    """``value`` without the control characters XML 1.0 rejects (text only)."""
    if isinstance(value, str):
        return ILLEGAL_XML.sub("", value)
    return value


def formula_guard(value: Any) -> Any:
    """Prefix ``'`` to text a spreadsheet would read as a formula.

    The first visible character decides: leading whitespace of any kind
    (spaces, tabs, line breaks, Unicode spaces) is skipped, because a
    spreadsheet skips it too. A plain number with a sign is left alone.
    """
    if not isinstance(value, str):
        return value
    candidate = value.lstrip()
    if candidate.startswith(_FORMULA_START) and not NUMBER_TEXT_RE.fullmatch(candidate):
        return "'" + value
    return value


def spreadsheet_text(value: Any) -> Any:
    """A value for a CSV or XLSX cell: control bytes stripped, then guarded.

    The order matters: the guard recognises a formula by its first visible
    character, so the control bytes must go first, or ``"\\x0b=1+1"`` would
    slip past it and open with ``=`` once a spreadsheet drops the byte.
    """
    return formula_guard(cell_safe(value))


@contextlib.contextmanager
def atomic_target(path: str | os.PathLike[str]) -> Iterator[str]:
    """Yield a temporary path next to ``path``; replace ``path`` on success.

    The temporary file is in the same folder, so the final :func:`os.replace`
    is a rename on the same file system. On any error it is removed and the
    original ``path`` is left untouched. The extension is kept, for writers
    that look at it.
    """
    # A symbolic link is followed, as open() would: the file it points to is
    # replaced and the link stays a link.
    target = os.path.realpath(os.fspath(path))
    folder = os.path.dirname(os.path.abspath(target))
    base = os.path.basename(target)
    _stem, ext = os.path.splitext(base)
    handle, temp = tempfile.mkstemp(prefix=f".{base}.", suffix=f".tmp{ext}", dir=folder)
    try:
        # mkstemp makes the file private (0600); an export is an ordinary file,
        # so it gets the permissions the file it replaces had, else what a
        # plain open() would give it under the current umask.
        try:
            mode = os.stat(target).st_mode & 0o7777
        except OSError:
            umask = os.umask(0)
            os.umask(umask)
            mode = 0o666 & ~umask
        with contextlib.suppress(OSError, NotImplementedError):
            os.chmod(handle, mode)
    finally:
        os.close(handle)
    try:
        yield temp
        os.replace(temp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp)
        raise


_F = TypeVar("_F", bound=Callable[..., Any])


def writes_atomically(func: _F) -> _F:
    """Decorate ``func(data, filepath, ...)`` so that it writes ``filepath`` atomically."""

    @functools.wraps(func)
    def wrapper(data, filepath, *args, **kwargs):
        with atomic_target(filepath) as temp:
            return func(data, temp, *args, **kwargs)

    return wrapper  # type: ignore[return-value]
