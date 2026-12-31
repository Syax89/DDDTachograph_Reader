"""The list of revoked authority certificates built into the program.

The ERCA publishes no CRL and no OCSP service: the status of its certificates
is on the JRC web site, and whoever relies on a certificate has to check it
there (ERCA Generation 2 Certificate Policy v1.0, sections 4.1.10 and 7.2).
The reader works offline, so it carries a copy of what the JRC marks as
revoked, with the page it was read from and the day it was read
(``certs/revoked_certificates.json``). The copy is renewed at every release
(``scripts/update_revoked_certificates.py``); it can be out of date.

What a match means, and what it does not:

* The JRC tables give an *end of validity* date and no date of revocation. A
  file signed before the revocation is not shown to be false by it, and a file
  signed after it cannot be told from one signed before. So a match is never
  a verdict of tampering: the file keeps its signature results, and the
  signatures cannot make it "verified" (the caller decides, see
  ``app/engine.py``).
* Nothing is looked up on the network.

A certificate is matched by its reference (the key identifier, CHR/CAR) and,
when the certificate is at hand, by the hash of the whole certificate: the
SHA-1 of the generation-1 table (``SHA-1(C)``) or the SHA-256 of the
generation-2 one (``SHA-2(C)``). A match by either is a match.

A key identifier is not always unique in the JRC tables: a few appear on two
certificates with different hashes. An entry whose reference another
certificate of its page also carries is marked ``reference_shared``; for it the
reference alone proves nothing when the certificate itself is at hand, and the
hash decides (a twin that is not revoked is not flagged). With no certificate
bytes to compare, the reference is what there is, and it matches.
"""
import hashlib
import json
import logging
import os

_log = logging.getLogger("SignatureValidator")

#: The list shipped with the program, next to the ERCA roots.
DEFAULT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "certs", "revoked_certificates.json")

GENERATIONS = ("G1", "G2")
#: The hash columns of the JRC tables, by their key in the list.
HASHES = ("sha1", "sha256")


def _hex(value):
    """Upper-case hex of *value* (bytes or hex text); ``""`` for nothing."""
    if value is None:
        return ""
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).hex().upper()
    return str(value).replace(" ", "").upper()


class RevocationList:
    """Revoked certificates of each generation, with where they were read."""

    def __init__(self, entries=None, source=None, read_on="", error=""):
        self.entries = {gen: list((entries or {}).get(gen) or [])
                        for gen in GENERATIONS}
        self.source = source or {}
        self.read_on = read_on or ""
        #: Why the list could not be loaded, or ``""``.
        self.error = error

    @property
    def available(self):
        return not self.error

    def info(self):
        """What the list is, for a report: where from, read on, how many."""
        return {"read_on": self.read_on,
                "source": self.source.get("name", ""),
                "pages": dict(self.source.get("pages") or {}),
                "revoked": {gen: len(items) for gen, items in self.entries.items()},
                "available": self.available}

    def find(self, generation, *, references=(), certificates=()):
        """The revoked certificates a chain touches.

        *references* is ``[(where, reference)]`` or ``[(where, reference,
        certificate)]``: the key identifiers the chain names (the CAR of the end
        certificate, the CHR and CAR of the MSCA certificate), each with the
        bytes of the certificate it identifies when the chain has them.
        *certificates* is ``[(where, bytes)]``: the certificates themselves.
        Returns one dict per revoked certificate found, once each.
        """
        found, seen = [], set()
        entries = self.entries.get(generation) or []
        by_reference = {_hex(item.get("reference")): item for item in entries}
        by_hash = {}
        for item in entries:
            for name in HASHES:
                if item.get(name):
                    by_hash[(name, _hex(item[name]))] = item

        def add(item, where, matched_by):
            key = _hex(item.get("reference")) or _hex(item.get("sha1")) \
                or _hex(item.get("sha256"))
            if key in seen:
                return
            seen.add(key)
            found.append({
                "generation": generation,
                "where": where,
                "matched_by": matched_by,
                "reference": _hex(item.get("reference")),
                "sha1": _hex(item.get("sha1")),
                "sha256": _hex(item.get("sha256")),
                "country": item.get("country", ""),
                "equipment": item.get("equipment", ""),
                "end_of_validity": item.get("end_of_validity", ""),
                "list_read_on": self.read_on,
            })

        for where, reference, *rest in references:
            item = by_reference.get(_hex(reference))
            if item is None or not _hex(reference):
                continue
            certificate = rest[0] if rest else None
            if item.get("reference_shared") and certificate and any(
                    item.get(name) for name in HASHES):
                # Another certificate carries this identifier: the certificate
                # itself decides, by the hash the table gives for the revoked one.
                if not any(item.get(name) and hashlib.new(name, bytes(certificate)).hexdigest()
                           .upper() == _hex(item[name]) for name in HASHES):
                    continue
            add(item, where, "reference")
        for where, certificate in certificates:
            if not certificate:
                continue
            for name in HASHES:
                digest = hashlib.new(name, bytes(certificate)).hexdigest().upper()
                item = by_hash.get((name, digest))
                if item is not None:
                    add(item, where, name)
        return found


def load(path=None):
    """Read the list at *path* (the one shipped with the program by default).

    A file that is missing or unreadable gives an *unavailable* list, never an
    exception: the reader then says revocation was not checked.
    """
    path = path or DEFAULT_PATH
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
        generations = raw["generations"]
        entries = {}
        for gen in GENERATIONS:
            items = generations.get(gen) or []
            for item in items:
                if not _hex(item.get("reference")) and not any(
                        _hex(item.get(name)) for name in HASHES):
                    raise ValueError(f"an entry of {gen} has no reference and no hash")
            entries[gen] = items
        source = raw.get("source") or {}
        return RevocationList(entries, source, str(source.get("read_on") or ""))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        _log.warning("The list of revoked certificates (%s) could not be read: %s",
                     path, exc)
        return RevocationList(error=str(exc) or exc.__class__.__name__)


_default = None


def default_list():
    """The shipped list, read once."""
    global _default
    if _default is None:
        _default = load()
    return _default


def describe(match):
    """One English line for a match, for the technical details."""
    where = match.get("where", "certificate")
    place = f"{match['country']}, " if match.get("country") else ""
    end = (f", end of validity published as {match['end_of_validity']}"
           if match.get("end_of_validity") else "")
    ident = match.get("reference") or match.get("sha1") or match.get("sha256")
    return f"{where} ({place}{ident}{end})"
