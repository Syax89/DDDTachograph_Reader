"""A pseudonymised copy of a parsed download, for the exports (F03, decision D-7).

A fleet manager may need to hand a report to someone who must not learn who
the driver is: a consultant, a trainer, a support request. ``pseudonymise``
returns a deep copy of the parsed result in which

* names, card numbers, the licence number, plates, VINs, the serial numbers
  of the vehicle unit, the motion sensor, the GNSS facility, the remote
  communication module, the card chip and the seals, and the names of
  companies and workshops are replaced by numbered placeholders
  (``Driver 1``, ``CARD-0001``, ``LICENCE-0001``, ``PLATE-0001``, ``VIN-0001``,
  ``VU-0001``, ``SENSOR-0001``, ``ICC-0001``, ``Company 1``, ``Workshop 1``…).
  The same original value gets the same placeholder throughout the copy, so
  the records of one card or one vehicle still go together;
* the birth date, addresses, GNSS coordinates, the source file's name and
  hash, and every raw or hexadecimal rendering of the file's bytes
  (certificates' holder references and keys, raw tags, signatures) are
  removed;
* activities, events, faults, speeds, distances, calibrations, manufacturer
  and type codes, and the analysis results are kept.

The placeholders are numbered in the order the values are met, not hashed: a
hash of a card number is undone by trying every number. No key is kept, so the
copy cannot be turned back. It is a pseudonymisation, not an anonymisation:
the dates and activities can still point at a person.

Before the copy is returned it is searched for every original value, also in
the forms a value takes elsewhere in a file: with or without spaces, dashes or
dots ("AB-123-CD" is "AB123CD"), in another case, a name written together
("MarioRossi", "rossi.mario"), a card number without its replacement and
renewal indexes, an identifier as the hexadecimal of its characters, a serial
as a decimal number (also a serial printed as hex without "0x"). The removed
birth date, addresses and positions are searched too, so a copy of them in a
note goes as well. A person's name is recognised under any field named after
one (``owner_name``, ``full_name``…); a short name ("Li") is matched as a
name, not as the word "li"; accents do not hide a name ("Müller", "MULLER",
"Mueller"). Each text is scanned once: field names, the placeholders and the
program's own note are never rewritten, and a value that is only a one-word
name is left as a code of the file (a driver called Rest does not rename the
activity REST). One value left
over raises :class:`PseudonymisationError`, and nothing is exported.
"""
from __future__ import annotations

import copy
import re
import unicodedata

#: Written in the exports (in English, like their other texts).
NOTE = ("Pseudonymised export: names, card numbers, licence, plates, VIN, serial numbers, "
        "company and workshop details replaced; birth date, addresses, GNSS coordinates and "
        "the source file name removed. Pseudonymised, not anonymised: dates and activities "
        "can still identify a person.")
LABEL = "Pseudonymised"
#: What a removed text becomes; a removed number becomes ``None`` (the reports
#: format coordinates as numbers and print nothing for a missing one).
REMOVED = "\u2014"

#: Values that stand for "nothing recorded": never collected, never replaced.
_SENTINELS = {"", "N/A", "NA", "NONE", "NULL", "UNKNOWN", "-", "\u2014", "?", "0"}

_FORMATS = {
    "name": "Driver {n}",
    "company": "Company {n}",
    "workshop": "Workshop {n}",
    "card": "CARD-{n:04d}",
    "licence": "LICENCE-{n:04d}",
    "plate": "PLATE-{n:04d}",
    "vin": "VIN-{n:04d}",
    "vu": "VU-{n:04d}",
    "sensor": "SENSOR-{n:04d}",
    "gnss": "GNSS-{n:04d}",
    "rcm": "RCM-{n:04d}",
    "icc": "ICC-{n:04d}",
    "seal": "SEAL-{n:04d}",
    "serial": "SERIAL-{n:04d}",
}

#: Sub-trees that are nothing but the file's bytes: emptied.
_EMPTIED = {"raw_tags", "_rawtags"}
#: Keys whose value is removed whatever it is.
_REMOVED_KEYS = {
    "birth_date", "filename", "file_path", "source_path", "file_sha256",
    "historical_info", "historical_bytes", "raw_string", "raw_text", "raw",
    "hex", "card_bytes", "chr", "public_point", "signature_r", "signature_s",
    "signature_raw", "certificate_signature",
}
#: Removed values that are personal on their own, so a copy of them in a text
#: (a note, a description) is removed too. Key material, signatures and raw
#: bytes are removed but not searched: they say nothing about a person in a
#: text, and there are thousands of them.
_SEARCHED_REMOVED = re.compile(
    r"birth_date|filename|file_path|source_path|file_sha256|chr|.*address.*|"
    r".*latitude.*|.*longitude.*|(?:.*_)?(?:lat|lon|lng)(?:_.*)?")
#: A coordinate, in degrees or raw, wherever it is (``latitude_raw`` under
#: ``gnss_place.geo``, ``lat`` under ``position``…): removed in its field.
_COORDINATE_KEY = re.compile(r"latitude|longitude|(?:^|_)(?:lat|lon|lng)(?:_|$)")
#: A removed text shorter than this is not searched (it would hit common words).
_MIN_SEARCHED = 4
#: Names of a person (the cardholder, a driver of a vehicle unit).
_NAME_KEYS = {"surname", "firstname", "holder_surname", "holder_first_names",
              "holder_name", "card_holder_name", "driver_name"}
