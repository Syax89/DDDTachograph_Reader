"""Compile the gettext catalogs: ``locale/<lang>/LC_MESSAGES/tacho.po`` → ``.mo``.

Uses only the standard library: ``msgfmt`` from the gettext tools is not
installed everywhere (and never on the Windows build machine), so the small
subset of the .po format used by this project is compiled here.

The subset is singular entries plus plural ones (``msgid_plural`` with
``msgstr[0]`` … ``msgstr[N-1]``, read through ``ngettext``); ``msgctxt`` is not
supported. Unsupported entries are rejected with a clear error instead of being
compiled into a catalog that would silently translate nothing (or the wrong
thing). Fuzzy entries are skipped, exactly like ``msgfmt`` does.

A plural entry needs exactly as many forms as its language has (the
``Plural-Forms`` of :data:`PLURAL_FORMS`, written into every compiled header),
and every form carries the placeholders of the English plural.

Every entry is validated against its English source (the msgid):

* the msgid and msgstr must carry the same Python ``str.format`` placeholders,
  with the same conversion and format spec (``{percent:.2f}`` may not become
  ``{percent:.2%}``, nor lose a field);
* an empty msgstr (an untranslated entry) is an error — it would blank the UI
  text instead of falling back to English;
* a msgid may not embed a calendar date (use a ``{date}`` placeholder);
* duplicate msgids and non-string fragments (``msgid 42``) are errors.

A translation is allowed to be *identical* to the msgid: technical constants
(``PDF``, ``JSON``, ``VIN``, product names, ...) are legitimately unchanged.

The catalog header (empty msgid) is regenerated here as UTF-8 so a catalog
without one still decodes correctly through ``gettext.GNUTranslations``.

Usage:
    python3 scripts/compile_translations.py          # compile every catalog
    python3 scripts/compile_translations.py --check  # validate, no write

The ``.mo`` files are build output and are not committed (``.gitignore``): a
binary file cannot be merged, so every pull request that touched a string used
to conflict on all 33 of them. They are compiled where they are needed:

* ``build.spec`` compiles every catalog into the PyInstaller bundle (Windows,
  macOS, and the Flatpak, which repackages the same bundle) and stops the build
  when one is invalid or missing;
* a source checkout needs no step: ``app.i18n`` compiles a ``.po`` in memory
  when its ``.mo`` is missing or older;
* the test suite and CI run this script, which writes ``tacho.mo`` next to each
  ``.po``.

``--check`` compiles every catalog in memory and writes nothing: it fails on an
invalid entry, a placeholder mismatch or a language without a catalog.
"""
import ast
import glob
import os
import re
import string
import struct
import sys
from typing import NoReturn

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAGIC = 0x950412DE

#: The language list lives in the application (single source of truth); this
#: script runs from any directory, so make the repository importable.
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from app.i18n import DEFAULT_LANGUAGE, LANGUAGES  # noqa: E402

#: Regenerated for every catalog: gettext reads the charset from here, so a
#: catalog without a header would hand back raw bytes for non-ASCII text.
_HEADER = (
    "Project-Id-Version: TachoReader\n"
    "Language: {language}\n"
    "MIME-Version: 1.0\n"
    "Content-Type: text/plain; charset=UTF-8\n"
    "Content-Transfer-Encoding: 8bit\n"
)


def nplurals(language):
    """How many plural forms *language* has, or None when it has no rule."""
    forms = PLURAL_FORMS.get(language)
    if forms is None:
        return None
    return int(forms.split(";")[0].split("=")[1])


def _header(language):
    """The regenerated catalog header, with the language's plural rule."""
    header = _HEADER.format(language=language)
    if language in PLURAL_FORMS:
        header += f"Plural-Forms: {PLURAL_FORMS[language]}\n"
    return header

