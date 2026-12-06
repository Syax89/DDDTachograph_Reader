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
the forms a value takes elsewhere in a file: without spaces, in another case,
a card number without its replacement and renewal indexes, an identifier as
the hexadecimal of its characters, a serial as a decimal number. One left
over raises :class:`PseudonymisationError`, and nothing is exported.
"""
from __future__ import annotations

import copy
import re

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
#: Names of a person (the cardholder, a driver of a vehicle unit).
_NAME_KEYS = {"surname", "firstname", "holder_surname", "holder_first_names",
              "holder_name", "card_holder_name", "driver_name"}
#: The (surname, first names) fields of one person.
_PAIRS = (("surname", "firstname"), ("holder_surname", "holder_first_names"))
_COMPANY_KEYS = {"company_name", "company_or_workshop_name"}
_COMPANY_PARENTS = {"company_info", "companyinfo", "company"}
#: Keys holding "card" that are not a card number.
_NOT_A_CARD_NUMBER = re.compile(
    r"type|slot|status|inserted|expiry|time|date|nation|region|issuer|structure|"
    r"version|records|count|downloads|application|icc|chip|elements|tlv|serial|"
    r"withdrawal|insertion|label|kind|code|generation|present")


_SERIAL_KINDS = {"vu", "sensor", "gnss", "rcm", "icc", "seal", "serial"}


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
    return re.sub(r"\s", "", text).upper()


def _removed(value):
    """What *value* becomes when it is removed: an empty container, ``None``, or a dash."""
    if isinstance(value, (dict, list, tuple, set)):
        return type(value)()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return None
    return REMOVED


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
            "manufacturer") or "latitude" in key or "longitude" in key or \
            "public_key" in key or "modulus" in key or "exponent" in key:
        return "removed"
    if key == "signature" and isinstance(value, (str, bytes, bytearray)):
        return "removed"
    if key in _NAME_KEYS:
        return "name"
    if key in _COMPANY_KEYS or key == "name" and context and context[-1] in _COMPANY_PARENTS:
        return "company"
    if key == "workshop_name":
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
        self.done_dicts: set[int] = set()   # a dict shared by two parents is done once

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
            key = (kind, re.sub(r"\s", "", original).upper())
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
            self.done_dicts.add(id(node))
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
                    done[raw_key] = _removed(value)
                elif kind == "name" and isinstance(value, str):
                    done[raw_key] = node.get(raw_key)    # set by _person or below
                    if _meaningful(value) and not self._paired(node, key):
                        done[raw_key] = self.placeholder("name", value)
                elif kind is not None and not isinstance(value, dict):
                    done[raw_key] = self._scalar_or_list(kind, value)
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

    def _scalar_or_list(self, kind, value):
        if isinstance(value, (list, tuple, set)):
            items = [self._scalar_or_list(kind, item) for item in value]
            return type(value)(items) if not isinstance(value, set) else set(items)
        if isinstance(value, dict):
            return value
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
        """``(pattern, placeholder)``: every form an original value can take."""
        found = []
        for original, (kind, label) in self.originals.items():
            for text, loose in self._spellings(kind, original):
                found.append((len(text), self._pattern(kind, text, loose), label))
        if self.source_path:
            path = str(self.source_path)
            parts = re.split(r"[\\/]", path)
            stem = re.sub(r"\.[^.]*$", "", parts[-1])
            folder = path[:len(path) - len(parts[-1])].rstrip("\\/")
            for text in {path, stem, folder}:
                if len(text) >= 4:
                    found.append((len(text), re.compile(re.escape(text), re.I), REMOVED))
        found.sort(key=lambda item: -item[0])
        return [(pattern, label) for _length, pattern, label in found]

    @staticmethod
    def _spellings(kind, original):
        """``(text, loose)``; *loose* = may have spaces between its characters."""
        if kind in ("name", "company", "workshop"):
            return [(original, False)] if len(original) >= 2 else []
        compact = re.sub(r"\s", "", original)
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
        return [(text, loose) for text, loose in spellings if len(text) >= 4]

    @staticmethod
    def _pattern(kind, text, loose):
        if loose:
            body = r"\s*".join(re.escape(ch) for ch in text)
        else:
            body = r"\s+".join(re.escape(word) for word in text.split())
        if kind in ("name", "company", "workshop") or len(text) < 8:
            body = rf"(?<![0-9A-Za-z]){body}(?![0-9A-Za-z])"
        return re.compile(body, re.I)

    def scrub(self, node, forms):
        if isinstance(node, dict):
            return {self._scrub_text(key, forms) if isinstance(key, str) else key:
                    self.scrub(value, forms) for key, value in node.items()}
        if isinstance(node, list):
            return [self.scrub(item, forms) for item in node]
        if isinstance(node, tuple):
            return tuple(self.scrub(item, forms) for item in node)
        if isinstance(node, set):
            return {self.scrub(item, forms) for item in node}
        if isinstance(node, str):
            return self._scrub_text(node, forms)
        return node

    @staticmethod
    def _scrub_text(text, forms):
        for pattern, label in forms:
            if pattern.search(text):
                text = pattern.sub(label, text)
        return text

    def leftovers(self, node, forms, path="$"):
        """Paths where an original value is still found (empty when clean)."""
        found = []
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(key, str) and self._hit(key, forms):
                    found.append(f"{path} (key)")
                found += self.leftovers(value, forms, f"{path}.{key}")
        elif isinstance(node, (list, tuple, set)):
            for index, item in enumerate(node):
                found += self.leftovers(item, forms, f"{path}[{index}]")
        elif isinstance(node, (str, int)) and not isinstance(node, bool):
            if self._hit(str(node), forms):
                found.append(path)
        return found

    @staticmethod
    def _hit(text, forms):
        return any(pattern.search(text) for pattern, _label in forms)


def pseudonymise(data, source_path=None):
    """A pseudonymised deep copy of *data*; *data* itself is not changed.

    *source_path* is the opened file: its name and directory are removed from
    every text too (file names often hold a name, a card number or a plate).
    Raises :class:`PseudonymisationError` when an original value is left.
    """
    worker = _Pseudonymiser(source_path)
    result = worker.replace(copy.deepcopy(data), [])
    forms = worker.forms()
    result = worker.scrub(result, forms)
    metadata = result.setdefault("metadata", {}) if isinstance(result, dict) else {}
    if isinstance(metadata, dict):
        metadata["filename"] = ""
        metadata["pseudonymised"] = True
        metadata["pseudonymised_note"] = NOTE
    left = worker.leftovers(result, forms)
    if left:
        raise PseudonymisationError(
            f"{len(left)} personal value(s) could not be replaced, first at {left[0]}")
    return result


def is_pseudonymised(data):
    """Whether *data* is a copy made by :func:`pseudonymise`."""
    metadata = data.get("metadata") if isinstance(data, dict) else None
    return isinstance(metadata, dict) and metadata.get("pseudonymised") is True