#: Any other field named after a person's name (``owner_name``, ``full_name``,
#: ``display_name``, ``last_name``, ``co_driver_name``…): the parser does not
#: publish these today, a later one may.
_PERSON_NAME_KEY = re.compile(
    r"(?:^|_)(?:sur|first|last|middle|given|family|full|display|birth|maiden|nick|user|"
    r"owner|holder|driver|co_?driver|person|people|cardholder|controller|officer|"
    r"technician|fitter|employee|contact|signatory)_?(?:first_?)?names?$")
#: Fields whose value is a code of the file (the activity REST, the slot First):
#: a whole value equal to a one-word name is that code there, not the person.
_CODE_KEY = re.compile(
    r"(?:^|_)(?:activity|activities|slot|status|state|type|kind|code|purpose|mode|unit|"
    r"direction|category|generation|result|origin|source|level|reasons?|rule|verdict|"
    r"condition|crew|manning)$")
#: A field name as the parsers write it ("day_distance_km"): never rewritten.
#: Any other key (a name, a plate, a date used as a key) is a value.
_FIELD_NAME = re.compile(r"[a-z][a-z0-9_]*")
#: Numbers of the download's own layout and measures: an offset, a length, a
#: size, a count, an index, a tag, a pointer, an odometer reading ("offset",
#: "record_size", "no_of_records", "odometer_withdrawal_km"). An *integer*
#: under one of these keys is a position or a quantity, never a person's value,
#: so it is neither replaced nor checked (QA, a real VU: 44 odometer readings
#: and 2 offsets equal by chance to a removed 5-digit number). The key must
#: also be no personal field (:func:`_category` gives None), and a text under
#: it is replaced and checked like any other.
_TECHNICAL_KEY = re.compile(
    r"(?:^|_)(?:offsets?|lengths?|sizes?|counts?|index|indexes|indices|tags?|tag_id|"
    r"pointers?)$|^(?:no|number)_of_|(?:^|_)odometer(?:_|$)")
#: A number shorter than this is as likely to be a quantity of the download (an
#: offset, a length, an odometer reading: up to 7 digits; a position in
#: tenths of a minute) as the decimal of a serial number. It is searched only
#: in a text, as a word of its own ("serial 1234567"), never inside a longer
#: word or number and never as the whole of an integer field. A number of 8
#: digits or more is searched everywhere, as before. Below 5 digits a number
#: is not searched at all.
_WORD_DIGITS = 8
_MIN_DIGITS = 5
#: The (surname, first names) fields of one person.
_PAIRS = (("surname", "firstname"), ("holder_surname", "holder_first_names"))
_COMPANY_KEYS = {"company_name", "company_or_workshop_name"}
_COMPANY_PARENTS = {"company_info", "companyinfo", "company"}
#: A company or a workshop under its bare name (the G1 vehicle unit's
#: calibration and download records, its list of workshops).
_COMPANY_SHORT = {"company", "companies", "company_or_workshop"}
_WORKSHOP_SHORT = {"workshop", "workshops"}
_WORKSHOP_PARENTS = {"workshop", "workshops", "workshop_info"}
#: Keys holding "card" that are not a card number.
_NOT_A_CARD_NUMBER = re.compile(
    r"type|slot|status|inserted|expiry|time|date|nation|region|issuer|structure|"
    r"version|records|count|downloads|application|icc|chip|elements|tlv|serial|"
    r"withdrawal|insertion|label|kind|code|generation|present")


_SERIAL_KINDS = {"vu", "sensor", "gnss", "rcm", "icc", "seal", "serial"}
#: What an identifier may have between its characters: "AB 123 CD", "AB-123-CD",
#: "AB.123.CD", "AB_123_CD", "AB/123/CD" and "ab123cd" are one plate.
_SEPARATORS = r"[\s./_\-]"


#: The accented forms of a letter, so "MULLER" on the card finds "Müller" in a
#: text and the other way round (``re.I`` adds the lower case).
_ACCENTS = {
    "A": "AÀÁÂÃÄÅĀĂĄ", "C": "CÇĆČ", "D": "DĎĐ", "E": "EÈÉÊËĒĖĘĚ", "G": "GĞĢ",
    "I": "IÌÍÎÏĪĮİ", "L": "LĹĻĽŁ", "N": "NÑŃŅŇ", "O": "OÒÓÔÕÖØŌŐ", "R": "RŔŘ",
    "S": "SŚŞŠ", "T": "TŢŤ", "U": "UÙÚÛÜŪŮŰŲ", "Y": "YÝŸ", "Z": "ZŹŻŽ",
}
_UNFOLDED = {"ß": "SS", "Ø": "O", "ø": "o", "Ł": "L", "ł": "l", "Đ": "D", "đ": "d",
             "Æ": "AE", "æ": "ae", "Œ": "OE", "œ": "oe"}


def _ascii(text):
    """*text* without accents: "Müller" is "Muller", "Weiß" is "Weiss"."""
    text = "".join(_UNFOLDED.get(ch, ch) for ch in text)
    return "".join(ch for ch in unicodedata.normalize("NFKD", text)
                   if not unicodedata.combining(ch))