#: The gettext ``Plural-Forms`` of every catalog language (the usual GNU
#: gettext rules for integers). A plural entry must have ``nplurals`` forms.
PLURAL_FORMS = {
    **dict.fromkeys(
        ("it", "de", "es", "pt", "nl", "da", "sv", "nb", "fi", "et", "el",
         "hu", "bg", "sq", "tr"),
        "nplurals=2; plural=(n != 1);"),
    "fr": "nplurals=2; plural=(n > 1);",
    **dict.fromkeys(
        ("is", "mk"),
        "nplurals=2; plural=(n%10==1 && n%100!=11 ? 0 : 1);"),
    **dict.fromkeys(
        ("ru", "uk", "be", "sr", "bs", "hr"),
        "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 "
        "&& (n%100<10 || n%100>=20) ? 1 : 2);"),
    "pl": ("nplurals=3; plural=(n==1 ? 0 : n%10>=2 && n%10<=4 "
           "&& (n%100<10 || n%100>=20) ? 1 : 2);"),
    **dict.fromkeys(
        ("cs", "sk"),
        "nplurals=3; plural=(n==1 ? 0 : n>=2 && n<=4 ? 1 : 2);"),
    "sl": ("nplurals=4; plural=(n%100==1 ? 0 : n%100==2 ? 1 "
           ": n%100==3 || n%100==4 ? 2 : 3);"),
    "lt": ("nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 "
           "&& (n%100<10 || n%100>=20) ? 1 : 2);"),
    "lv": "nplurals=3; plural=(n%10==1 && n%100!=11 ? 0 : n != 0 ? 1 : 2);",
    "ro": ("nplurals=3; plural=(n==1 ? 0 : (n==0 || (n%100 > 0 && n%100 < 20)) "
           "? 1 : 2);"),
    "ga": ("nplurals=5; plural=(n==1 ? 0 : n==2 ? 1 : n>2 && n<7 ? 2 "
           ": n>6 && n<11 ? 3 : 4);"),
    "mt": ("nplurals=4; plural=(n==1 ? 0 : n==0 || (n%100>1 && n%100<11) ? 1 "
           ": n%100>10 && n%100<20 ? 2 : 3);"),
}

_UNSUPPORTED = ("msgctxt",)

_PLURAL_STR = re.compile(r"msgstr\[(\d+)\](.*)")


class CatalogError(ValueError):
    """A catalog problem that must be reported, never silently swallowed."""


def _decode(fragment):
    """Decode one quoted .po string (C escapes via Python's literal parser)."""
    try:
        value = ast.literal_eval(fragment)
    except (ValueError, SyntaxError) as exc:
        raise CatalogError(f"not a quoted string: {fragment!r} ({exc})") from exc
    if not isinstance(value, str):
        raise CatalogError(f"non-string fragment: {fragment!r}")
    return value


def _placeholders(text):
    """Return the sorted ``[(field, conversion, format_spec), ...]`` of a string.

    Literal chunks carry ``field=None`` and are ignored; what remains is the
    exact set of substitutions the string performs.
    """
    try:
        parsed = string.Formatter().parse(text)
        parts = [(field, conversion or "", spec or "")
                 for _literal, field, spec, conversion in parsed
                 if field is not None]
    except ValueError as exc:
        raise CatalogError(f"invalid format string {text!r} ({exc})") from exc
    return sorted(parts)


def _check_entry(msgid, msgstr):
    """Validate one msgid/msgstr pair (structure, emptiness, placeholders)."""
    if not msgstr:
        raise CatalogError(
            f"untranslated entry {msgid!r}: msgstr is empty "
            "(translate it or delete the entry)")
    source, translation = _placeholders(msgid), _placeholders(msgstr)
    if source != translation:
        raise CatalogError(
            f"placeholders differ for {msgid!r}: expected {source}, got {translation}")


def _check_plural(msgid, plural, forms, language):
    """Validate one plural entry against its language's number of forms."""
    expected = nplurals(language)
    if expected is None:
        raise CatalogError(f"plural entry {msgid!r}: no Plural-Forms for language "
                           f"{language!r} (add it to PLURAL_FORMS)")
    if len(forms) != expected:
        raise CatalogError(f"plural entry {msgid!r} has {len(forms)} form(s), "
                           f"language {language!r} needs {expected}")
    if _placeholders(msgid) != _placeholders(plural):
        raise CatalogError(f"placeholders differ between {msgid!r} and its plural")
    for form in forms:
        _check_entry(plural, form)


