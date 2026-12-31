#!/usr/bin/env python3
"""Rebuild ``certs/revoked_certificates.json`` from the JRC certificate tables.

Run it by hand before every release (the program itself never goes online):

    python scripts/update_revoked_certificates.py            # reads both JRC pages
    python scripts/update_revoked_certificates.py --g1-file dt.html --g2-file st.html

The two pages list every certificate the ERCA issued; a row marked
``class="certificateRevoked"`` (or carrying the "Revoked" icon the pages'
note describes) is a revoked one. The G1 page has the columns country, End of
Validity, certificate reference (the key identifier), equipment and SHA-1(C);
the G2 page adds the Effective Date and gives SHA-2(C) (SHA-256). The End of
Validity is not a date of revocation: the pages give none. An identifier that
two certificates of the page share is marked ``reference_shared`` on a revoked
entry, so that the hash, not the identifier, decides for it. The script refuses
to write when a page has too few rows to be the table it expects, so a changed
layout cannot silently empty the list. (When this was written the G2 page had
no revoked row, so how it will mark one is taken from the page's own note.)
Review the diff, then commit the file with the release.
"""
import argparse
import datetime
import json
import os
import re
import sys
import urllib.request
from html.parser import HTMLParser

PAGES = {
    "G1": "https://dtc.jrc.ec.europa.eu/dtc_public_key_certificates_dt.php.html",
    "G2": "https://dtc.jrc.ec.europa.eu/dtc_public_key_certificates_st.php.html",
}
OUTPUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "certs", "revoked_certificates.json")

#: Fewer rows than this on a page and it is not the table this script reads.
MIN_ROWS = 20

SOURCE_TEXT = {
    "name": ("European Commission, Joint Research Centre (JRC), Digital Tachograph: "
             "public key certificates issued by the ERCA"),
    "how": ("Rows of the tables marked as revoked (class certificateRevoked). The "
            "reference is the Certificate Holder Reference (key identifier, 8 bytes) in "
            "the Certificate column; sha1 is the SHA-1(C) column, the SHA-1 of the whole "
            "certificate as the JRC publishes it (194 bytes for generation 1); the generation 2 "
            "page gives sha256 (SHA-2(C)) instead. reference_shared marks a reference that "
            "another certificate of the same page also carries: the hash then decides."),
    "end_of_validity": ("The date is the table's End of Validity column. It is not the "
                        "date of revocation: the JRC pages do not give one."),
    "policy": ("ERCA Generation 2 Certificate Policy v1.0, sections 4.1.10 and 7.2: no "
               "CRL and no OCSP; the status is published on the JRC site and whoever "
               "relies on a certificate has to check it there."),
}


class _Rows(HTMLParser):
    """The rows of the tables: ``(row class, [cell text, ...])``."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = []
        self._row = None
        self._cell = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "tr":
            self._row = (attrs.get("class") or "", [])
        elif tag == "td" and self._row is not None:
            self._cell = []
        elif tag == "img" and self._row is not None \
                and (attrs.get("alt") or "").lower() == "revoked":
            # The page's note marks a revoked certificate with an icon.
            self._row = (self._row[0] + " certificateRevoked", self._row[1])

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self._row is not None and self._cell is not None:
            self._row[1].append("".join(self._cell).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None


def _iso(date_text):
    day, month, year = date_text.split("/")
    return datetime.date(int(year), int(month), int(day)).isoformat()


def revoked_rows(html, label):
    """The revoked entries of one page, as the JSON file holds them."""
    parser = _Rows()
    parser.feed(html)
    table = []
    for cls, cells in parser.rows:
        # G1: flag, country, end, reference, equipment, SHA-1(C).
        # G2: flag, country, effective, end, reference, equipment, SHA-2(C).
        if len(cells) == 6 and re.fullmatch(r"[0-9A-Fa-f]{16}", cells[3]):
            table.append((cls, "sha1", 40, cells[1], None, cells[2], cells[3], cells[4], cells[5]))
        elif len(cells) == 7 and re.fullmatch(r"[0-9A-Fa-f]{16}", cells[4]):
            table.append((cls, "sha256", 64, cells[1], cells[2], cells[3], cells[4],
                          cells[5], cells[6]))
    if len(table) < MIN_ROWS:
        raise SystemExit(f"{label}: only {len(table)} certificate rows found; "
                         "the page is not the table this script reads")
    # A key identifier carried by two certificates of the page (the JRC reuses a
    # few, with different hashes): the entry says so, and the hash then decides.
    seen = {}
    for row in table:
        seen[row[6].upper()] = seen.get(row[6].upper(), 0) + 1
    entries = []
    for cls, hash_name, hash_len, country, effective, end, reference, equipment, digest in table:
        if "certificateRevoked" not in cls.split():
            continue
        if not re.fullmatch("[0-9A-Fa-f]{%d}" % hash_len, digest):
            raise SystemExit(f"{label}: {reference} has no {hash_name} ({digest!r})")
        entry = {"reference": reference.upper(), hash_name: digest.upper(),
                 "country": country, "equipment": equipment}
        if effective:
            entry["effective_date"] = _iso(effective)
        entry["end_of_validity"] = _iso(end)
        if seen[reference.upper()] > 1:
            entry["reference_shared"] = True
        entries.append(entry)
    return entries


def _read(source):
    if os.path.exists(source):
        with open(source, encoding="utf-8") as handle:
            return handle.read()
    request = urllib.request.Request(source, headers={"User-Agent": "ddd-reader-release-script"})
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 — fixed https URLs
        return response.read().decode("utf-8", "replace")


def build(g1_html, g2_html, read_on):
    """The whole JSON document for the two pages."""
    source = {"name": SOURCE_TEXT["name"], "pages": dict(PAGES), "read_on": read_on}
    source.update({key: SOURCE_TEXT[key] for key in ("how", "end_of_validity", "policy")})
    return {"schema": 1, "source": source,
            "generations": {"G1": revoked_rows(g1_html, "G1"),
                            "G2": revoked_rows(g2_html, "G2")}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--g1-file", default=PAGES["G1"], help="local copy of the G1 page")
    parser.add_argument("--g2-file", default=PAGES["G2"], help="local copy of the G2 page")
    parser.add_argument("--read-on", default=datetime.date.today().isoformat(),
                        help="the day the pages were read (default: today)")
    parser.add_argument("--output", default=OUTPUT)
    args = parser.parse_args(argv)
    document = build(_read(args.g1_file), _read(args.g2_file), args.read_on)
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    with open(args.output, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    counts = {gen: len(items) for gen, items in document["generations"].items()}
    print(f"{args.output}: revoked G1 {counts['G1']}, G2 {counts['G2']}, read on {args.read_on}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