#: What a name may lose or gain inside a word: "D'ANGELO" is also "DANGELO",
#: "ANNE-MARIE" also "ANNE MARIE" and "ANNEMARIE".
_NAME_JOINS = r"[\s._'’`\-]*"
_LIGATURES = {"AE": "Æ", "OE": "Œ"}


def _letters(word):
    """A pattern for *word* (without accents) that also matches its accented forms."""
    out, index = [], 0
    while index < len(word):
        pair = word[index:index + 2].upper()
        if pair == "SS":
            out.append("(?:SS|ß)")
            index += 2
            continue
        if pair in _LIGATURES:              # "AEGIR" is also "ÆGIR", "OEUVRE" "ŒUVRE"
            first, second = (f"[{_ACCENTS[ch]}]" for ch in pair)
            out.append(f"(?:{first}{second}|{_LIGATURES[pair]})")
            index += 2
            continue
        ch = word[index]
        if ch in "'’`-":
            out.append(_NAME_JOINS)
            index += 1
            continue
        accents = _ACCENTS.get(ch.upper())
        out.append(f"[{accents}]" if accents else re.escape(ch))
        if ch.upper() in "AOU" and word[index + 1:index + 2].upper() != "E":
            out.append("E?")        # "MULLER" is also "MUELLER" (Ü written out)
        index += 1
    return "".join(out)


def _compact(text):
    """*text* without spaces, dashes and dots (the form identifiers are compared in)."""
    return re.sub(_SEPARATORS, "", text)


def _serial_core(text):
    """The serial number one device's renderings share.

    An ExtendedSerialNumber is printed as 8 bytes of hex, as the decimal of its
    first 4 bytes alone, or as ``"<decimal> · MM/YY · maker"``: all three get
    the one placeholder of that device.
    """
    match = re.fullmatch(r"(?:0x)?([0-9A-Fa-f]{16}|[0-9A-Fa-f]{8})", text)
    if match and not text.isdigit():
        return str(int(match.group(1)[:8], 16))
    match = re.match(r"(\d{3,})(?!\w)", text)
    if match:
        return str(int(match.group(1)))
    return _compact(text).upper()


def _serial_spellings(original):
    """The other renderings of one device's ExtendedSerialNumber.

    Its 8 bytes are the serial (4 bytes), the month and year (BCD), the
    equipment type and the maker. It is printed as the 16 hex digits, as the
    decimal of the serial, or as ``"<decimal> · MM/YY · maker"``. From any of
    them: the decimal, the serial's 8 hex digits and, with the month and year,
    the first 12. The month, the year and the maker alone identify nobody and
    are kept (the maker is also a field of its own).
    """
    text = str(original).strip()
    compact = _compact(text)
    month_year = None
    match = re.fullmatch(r"(?:0x)?([0-9A-Fa-f]{16}|[0-9A-Fa-f]{8})", compact)
    if match and not compact.isdigit():
        number = int(match.group(1)[:8], 16)
        if len(match.group(1)) == 16:
            month_year = match.group(1)[8:12]
    else:
        match = re.match(r"(\d{3,})(?!\w)(?:\D*?(\d{2})/(\d{2}))?", text)
        if not match:
            return []
        number = int(match.group(1))
        if match.group(2):
            month_year = match.group(2) + match.group(3)
    found = [(f"{number:08X}", False)]
    if number >= 10000:
        found.append((str(number), False))
    if month_year:
        found.append((f"{number:08X}{month_year}", False))
    return found


def _removed(value):
    """What *value* becomes when it is removed: an empty container, ``None``, or a dash."""
    if isinstance(value, (dict, list, tuple, set)):
        return type(value)()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return None
    return REMOVED


_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December")


def _date_spellings(day, month, year):
    """The ways a date (a birth date) is written: never its year alone.

    Day, month and year with "/", ".", "-" or a space, with or without the
    leading zeros, the year in 4 or 2 digits; year first; the 8 digits
    together; the month by its English name, whole or in 3 letters. The year
    alone ("since 1980") is not the date and is kept.
    """
    found = []
    days, months = {day, str(int(day))}, {month, str(int(month))}
    for sep in ("/", ".", "-", " "):
        for d in days:
            for m in months:
                found += [f"{d}{sep}{m}{sep}{year}", f"{d}{sep}{m}{sep}{year[2:]}",
                          f"{year}{sep}{m}{sep}{d}"]
    found += [f"{day}{month}{year}", f"{year}{month}{day}"]
    name = _MONTHS[int(month) - 1]
    for d in days:
        for written in (name, name[:3]):
            found += [f"{d} {written} {year}", f"{written} {d}, {year}", f"{written} {d} {year}"]
    return [(text, False) for text in found]


def _removed_spellings(original):
    """The forms of a removed value searched in the texts: ``(text, loose)``."""
    spellings = [(original, False)]
    number = re.fullmatch(r"(-?\d+)\.(\d+)", original)
    if number:
        # A position printed with fewer decimals, rounded or cut, down to 2
        # (about 1 km), or with a decimal comma; always a number of its own.
        value = float(original)
        whole, decimals = number.groups()
        for places in range(2, min(len(decimals), 7)):
            spellings.append((f"{value:.{places}f}", False))
            spellings.append((f"{whole}.{decimals[:places]}", False))
        spellings += [(text.replace(".", ","), False) for text, _loose in list(spellings)]
    date = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", original)
    if date:
        year, month, day = date.groups()
        spellings += _date_spellings(day, month, year)
    date = re.fullmatch(r"(\d{2})[/.](\d{2})[/.](\d{4})", original)
    if date:
        day, month, year = date.groups()
        spellings += _date_spellings(day, month, year)
    seen = []
    for text, loose in spellings:
        if len(text) >= _MIN_SEARCHED and (text, loose) not in seen:
            seen.append((text, loose))
    return seen