def parse_po(path, language=None):
    """Return ordered ``[(msgid, msgstr), ...]`` for a .po file.

    Fuzzy entries and the empty-msgid header are dropped (the header is
    regenerated at compile time). A plural entry comes back the way a ``.mo``
    stores it: ``("singular\\0plural", "form0\\0form1…")``. *language* (needed
    for plural entries) defaults to the ``<lang>`` of
    ``<lang>/LC_MESSAGES/<file>.po``. Raises :class:`CatalogError` with the file
    and line of the offending entry.
    """
    if language is None:
        language = os.path.basename(os.path.dirname(os.path.dirname(os.path.abspath(path))))
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    entries = []
    seen = set()
    current = {}
    fuzzy = False
    key = None
    lineno = 0

    def fail(message) -> NoReturn:
        raise CatalogError(f"{path}:{lineno}: {message}")

    def decode(fragment):
        try:
            return _decode(fragment)
        except CatalogError as exc:
            fail(str(exc))

    def flush():
        nonlocal current, fuzzy, key
        if not current:
            key = None
            return
        if "msgid" not in current:
            fail("'msgstr' without a 'msgid'")
        plural = current.get("msgid_plural")
        forms = []
        if plural is not None:
            while f"msgstr[{len(forms)}]" in current:
                forms.append(current[f"msgstr[{len(forms)}]"])
            if not forms:
                fail(f"plural entry {current['msgid']!r} has no 'msgstr[0]'")
        elif "msgstr" not in current:
            fail(f"entry {current['msgid']!r} has no 'msgstr'")
        msgid, msgstr = current["msgid"], current.get("msgstr", "")
        was_fuzzy = fuzzy
        # Reset the continuation target together with the entry: a stale key
        # would append the next entry's leading string to the entry just closed.
        current, fuzzy, key = {}, False, None
        if was_fuzzy:
            return
        if not msgid:
            if plural is not None:
                fail("the header (empty msgid) cannot be a plural entry")
            return  # header: regenerated in compile_catalog()
        try:
            if plural is None:
                _check_entry(msgid, msgstr)
            else:
                _check_plural(msgid, plural, forms, language)
        except CatalogError as exc:
            fail(str(exc))
        for source in (msgid, plural or ""):
            if re.search(r"\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2}", source):
                fail(f"msgid {source!r} embeds a date: use a {{date}} placeholder")
        if msgid in seen:
            fail(f"duplicate msgid {msgid!r}")
        seen.add(msgid)
        if plural is None:
            entries.append((msgid, msgstr))
        else:
            entries.append((msgid + "\0" + plural, "\0".join(forms)))

    for index, raw in enumerate(lines):
        lineno = index + 1
        line = raw.strip()
        if not line:
            flush()
            continue
        if line.startswith("#"):
            # A comment (and its flags) belongs to the entry *below* it, so a
            # completed entry must be closed before the flags are read: a
            # trailing "#, fuzzy" must not mark the entry above it fuzzy.
            if current:
                flush()
            if line.startswith("#,") and "fuzzy" in line:
                fuzzy = True
            continue
        for keyword in _UNSUPPORTED:
            if line.startswith(keyword):
                fail(f"{keyword!r} entries are not supported "
                     "(this project uses no message contexts)")
        if line == "msgid_plural" or line.startswith("msgid_plural "):
            if "msgid" not in current:
                fail("'msgid_plural' without a 'msgid'")
            if "msgid_plural" in current:
                fail("duplicate 'msgid_plural' in one entry")
            if any(name.startswith("msgstr") for name in current):
                fail("'msgid_plural' after a 'msgstr'")
            key = "msgid_plural"
            current[key] = decode(line[len("msgid_plural"):].strip())
            continue
        plural_str = _PLURAL_STR.match(line)
        if plural_str:
            if "msgid_plural" not in current:
                fail("'msgstr[N]' in an entry without a 'msgid_plural'")
            index = int(plural_str.group(1))
            expected = sum(name.startswith("msgstr[") for name in current)
            if index != expected:
                fail(f"'msgstr[{index}]' out of order (expected 'msgstr[{expected}]')")
            key = f"msgstr[{index}]"
            current[key] = decode(plural_str.group(2).strip())
            continue
        if line == "msgid" or line.startswith("msgid "):
            if current:
                # Missing blank separator: a new entry starts right here.
                flush()
            key = "msgid"
            current[key] = decode(line[len("msgid"):].strip())
            continue
        if line == "msgstr" or line.startswith("msgstr "):
            if "msgstr" in current:
                fail("duplicate 'msgstr' in one entry")
            if "msgid_plural" in current:
                fail("a plural entry needs 'msgstr[0]' ... 'msgstr[N]', not 'msgstr'")
            key = "msgstr"
            current[key] = decode(line[len("msgstr"):].strip())
            continue
        if not line.startswith('"'):
            fail(f"unexpected line {line!r}")
        if key is None:
            fail("string continuation without a 'msgid'/'msgstr'")
        current[key] += decode(line)

    lineno = len(lines)
    flush()
    return entries