class PseudonymisationError(Exception):
    """A personal value is still in the copy: the export must not be written."""


def _identifier(value):
    """Whether a text looks like an identifier: letters/digits with a digit."""
    text = re.sub(r"\s", "", value)
    return len(text) >= 4 and any(ch.isdigit() for ch in text) and text.isalnum()


def _meaningful(value):
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, int):
        return value > 0
    return isinstance(value, str) and value.strip().upper() not in _SENTINELS


def _technical(key, value):
    """Whether *value* is a number of the file's layout (:data:`_TECHNICAL_KEY`).

    Only up to 7 digits (:data:`_WORD_DIGITS`): an integer of 8 digits or more
    under such a key (``tag=439041101``) is checked like any other, as it can
    be an identifier written as a number.
    """
    return isinstance(value, int) and not isinstance(value, bool) and bool(key) \
        and len(str(abs(value))) < _WORD_DIGITS \
        and bool(_TECHNICAL_KEY.search(key)) and _category(key, [], value) is None


def _serial_kind(key, context):
    where = " ".join(context + [key])
    for marker, kind in (("seal", "seal"), ("rcm", "rcm"), ("gnss", "gnss"),
                         ("sensor", "sensor"), ("motion", "sensor"),
                         ("icc", "icc"), ("ic_", "icc"), ("chip", "icc"),
                         ("card", "icc"), ("vu", "vu"), ("vehicle_unit", "vu")):
        if marker in where:
            return kind
    return "serial"


def _category(key, context, value):
    """The kind of personal value under *key*, ``"removed"``, or ``None``."""
    if key in _REMOVED_KEYS or key.endswith("_hex") or "address" in key and not key.startswith(
            "manufacturer") or _COORDINATE_KEY.search(key) or \
            "public_key" in key or "modulus" in key or "exponent" in key:
        return "removed"
    if key == "signature" and isinstance(value, (str, bytes, bytearray)):
        return "removed"
    if key in _NAME_KEYS or _PERSON_NAME_KEY.search(key):
        return "name"
    if key in {"driver", "co_driver", "codriver"} and isinstance(value, str):
        return "name"           # the G1 vehicle unit's "SURNAME FIRSTNAME" of a record
    if key in _COMPANY_KEYS or key == "name" and context and context[-1] in _COMPANY_PARENTS:
        return "company"
    if key in _COMPANY_SHORT and isinstance(value, (str, list, tuple, set)):
        return "company"
    if key == "workshop_name" or key in _WORKSHOP_SHORT and isinstance(
            value, (str, list, tuple, set)) or key == "name" and context \
            and context[-1] in _WORKSHOP_PARENTS:
        return "workshop"
    if key == "licence_number":
        return "licence"
    if "plate" in key or key in {"vrn", "registration_number", "vehicle_registration_number"}:
        return "plate"
    if re.fullmatch(r"(calibration_)?vins?(_at_calibration)?", key):
        return "vin"
    if "serial" in key or "seal_identifier" in key:
        return _serial_kind(key, context)
    if "card" in key and not _NOT_A_CARD_NUMBER.search(key):
        if key in {"card_number", "card_numbers"} or isinstance(value, str) and _identifier(value):
            return "card"
        if isinstance(value, (list, tuple, set)):
            return "card"
    return None


class _Pseudonymiser:
    def __init__(self, source_path=None):
        self.placeholders: dict[tuple[str, str], str] = {}
        self.counters: dict[str, int] = {}
        self.originals: dict[str, tuple[str, str]] = {}   # original -> (kind, placeholder)
        self.source_path = source_path
        # A dict shared by two parents is done once. The dict itself is kept
        # here, not only its id: an id is unique only while its object lives.
        self.done_dicts: dict[int, dict] = {}

    # ── placeholders ──────────────────────────────────────────────────────

    def placeholder(self, kind, value):
        original = str(value).strip()
        if original in self.placeholders.values():
            return original
        if kind in _SERIAL_KINDS:
            key = (kind, _serial_core(original))
        elif kind == "name":            # "MARIO ROSSI" and "ROSSI MARIO": one person
            key = (kind, " ".join(sorted(original.upper().split())))
        else:
            key = (kind, _compact(original).upper())
        if key not in self.placeholders:
            self.counters[kind] = self.counters.get(kind, 0) + 1
            self.placeholders[key] = _FORMATS[kind].format(n=self.counters[kind])
        self.originals.setdefault(original, (kind, self.placeholders[key]))
        return self.placeholders[key]

    # ── the walk by field name ────────────────────────────────────────────

    def replace(self, node, context):
        if isinstance(node, dict):
            if id(node) in self.done_dicts:
                return node
            self.done_dicts[id(node)] = node
            self._person(node)
            done = {}
            for raw_key, value in node.items():
                key = str(raw_key).lower()
                if key in _EMPTIED:
                    done[raw_key] = _removed(value)
                    continue
                if isinstance(value, (bytes, bytearray)):
                    done[raw_key] = REMOVED
                    continue
                kind = _category(key, context, value)
                if kind not in (None, "removed") and self._twin_base(node, key, context) \
                        and not isinstance(value, (dict, list, tuple, set)):
                    done[raw_key] = value        # given its base's placeholder below
                    continue
                if kind == "removed":
                    if _SEARCHED_REMOVED.fullmatch(key) and not key.startswith("manufacturer"):
                        self._note_removed(value)
                    done[raw_key] = _removed(value)
                elif kind == "name" and isinstance(value, str):
                    done[raw_key] = node.get(raw_key)    # set by _person or below
                    if _meaningful(value) and not self._paired(node, key):
                        done[raw_key] = self.placeholder("name", value)
                elif kind is not None and not isinstance(value, dict):
                    done[raw_key] = self._scalar_or_list(kind, value, context + [key])
                else:
                    done[raw_key] = self.replace(value, context + [key])
            # A "…_label"/"…_decoded" twin shows its base's value: same placeholder.
            for raw_key in list(done):
                key = str(raw_key).lower()
                base = self._twin_base(node, key, context)
                twin = node.get(raw_key)
                if base is None or not _meaningful(twin) or isinstance(twin, (dict, list, tuple, set)):
                    continue
                kind = _category(base, context, node[base])
                if _meaningful(node[base]):
                    done[raw_key] = done[base]
                    self.originals.setdefault(str(twin).strip(), (kind, done[base]))
                else:
                    done[raw_key] = self.placeholder(kind, twin)
            node.clear()
            node.update(done)
            return node
        if isinstance(node, list):
            return [self.replace(item, context) for item in node]
        if isinstance(node, tuple):
            return tuple(self.replace(item, context) for item in node)
        if isinstance(node, set):
            return {self.replace(item, context) for item in node}
        if isinstance(node, (bytes, bytearray)):
            return REMOVED
        return node

    def _note_removed(self, value):
        """Search the texts for *value* too (birth date, address, position)."""
        if isinstance(value, dict):
            for item in value.values():
                self._note_removed(item)
        elif isinstance(value, (list, tuple, set)):
            for item in value:
                self._note_removed(item)
        elif isinstance(value, float) and value:
            self.originals.setdefault(repr(value), ("removed", REMOVED))
        elif isinstance(value, int) and not isinstance(value, bool) and abs(value) >= 1000:
            # A raw coordinate (±DDMM.M × 10: 9°12.5' E is 9125). From 4
            # digits, as a word of its own in a text; one of 1 to 3 digits is
            # within 1°40' of the equator or of Greenwich and places nobody
            # alone, and the position in degrees is searched anyway.
            self.originals.setdefault(str(abs(value)), ("removed", REMOVED))
        elif isinstance(value, str) and _meaningful(value) \
                and len(value.strip()) >= _MIN_SEARCHED:
            text = value.strip()
            self.originals.setdefault(text, ("removed", REMOVED))
            # The street of "Via Sintetica 1, 20100 Milano" is met alone too.
            # A part of one word with no digit (a town, a country) is not
            # searched: it would empty every text that names the place.
            for part in re.split(r"\s*[,;\n]\s*", text):
                if len(part) >= _MIN_SEARCHED and part != text and (
                        any(ch.isdigit() for ch in part) or len(part.split()) > 1):
                    self.originals.setdefault(part, ("removed", REMOVED))

    def _scalar_or_list(self, kind, value, context=()):
        if isinstance(value, (list, tuple, set)):
            items = [self._scalar_or_list(kind, item, context) for item in value]
            return type(value)(items) if not isinstance(value, set) else set(items)
        if isinstance(value, dict):
            # A record in a list under a personal key ("workshops": [{…}]):
            # its own fields are done by their names, like any other dict.
            return self.replace(value, list(context))
        if not _meaningful(value):
            return value
        return self.placeholder(kind, value)

    @staticmethod
    def _twin_base(node, key, context):
        """The key a "…_label"/"…_decoded"/"…_extended" twin repeats, or ``None``."""
        base = re.sub(r"_(label|decoded|extended)$", "", key)
        if base == key or base not in node:
            return None
        value = node[base]
        if isinstance(value, (dict, list, tuple, set)) or _category(base, context, value) in (
                None, "removed"):
            return None
        return base

    @staticmethod
    def _paired(node, key):
        return any(key in pair and set(pair) <= set(node) for pair in _PAIRS)

    def _person(self, node):
        """A surname and first names of one person: one "Driver n", first names blank."""
        for surname_key, first_key in _PAIRS:
            surname, firstname = node.get(surname_key), node.get(first_key)
            if not (isinstance(surname, str) and isinstance(firstname, str)):
                continue
            if not (_meaningful(surname) or _meaningful(firstname)):
                continue
            whole = f"{firstname.strip()} {surname.strip()}".strip()
            label = self.placeholder("name", whole)
            for part in (surname, firstname, f"{surname.strip()} {firstname.strip()}"):
                if _meaningful(part):
                    self.originals.setdefault(part.strip(), ("name", label))
            node[surname_key], node[first_key] = label, ""

    # ── the search by value ───────────────────────────────────────────────

    def forms(self):
        """``(pattern, placeholder, text, kind)``: every form an original value can take.

        *pattern* is ``(kind, text, loose)`` until it is needed: most forms
        never are, and compiling thousands of them took longer than the search.
        """
        found = []
        for original, (kind, label) in self.originals.items():
            for text, loose in self._spellings(kind, original):
                found.append(((kind, text, loose), label, text, kind))
        if self.source_path:
            path = str(self.source_path)
            parts = re.split(r"[\\/]", path)
            stem = re.sub(r"\.[^.]*$", "", parts[-1])
            folder = path[:len(path) - len(parts[-1])].rstrip("\\/")
            for text in {path, stem, folder}:
                if len(text) >= 4:
                    found.append((re.compile(re.escape(text), re.I), REMOVED, text, "path"))
        found.sort(key=lambda item: -len(item[2]))
        return found

    @staticmethod
    def _spellings(kind, original):
        """``(text, loose)``; *loose* = may have spaces between its characters."""
        if kind in ("name", "company", "workshop"):
            if len(original) < 2:
                return []
            spellings = [(_ascii(original), False)]
            if _ascii(original) != original:              # "ÅSE", "ÆGIR" as written
                spellings.append((original, False))
            written_out = original
            for umlaut, letters in (("Ä", "AE"), ("Ö", "OE"), ("Ü", "UE"),
                                    ("ä", "ae"), ("ö", "oe"), ("ü", "ue")):
                written_out = written_out.replace(umlaut, letters)
            if written_out != original:                   # "Müller" is also "Mueller"
                spellings.append((_ascii(written_out), False))
            folded = re.sub(r"(?i)([aou])e", r"\1", _ascii(original))
            if folded != _ascii(original):                # "MUELLER" is also "Müller"
                spellings.append((folded, False))
            return spellings
        if kind == "removed":
            return _removed_spellings(original)
        compact = _compact(original)
        spellings = [(compact, True)]
        if kind == "card" and len(compact) >= 15:
            spellings.append((compact[:-2], True))   # without the two indexes
        if kind == "card" and len(compact) >= 16:
            spellings.append((compact[:13], True))   # owner identification
        if len(compact) >= 5:
            ascii_hex = compact.encode("ascii", "ignore").hex()
            spellings.append((ascii_hex, True))
        if compact.isdigit() and len(compact) >= 5:
            spellings.append((f"{int(compact):x}", True))
        if re.fullmatch(r"0x[0-9a-fA-F]+", compact):
            number = int(compact, 16)
            spellings.append((compact[2:], True))
            if number >= 10000:
                spellings.append((str(number), False))
        if kind in _SERIAL_KINDS:
            spellings += _serial_spellings(original)
        return [(text, loose) for text, loose in spellings
                if len(text) >= 4 and not (text.isdigit() and len(text) < _MIN_DIGITS)]

    @staticmethod
    def _pattern(kind, text, loose):
        if text.isdigit() and len(text) < _WORD_DIGITS:
            # A short number: a word of its own, written as it is (_WORD_DIGITS).
            return re.compile(rf"(?<![0-9A-Za-z]){re.escape(text)}(?![0-9A-Za-z])")
        if loose:
            body = (_SEPARATORS + "*").join(re.escape(ch) for ch in text)
        elif kind in ("name", "company", "workshop"):
            # "Mario Rossi", "MarioRossi", "Mario_Rossi", "mario.rossi", "Müller".
            body = _NAME_JOINS.join(_letters(word) for word in text.split())
        else:
            body = r"\s+".join(re.escape(word) for word in text.split())
        if kind in _SERIAL_KINDS and not loose and not text.isdigit() \
                and re.fullmatch(r"[0-9A-Fa-f]{8}|[0-9A-Fa-f]{12}", text):
            # The serial's first hex digits, also at the start of the 16; after
            # the month and year, the type and maker go with them.
            body = rf"(?<![0-9A-Za-z]){body}"
            if len(text) == 12:
                body += r"(?:[0-9A-Fa-f]{4}(?![0-9A-Za-z]))?"
        elif text.isdigit() or re.fullmatch(r"-?\d+[.,]\d+", text):
            # A number is not part of a longer number.
            body = rf"(?<![0-9]){body}(?![0-9])"
        elif kind in ("name", "company", "workshop", "removed") or len(text) < 8:
            body = rf"(?<![0-9A-Za-z]){body}(?![0-9A-Za-z])"
        if kind == "name" and len(text) < _MIN_SEARCHED and " " not in text:
            # A short name ("Li", "Ng") is also a word: match it as it is
            # written in the file, in capitals or as a name (LI, Li), never
            # as the word "li".
            words = sorted({text, text.upper(), text.title()})
            return re.compile("|".join(
                rf"(?<![0-9A-Za-z]){re.escape(word)}(?![0-9A-Za-z])" for word in words))
        return re.compile(body, re.I)

    def matcher(self, forms):
        """The search of every form, placeholders first (:class:`_Matcher`)."""
        labels = sorted({label for label in self.placeholders.values()} | {REMOVED},
                        key=len, reverse=True)
        return _Matcher(labels, forms, self.single_words)

    @property
    def single_words(self):
        """One-word names ("REST", "FIRST"), upper case, without accents.

        Under a field that holds a code of the file (:data:`_CODE_KEY`: the
        activity REST, the slot First), a value that is nothing but one of
        them is that code, not the person, and is kept. Under any other field
        ("note": "BIANCHI"), and inside a longer text, it is replaced.
        """
        return {_ascii(original).upper() for original, (kind, _label) in self.originals.items()
                if kind in ("name", "company", "workshop") and len(original.split()) == 1}

    def scrub(self, node, matcher, key=None):
        """Every text of *node* with the forms replaced.

        A field name ("day_distance_km") is left as it is; a key that is a
        value (a name, a plate) is scrubbed like any text.
        """
        if isinstance(node, dict):
            return {(self._scrub_text(k, matcher) if isinstance(k, str) and not _FIELD_NAME.fullmatch(k)
                     else k): self.scrub(value, matcher, str(k).lower())
                    for k, value in node.items()}
        if isinstance(node, list):
            return [self.scrub(item, matcher, key) for item in node]
        if isinstance(node, tuple):
            return tuple(self.scrub(item, matcher, key) for item in node)
        if isinstance(node, set):
            return {self.scrub(item, matcher, key) for item in node}
        if isinstance(node, str):
            return self._scrub_text(node, matcher, key)
        return node

    @staticmethod
    def _a_code(text, matcher, key):
        """Whether *text* is a code of the file that equals a one-word name."""
        return bool(key) and bool(matcher.single_words) and matcher.is_code_key(key) \
            and _ascii(text.strip()).upper() in matcher.single_words

    @classmethod
    def _scrub_text(cls, text, matcher, key=None):
        if cls._a_code(text, matcher, key):
            return text
        return matcher.sub(text)

    def leftovers(self, node, matcher, path="$", key=None):
        """Paths where an original value is still found (empty when clean).

        A key is reported when it is an identifier of the file (a record keyed
        by a card number or a plate), when it is a value that still holds a
        personal one, or when a field name is nothing but a name
        ("rossi_mario"). A field name that only contains one as a word is not:
        "day_distance_km" is not a person called Day.
        """
        found = []
        if isinstance(node, dict):
            for k, value in node.items():
                if isinstance(k, str) and self._key_left(k, matcher):
                    found.append(f"{path} (key)")
                found += self.leftovers(value, matcher, f"{path}.{k}", str(k).lower())
        elif isinstance(node, (list, tuple, set)):
            for index, item in enumerate(node):
                found += self.leftovers(item, matcher, f"{path}[{index}]", key)
        elif isinstance(node, int) and not isinstance(node, bool):
            # An integer field: an offset, a length, an odometer reading… is
            # never checked, a short number never (_WORD_DIGITS), and a removed
            # number (a position) is looked for in the texts only.
            if not _technical(key, node) and len(str(abs(node))) >= _WORD_DIGITS \
                    and matcher.hit(str(node), removed=False):
                found.append(path)
        elif isinstance(node, str):
            if self._hit(node, matcher, key):
                found.append(path)
        return found

    def _key_left(self, k, matcher):
        if _compact(k).upper() in matcher.identifiers(self):
            return True
        if not _FIELD_NAME.fullmatch(k):
            return self._hit(k, matcher)
        return matcher.is_whole(k)

    @classmethod
    def _hit(cls, text, matcher, key=None):
        if cls._a_code(text, matcher, key):
            return False
        return matcher.hit(text)

    @property
    def identifiers(self):
        """The identifiers met (cards, plates, VINs, serials…), compacted, upper case."""
        return {_compact(original).upper() for original, (kind, _label) in self.originals.items()
                if kind not in ("name", "company", "workshop", "removed")}