def compile_catalog(pairs, language=""):
    """Return the ``.mo`` bytes for ``pairs`` (``[(msgid, msgstr), ...]``)."""
    items = [(msgid.encode("utf-8"), msgstr.encode("utf-8")) for msgid, msgstr in pairs]
    items.append((b"", _header(language).encode("utf-8")))
    items.sort()
    offset = 28 + 16 * len(items)
    positions, body = [], b""
    for msgid, msgstr in items:
        positions.append((len(msgid), offset + len(body)))
        body += msgid + b"\0"
        positions.append((len(msgstr), offset + len(body)))
        body += msgstr + b"\0"
    count = len(items)
    header = struct.pack("<7I", MAGIC, 0, count, 28, 28 + 8 * count, 0, 0)
    original = b"".join(struct.pack("<2I", *positions[i * 2]) for i in range(count))
    translated = b"".join(struct.pack("<2I", *positions[i * 2 + 1]) for i in range(count))
    return header + original + translated + body


def build_catalog(po_path):
    """Return ``(mo_bytes, entry_count)`` for one .po file."""
    language = os.path.basename(os.path.dirname(os.path.dirname(os.path.abspath(po_path))))
    pairs = parse_po(po_path, language)
    return compile_catalog(pairs, language), len(pairs)


def catalog_paths():
    """Every ``locale/*/LC_MESSAGES/*.po`` in the source tree, sorted."""
    return sorted(glob.glob(os.path.join(ROOT, "locale", "*", "LC_MESSAGES", "*.po")))


def expected_languages():
    """Language codes that must ship a catalog (every language but English)."""
    return {code for code in LANGUAGES if code != DEFAULT_LANGUAGE}


def compile_into(out_root, locale_root=None):
    """Compile every catalog of *locale_root* into ``out_root/<lang>/LC_MESSAGES``.

    *locale_root* defaults to the repository's ``locale/``. Returns the written
    ``.mo`` paths, sorted. Raises :class:`CatalogError` when a catalog is
    invalid or a language of the menu has none: a build must stop there, not
    ship a language that silently shows English.
    """
    locale_root = locale_root or os.path.join(ROOT, "locale")
    sources = sorted(glob.glob(os.path.join(locale_root, "*", "LC_MESSAGES", "*.po")))
    found = {os.path.basename(os.path.dirname(os.path.dirname(path))) for path in sources}
    missing = sorted(expected_languages() - found)
    if missing:
        raise CatalogError(f"no catalog for {len(missing)} language(s): {', '.join(missing)}")
    written = []
    for po_path in sources:
        data, _count = build_catalog(po_path)
        language = os.path.basename(os.path.dirname(os.path.dirname(po_path)))
        target = os.path.join(out_root, language, "LC_MESSAGES",
                              os.path.basename(po_path)[:-3] + ".mo")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as fh:
            fh.write(data)
        written.append(target)
    return written


def main(argv):
    check = "--check" in argv
    unexpected = [arg for arg in argv if arg != "--check"]
    if unexpected:
        print(f"usage: {os.path.basename(__file__)} [--check]", file=sys.stderr)
        return 2
    catalogs = catalog_paths()
    if not catalogs:
        # Every language in app.i18n.LANGUAGES (except English, the msgid
        # language) needs a catalog; none at all means the UI would silently
        # stay English, so this is a failure, not a no-op.
        print("error: no catalogs found under locale/ "
              "(expected locale/<code>/LC_MESSAGES/tacho.po per language)",
              file=sys.stderr)
        return 1
    failed = False
    found = {os.path.basename(os.path.dirname(os.path.dirname(path))) for path in catalogs}
    missing = sorted(expected_languages() - found)
    if missing:
        # A language offered in the menu without a catalog is a menu entry that
        # silently does nothing: a missing catalog must fail the build.
        print(f"error: no catalog for {len(missing)} language(s): "
              f"{', '.join(missing)}", file=sys.stderr)
        failed = True
    for po_path in catalogs:
        mo_path = po_path[:-3] + ".mo"
        try:
            data, count = build_catalog(po_path)
        except (CatalogError, OSError, UnicodeDecodeError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            failed = True
            continue
        if check:
            print(f"{po_path}: {count} entries OK")
            continue
        with open(mo_path, "wb") as fh:
            fh.write(data)
        print(f"{po_path} -> {mo_path} ({count} entries)")
    if failed:
        print("translation catalogs have errors (see above)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