#: Characters a form may have between its own (separators, ``re.I`` aside):
#: the texts and the forms are compared without them.
_NOT_COMPARED = re.compile(r"[\s._/\-'’`]")
#: The lengths of the fragments the forms are looked up by: a form with a
#: piece of six characters is looked up by six (numbers share every short
#: fragment: a download holds thousands of positions), else by three.
_GRAMS = (6, 3)


def _norm(text):
    """*text* as a form is first looked for in it: no accents, upper case, no separators."""
    if not text.isascii():
        text = _ascii(text)
    return _NOT_COMPARED.sub("", text).upper()


def _anchors(text, kind):
    """The pieces of *text* that any match of its form has, contiguous, in a normalised text.

    A name may have an E after A, O or U ("MULLER" is also "MUELLER"): its
    pieces end there.
    """
    literal = _norm(text)
    if kind in ("name", "company", "workshop"):
        return [piece for piece in re.split(r"(?<=[AOU])(?!E)", literal) if piece]
    return [literal] if literal else []


class _Matcher:
    """Every form of every original value, searched in one pass per text.

    The forms behave as one alternation, placeholders first, scanned left to
    right: at each place the first form that matches there wins, and the scan
    goes on after it. A text is first reduced to its normalised letters
    (:func:`_norm`); only the forms that have a piece of three letters (or
    their whole piece, when shorter) in it are tried. The forms left out
    cannot match that text, so the result is the one of the whole
    alternation, and a download with thousands of values and strings stays
    fast. Each form is compiled once; the answer for a text already seen is
    reused.
    """

    def __init__(self, labels, forms, single_words):
        self.single_words = single_words
        self.regexes: list = []          # a compiled pattern, or its (kind, text, loose)
        self.labels: list = []           # the replacement, or None for a placeholder
        self._codes: dict[str, bool] = {}
        anchors = []
        for label in labels:
            self.regexes.append(re.compile(rf"{re.escape(label)}(?![0-9])"))
            self.labels.append(None)
            anchors.append(_anchors(label, "label"))
        for pattern, label, text, kind in forms:
            self.regexes.append(pattern)
            self.labels.append(label)
            anchors.append(_anchors(text, kind))
        # Each form is looked up by the rarest of its longest fragments:
        # "Driver 1" to "Driver 900" share "DRIVER", not "IVER90".
        grams_of = []
        counts: dict[str, int] = {}
        for pieces in anchors:
            grams: set[str] = set()
            for size in _GRAMS:
                grams = {piece[i:i + size] for piece in pieces
                         for i in range(len(piece) - size + 1)}
                if grams:
                    break
            grams_of.append(grams)
            for gram in grams:
                counts[gram] = counts.get(gram, 0) + 1
        self.by_gram: dict[int, dict[str, list[int]]] = {size: {} for size in _GRAMS}
        self.short: dict[str, list[int]] = {}
        self.always: list[int] = []
        for index, pieces in enumerate(anchors):
            if grams_of[index]:
                gram = min(sorted(grams_of[index]), key=counts.__getitem__)
                self.by_gram[len(gram)].setdefault(gram, []).append(index)
            elif pieces:
                self.short.setdefault(max(pieces, key=len), []).append(index)
            else:
                self.always.append(index)
        self._subs: dict[str, str] = {}
        self._hits: dict[tuple[str, bool], bool] = {}
        self._wholes: dict[str, bool] = {}
        self._identifiers = None

    def regex(self, index):
        pattern = self.regexes[index]
        if isinstance(pattern, tuple):
            pattern = self.regexes[index] = _Pseudonymiser._pattern(*pattern)
        return pattern

    def is_code_key(self, key):
        found = self._codes.get(key)
        if found is None:
            found = self._codes[key] = bool(_CODE_KEY.search(key))
        return found

    def identifiers(self, worker):
        if self._identifiers is None:
            self._identifiers = worker.identifiers
        return self._identifiers

    def _candidates(self, text):
        """The forms that can match *text*, in their order; empty when none can replace."""
        norm = _norm(text)
        chosen = set(self.always)
        for size, index in self.by_gram.items():
            if index and len(norm) >= size:
                for i in range(len(norm) - size + 1):
                    found = index.get(norm[i:i + size])
                    if found:
                        chosen.update(found)
        for piece, indexes in self.short.items():
            if piece in norm:
                chosen.update(indexes)
        if not any(self.labels[i] is not None for i in chosen):
            return []
        return sorted(chosen)

    def _matches(self, text):
        """``(match, replacement)`` left to right, as the alternation finds them."""
        candidates = self._candidates(text)
        if not candidates:
            return
        found: dict[int, re.Match | None] = {}
        pos = 0
        while pos <= len(text):
            best, best_index = None, None
            for index in candidates:
                match = found.get(index, False)
                if match is False or match is not None and match.start() < pos:
                    match = self.regex(index).search(text, pos)
                    found[index] = match
                if match is not None and (best is None or match.start() < best.start()):
                    best, best_index = match, index
            if best is None:
                return
            yield best, self.labels[best_index]
            pos = best.end() if best.end() > best.start() else best.end() + 1

    def sub(self, text):
        done = self._subs.get(text)
        if done is None:
            out, pos = [], 0
            for match, label in self._matches(text):
                if label is None:
                    continue
                out.append(text[pos:match.start()])
                out.append(label)
                pos = match.end()
            done = "".join(out) + text[pos:] if out else text
            self._subs[text] = done
        return done

    def hit(self, text, removed=True):
        """Whether a form of a value is in *text*; with *removed* False, not a removed one."""
        found = self._hits.get((text, removed))
        if found is None:
            found = any(label is not None and (removed or label != REMOVED)
                        for _match, label in self._matches(text))
            self._hits[(text, removed)] = found
        return found

    def is_whole(self, text):
        """Whether all of *text* is one form (a field name that is nothing but a name)."""
        found = self._wholes.get(text)
        if found is None:
            found = False
            for index in self._candidates(text):
                if self.regex(index).fullmatch(text):
                    found = self.labels[index] is not None
                    break
            self._wholes[text] = found
        return found


def pseudonymise(data, source_path=None):
    """A pseudonymised deep copy of *data*; *data* itself is not changed.

    *source_path* is the opened file: its name and directory are removed from
    every text too (file names often hold a name, a card number or a plate).
    Raises :class:`PseudonymisationError` when an original value is left.
    """
    worker = _Pseudonymiser(source_path)
    result = worker.replace(copy.deepcopy(data), [])
    matcher = worker.matcher(worker.forms())
    result = worker.scrub(result, matcher)
    metadata = result.setdefault("metadata", {}) if isinstance(result, dict) else {}
    if isinstance(metadata, dict):
        metadata["filename"] = ""
    left = worker.leftovers(result, matcher)
    if left:
        raise PseudonymisationError(
            f"{len(left)} personal value(s) could not be replaced, first at {left[0]}")
    # The program's own note is added after the check: its words ("card",
    # "dates") are not the driver's.
    if isinstance(metadata, dict):
        metadata["pseudonymised"] = True
        metadata["pseudonymised_note"] = NOTE
    return result


def is_pseudonymised(data):
    """Whether *data* is a copy made by :func:`pseudonymise`."""
    metadata = data.get("metadata") if isinstance(data, dict) else None
    return isinstance(metadata, dict) and metadata.get("pseudonymised") is True
