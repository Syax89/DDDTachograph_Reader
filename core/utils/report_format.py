"""Shared human-readable formatting for report exports (Excel, CSV, PDF).

Centralises the value/record formatting used by every export so the output is
consistent: ISO timestamps become ``YYYY-MM-DD HH:MM``, nested tachograph
structures (card numbers, GNSS positions, vehicle registrations) are rendered
as compact text, internal bookkeeping keys are hidden, and column names are
humanised (``vehicle_plate`` → ``Vehicle Plate``).
"""
import re

from core.utils.activity_stats import is_card_result, compute_activity_totals, recorded_until_seconds

# Tachograph "data not available" sentinels.
_NOT_AVAILABLE_INTS = {0xFFFFFF, 0xFFFFFFFF}
_ISO_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::\d{2}(?:\.\d+)?)?(Z|[+-]\d{2}:\d{2})?")

# Internal bookkeeping keys never shown in exports.
HIDDEN_KEYS = {"source", "raw_tail_hex", "raw_hex", "payload_hex", "header_hex",
               "non_zero_regions", "name", "size", "confidence", "counters_raw",
               # Per-record conformance verdict (Gen2 VU events/faults): like
               # `confidence`, it is analysis bookkeeping carried by the JSON
               # export, not a table column — and it has no translated label.
               "normative", "spec_reference", "conformance_reason",
               "low_confidence_fields", "end_semantics",
               "manufacturer_error_code",
               # Which point-2.70 table was applied to an event/fault type byte
               # and how it assigns it (`assigned`/`reserved`/`manufacturer_
               # specific`/`unknown_version`), plus whether the manufacturer code
               # byte is in the JRC registry: technical status, JSON only.
               "event_fault_version", "type_status", "manufacturer_status",
               # VuCardIWRecord tail (Annex 1B §2.120 / Annex 1C §2.177): the
               # previous-vehicle block, the numeric manual-input flag and the
               # completeness bookkeeping are carried by the model and the JSON
               # export, but the table/export layout is the owner's and stayed
               # unchanged — showing them is a separate decision (it needs a
               # translated label in all 33 catalogs).
               "previous_vehicle", "manual_input_flag",
               "manual_input_flag_meaning", "record_bytes", "record_complete",
               "missing_bytes", "raw_tail_bytes",
               # CardSlotsStatus ('ccccdddd'B, Annex 1B §2.28) complete typing:
               # the numeric nibble and its assignment status stay in the JSON;
               # the short state word is the published value.
               "driver_slot_code", "codriver_slot_code",
               "driver_slot_type", "codriver_slot_type",
               "driver_slot_status", "codriver_slot_status",
               # EntryTypeDailyWorkPeriod assignment status (assigned / not
               # assigned for generation 1 / unknown above the shared six).
               "entry_type_status", "calibration_variant_source",
               "digital_map_version_raw",
               # Technical-data detail: ExtendedSerialNumber / seal subfields,
               # the CardStructureVersion halves, the calibration variant and
               # the unresolved-encoding statuses stay in the JSON export only.
               "card_serial", "card_structure_version_parts",
               "equipment_type_status",
               "month_year_status", "seal_identifier", "calibration_variant",
               "digital_map_version_status", "consent_status", "consent_raw"}

#: Bookkeeping added by the all-TREP decoding pass: status/provenance/diagnostic
#: keys that are not data of the regulation. Regulation data the parent dropped
#: is *shown* instead (see docs/developer/normative-completion.md §10); only the
#: machine facts below stay in the JSON. One named set so the GUI and the exports
#: cannot drift apart; pinned by tests/unit/test_model_only_keys_hidden.py.
BOOKKEEPING_KEYS = frozenset({
    # raw integers duplicating a shown value
    "lock_in_raw", "lock_out_raw", "control_time_raw", "begin_time_raw",
    "end_time_raw", "old_time_raw", "new_time_raw", "consent_raw",
    "last_control_time_raw", "first_overspeed_since_raw", "timestamp_raw",
    "begin_raw", "current_date_time_raw", "activity_raw",
    "calibration_variant_expected", "calibration_variant_mismatch",
    # Structured serial companions: the panels show one compact scalar
    # ('<serial> · MM/YY · manufacturer'), the dict stays in the JSON.
    "vu_serial_decoded", "sensor_serial_decoded", "sensor_gnss_serial_decoded",
    # One column per serial datum: the compact decoded form is the column, the raw
    # hex of the same bytes stays in the JSON (two columns for one datum, with
    # labels that no catalog can tell apart, is exactly what the coherence rule
    # forbids).
    "sensor_serial_hex", "sensor_gnss_serial_hex", "rcm_serial_hex",
    # A record whose own payload was cut: the machine flag and the declared count
    # stay in the JSON, the informational `note` is what every surface shows.
    "truncated", "declared_changes_count", "declared_minutes",
    "old_time_iso", "new_time_iso", "next_calibration_iso", "sensor_pairing_time",
    "rcm_serial_decoded",
    "digital_map_version_raw", "control_type_bits",
    "card_structure_version_parts",
    # status / provenance / diagnostics
    "time_status", "type_status", "event_fault_version", "position_status",
    "variant_source", "decode_path", "field_status", "vin_status",
    "aggregation", "record_bytes", "record_complete", "missing_bytes",
    "raw_tail_bytes", "source_conflict", "consent_status",
    "digital_map_version_status", "invalid_changes_count", "day_date",
    "record_day", "entry_type_status", "calibration_variant_source",
    "calibration_variant", "equipment_type_status", "month_year_status",
    "blocks", "boundary", "tlvs", "tlv_complete", "fallback_reasons",
    "vu_integrity", "vu_section_schema", "card_slots_status",
    # Record-level decoded serials duplicate the panel rows (VU Information
    # shows `vu_serial` / `sensor_serial`); the record copy is JSON-only.
    "serial", "sensor_serial_extended", "condition_status",
    "manufacturer_status", "seal_identifier",
    # CardSlotsStatus numeric/typing companions: the published state word
    # (empty/occupied/reserved, exactly as before) is the regulation datum.
    "driver_slot_code", "codriver_slot_code", "driver_slot_type",
    "codriver_slot_type", "driver_slot_status", "codriver_slot_status",
    "driver_slot_card_type", "codriver_slot_card_type",
})
HIDDEN_KEYS |= BOOKKEEPING_KEYS

#: Keys a *dict* section never renders: the bookkeeping above. ``HIDDEN_KEYS``
#: also holds ``name``, which VU Company Info does show, so the dict renderers
#: skip this narrower set instead of the whole one.
MODEL_ONLY_DICT_KEYS = BOOKKEEPING_KEYS

#: Keys a dict section *does* render even though they are in ``HIDDEN_KEYS``.
DICT_SECTION_VISIBLE_HIDDEN_KEYS = frozenset({"name"})


def dict_section_key_is_visible(key):
    """True when a dict-section *key* may become a Field/Value row."""
    if key == "confidence" or key in MODEL_ONLY_DICT_KEYS:
        return False
    if key in HIDDEN_KEYS and key not in DICT_SECTION_VISIBLE_HIDDEN_KEYS:
        return False
    return True


#: Dict-section keys whose value is a list of EF (Elementary File) tag ids. The
#: model keeps the integers (the verdict logic compares them); a reader needs the
#: tag form the rest of the app uses, so the shared renderer hands over
#: ``0x0502, 0x0523`` instead of ``1298, 1315``.
EF_TAG_LIST_KEYS = frozenset({"missing_core_efs"})


def dict_section_value(key, value):
    """The value a dict-section row shows for *key*: stored form → readable form.

    Only values whose inspection form differs from their storage form are
    rewritten (currently the missing-EF tag list); everything else is passed to
    the caller's formatter untouched.
    """
    if key in EF_TAG_LIST_KEYS and isinstance(value, (list, tuple)):
        return ", ".join(f"0x{int(tag):04X}" for tag in value)
    return value


def row_has_content(formatted):
    """True when a formatted cell carries something a reader can actually see.

    A key/value panel has no "empty" placeholder: a label whose value formats to
    ``None``/``[]``/``""`` would be a row with no content, and it must not be
    drawn at all (the shared rule of the dict renderers, see
    ``tests/unit/test_dict_section_no_empty_rows.py``).
    """
    return bool(str(formatted).strip())


def dict_section_items(section):
    """``(key, value)`` pairs a dict section may render, in insertion order.

    Shared by the Excel/CSV/PDF dict sheets and the GUI key/value panel so the
    two can never disagree about which bookkeeping keys stay off screen.
    """
    for key, value in section.items():
        if not dict_section_key_is_visible(key):
            continue
        yield key, dict_section_value(key, value)


def dict_section_rows(section, formatter):
    """``(key, formatted)`` pairs a dict section may render, in insertion order.

    Rows whose formatted value has no content are dropped here, not in a view:
    the EF verification report carries ``key_trust=None`` on a G1 card and
    ``untrusted_generations=[]`` / ``missing_core_efs=[]`` whenever everything
    verified, and a panel that rendered those keys anyway showed three labels
    with a blank value.
    """
    for key, value in dict_section_items(section):
        formatted = formatter(value)
        if not row_has_content(formatted):
            continue
        yield key, formatted


# Canonical trust verdicts for a parsed download. Consumers (GUI badge, rename
# tooling, reports) must classify with these rather than by substring-matching
# the human-readable ``metadata.integrity_check`` string.
VERDICT_CORRUPT = "corrupt"
VERDICT_UNVERIFIED = "unverified"
VERDICT_PARTIAL = "partial"
VERDICT_VERIFIED = "verified"


def integrity_verdict(result):
    """Classify a parse result into a single canonical trust verdict.

    Returns one of :data:`VERDICT_CORRUPT`, :data:`VERDICT_UNVERIFIED`,
    :data:`VERDICT_PARTIAL`, :data:`VERDICT_VERIFIED`. A ``verified`` verdict is
    only ever returned when the whole download is cryptographically anchored
    **and** every card EF signature verified; anything else fails closed.
    """
    verdict = _integrity_verdict(result)
    if verdict == VERDICT_VERIFIED and (result.get("metadata") or {}).get(
            "decoded_data_limit"):
        # Decoding stopped at the decoded-data limit (core.utils.decode_budget):
        # what follows the stop was not checked, so the file is verified in
        # part only, whatever its signatures say.
        return VERDICT_PARTIAL
    return verdict


def _integrity_verdict(result):
    """:func:`integrity_verdict` before the decoded-data limit is applied."""
    meta = result.get("metadata") or {}
    integrity = str(meta.get("integrity_check") or "")
    if meta.get("parse_error") or integrity.startswith(("Error", "Invalid")):
        return VERDICT_CORRUPT

    if meta.get("is_vu") is True:
        sv = result.get("signature_verification") or {}
        if sv.get("certificate_dates_invalid"):
            # A certificate in the chain was expired or not yet valid when the
            # download was signed: the signatures may hold, but the download is
            # not authenticated by a certificate valid at that moment.
            return VERDICT_UNVERIFIED
        if sv.get("certificate_profile_problems"):
            # A certificate in the chain lacks an element of its profile: the
            # signatures may hold, but it is not a certificate of that profile.
            return VERDICT_UNVERIFIED
        if sv.get("certificate_revoked"):
            # A certificate in the chain is on the list of revoked certificates
            # built into the program. The JRC gives no date of revocation, so
            # the download cannot be placed before it: the signatures may
            # hold, but they do not authenticate the download.
            return VERDICT_UNVERIFIED
        if sv.get("embedded_cards_rejected"):
            # A card image relayed in the transfer is signed by no VU key; its
            # own EF signatures are the only proof, and they did not hold (or the
            # image did not close): never better than unverified.
            return VERDICT_UNVERIFIED
        if sv.get("all_treps_valid") and sv.get("msca_to_vu") and sv.get("root_anchored"):
            # Bytes outside every signed section are covered by no signature:
            # the download is authenticated only in part, however well every
            # present section verifies (core.crypto.vu_signature._unsigned_gaps).
            if sv.get("unsigned_bytes"):
                return VERDICT_PARTIAL
            return VERDICT_VERIFIED
        if sv.get("all_treps_valid"):
            return VERDICT_PARTIAL
        return VERDICT_UNVERIFIED

    # Driver cards: require a verified chain *and* a complete EF check whose
    # signing key is trusted for every generation present.
    efv = result.get("ef_signature_verification") or {}
    if efv.get("unsigned_records"):
        # A record decoded into the results that no EF signature covers: never
        # better than unverified, whatever the chain verdict string says.
        return VERDICT_UNVERIFIED
    if not integrity.startswith("Verified"):
        return VERDICT_PARTIAL if integrity.startswith("Partial") else VERDICT_UNVERIFIED
    if efv.get("missing_core_efs"):
        # A mandatory per-download EF was removed outright for an application
        # generation present in the file: fail closed regardless of the string.
        return VERDICT_UNVERIFIED
    if efv.get("untrusted_generations"):
        # EF signatures may verify mathematically against an attacker key; an
        # untrusted generation is never verified regardless of the chain string.
        return VERDICT_UNVERIFIED
    if (efv.get("failed", 0) == 0 and efv.get("skipped", 0) == 0
            and efv.get("verified", 0) > 0):
        if efv.get("unsigned_bytes"):
            # Bytes outside every signed EF: authenticated only in part.
            return VERDICT_PARTIAL
        return VERDICT_VERIFIED
    return VERDICT_UNVERIFIED

# Descriptive columns pushed to the table start / technical ones to the end.
LEADING_KEYS = ["description", "purpose", "control_type_label", "calibration_purpose_label", "timestamp", "date", "begin", "begin_time", "start"]
TRAILING_KEYS = ["record_type", "type_code"]

# Columns holding a nation code, expanded to the full English country name.
NATION_COLS = {"nation", "vehicle_nation", "issuing_nation", "registration_nation",
               "approval_nation", "member_state", "card_issuing_member_state",
               "nation_code"}

#: EquipmentType (Annex 1C §2.67), also the type of a FullCardNumber.
EQUIPMENT_TYPES = {1: "Driver card", 2: "Workshop card", 3: "Control card",
                   4: "Company card", 5: "Manufacturing card", 6: "Vehicle unit",
                   7: "Motion sensor", 8: "GNSS facility",
                   9: "Remote communication device"}


def decoded_label(value, key):
    """The English name of a card type or of a nation code under *key*, else None.

    One decoding for the window and the exports: a ``*card_type`` or
    ``*equipment_type`` number is the equipment it names ("Driver card"; 0 is
    "No card", a FullCardNumber with no card), and a short code under a key
    ending in ``nation`` that :data:`NATION_COLS` does not list
    (``controlled_card_nation``, ``card_nation``...) is the country ("Italy").
    """
    name = str(key or "")
    if isinstance(value, int) and not isinstance(value, bool):
        if name.endswith("card_type") and value == 0:
            return "No card"
        if (name.endswith("card_type") or name.endswith("equipment_type")) \
                and value in EQUIPMENT_TYPES:
            return EQUIPMENT_TYPES[value]
        return None
    if isinstance(value, str) and name.endswith("nation") and name not in NATION_COLS \
            and 0 < len(value.strip()) <= 3:
        from core.decoders.common import nation_full_name
        return nation_full_name(value)
    return None


# Values in these fields can include a known tachograph record-code label.
_CODE_LABEL_KEYS = {"trep", "tag_id", "data_type"}

# Acronyms kept upper-case when humanising keys.
_ACRONYMS = {"vin", "gnss", "vu", "its", "id", "km", "kmh", "iw", "ic", "icc",
             "rsa", "ecdsa", "msca", "erca", "trep", "ad", "g1", "g2",
             # RCM = Remote Communication Module (Annex 1C §2.120): the column
             # label is "RCM Serial", which is the msgid the catalogs carry.
             "rcm",
             # Certificate references: CAR = Certificate Authority Reference,
             # CHR = Certificate Holder Reference; ALGO = algorithm identifier.
             "car", "chr", "algo"}

# Section key → export label, in presentation order. Shared by Excel/CSV/PDF.
EXPORT_SECTIONS = [
    ("activities", "Daily Activities"),
    ("vehicle_sessions", "Vehicles Used"),
    ("vehicle_units", "Vehicle Units Used"),
    ("events", "Events"),
    ("faults", "Faults"),
    ("places", "Places"),
    ("specific_conditions", "Specific Conditions"),
    ("calibrations", "Calibrations"),
    ("control_activities", "Control Activities"),
    ("controller_activities", "Controls Performed"),
    ("card_downloads", "Card Downloads"),
    ("gnss_ad_records", "GNSS Accumulated Driving"),
    ("gnss_places", "GNSS Places"),
    ("border_crossings", "Border Crossings"),
    ("load_unload_records", "Load / Unload"),
    ("place_auth_records", "Places Authentication"),
    ("gnss_auth_records", "GNSS Places Authentication"),
    ("load_type_entries", "Load Type Entries"),
    ("load_sensor_data", "Load Sensor Data"),
    ("trailer_registrations", "Trailer Registrations"),
    ("overspeeding_events", "Overspeeding Events"),
    ("overspeeding_control", "Overspeeding Control"),
    ("power_interruptions", "Power Interruptions"),
    ("company_locks", "Company Locks"),
    ("vu_identifications", "VU Identifications"),
    ("sensor_pairings", "Sensor Pairings"),
    ("sensor_gnss_couplings", "Sensor GNSS Couplings"),
    ("card_iw_records", "Card Insertion / Withdrawal"),
    ("card_records", "Card Records"),
    ("time_adjustments", "Time Adjustments"),
    ("its_consents", "ITS Consents"),
    ("download_activities", "Download Activities"),
    ("speed_blocks", "Detailed Speed"),
    ("workshops", "Calibration Workshops"),
    ("inserted_drivers", "Inserted Drivers"),
    ("company_holders", "Company Holders"),
    ("signed_daily_records", "Signed Daily Records"),
    ("locations", "GPS Locations"),
    ("ef_signature_verification", "EF Card Data Signatures"),
    ("certificates", "Driver Card Certificates"),
    ("sensor_daily_records", "Sensor Daily Records"),
    ("vu_units", "Decode units"),
    ("co_driver_activities", "Co-Driver Activities"),
    ("unmapped_record_types", "Manufacturer Extensions"),
]

# Dict-style sections exposed as key/value sheets in Excel/CSV/PDF.
DICT_SECTIONS = [
    ("card_issuer", "Card Issuer"),
    ("card_application", "Card Application"),
    ("card_application_v2", "Card Application V2"),
    ("card_chip", "IC Chip"),
    ("card_icc", "ICC Identification"),
    ("vu_overview", "VU Overview"),
    ("vu_info", "VU Information"),
    ("company_info", "VU Company Info"),
    ("sensor_info", "Sensor Identification"),
]

#: One informational sentence for every section whose layout no regulation defines
#: (manufacturer extensions, sensor payloads, the observed co-driver array). It is a
#: note, never a warning: the data are shown, the raw bytes are preserved, and the
#: reading is labelled low confidence.
EMPIRICAL_NOTE = (
    "Manufacturer-specific or empirical layout: no regulation defines these fields. "
    "The values are read on a best-effort basis with low confidence and the raw bytes "
    "are preserved; this is information, not a defect.")

#: Sections whose layout is not defined by the regulation.
EMPIRICAL_SECTIONS = frozenset({"vu_units", "co_driver_activities",
                                "unmapped_record_types",
                                "sensor_daily_records", "sensor_info",
                                "load_sensor_data", "locations"})


def section_description(key):
    """Description text for a section, with the informational note where it applies."""
    text = SECTION_DESCRIPTIONS.get(key, "")
    if key in EMPIRICAL_SECTIONS:
        return f"{text} {EMPIRICAL_NOTE}".strip()
    return text


SECTION_DESCRIPTIONS = {
    "activities": "Daily activity breakdown (times in UTC). "
                  "Drive, Work, Rest, Available hours per day with monthly subtotals.",
    "vehicle_sessions": "Vehicles used by the driver: odometer range, first/last use dates, "
                        "registration plate and nation.",
    "vehicle_units": "Card Vehicle Units — serial numbers of VUs that have read the card.",
    "events": "Logged events (card insertion, power loss, security breach, motion conflicts, etc.).",
    "faults": "Logged faults (sensor, card, display, printer, internal VU failures).",
    "places": "Start and end locations recorded at the beginning and end of each daily work period.",
    "specific_conditions": "Specific driving conditions: ferry/train crossing, out-of-scope driving.",
    "calibrations": "Workshop calibration records with purpose, dates, workshop info, and VIN.",
    "control_activities": "Roadside control activity records (enforcement checks by authorities).",
    "controller_activities": "Controls carried out with a control card: controlled card, "
                             "vehicle and downloaded period.",
    "card_downloads": "Timestamps of card data downloads performed by enforcement or company.",
    "gnss_ad_records": "GNSS accumulated driving records: position data with odometer heuristics.",
    "gnss_places": "GNSS-authenticated places visited (enhanced position with authentication status).",
    "border_crossings": "Border crossing records with country codes, timestamps, and GNSS position.",
    "load_unload_records": "Load and unload operation records with timestamps and odometer readings.",
    "place_auth_records": "Place authentication status records (V2): timestamp and authentication code.",
    "gnss_auth_records": "GNSS place authentication records (V2): timestamp and authentication code.",
    "load_type_entries": "Load type entries (V2): timestamp and entered load type code.",
    "load_sensor_data": "Axle load sensor data (weight per axle, if equipped).",
    "trailer_registrations": "Trailer coupling and decoupling registrations with plate numbers.",
    "overspeeding_events": "Overspeeding events with begin/end times, max speed, and average speed.",
    "overspeeding_control": "Last overspeeding control check timestamp and number of events since.",
    "power_interruptions": "Power supply interruption records (battery disconnections, power loss).",
    "company_locks": "Company lock-in and lock-out events (fleet operator access control).",
    "vu_identifications": "Vehicle Unit identification data: manufacturer, serial number, software version.",
    "sensor_pairings": "Motion sensor pairing records with the VU (sensor approval and serial numbers).",
    "sensor_gnss_couplings": "External GNSS sensor coupling records (satellite positioning sensor data).",
    "card_iw_records": "Driver card insertion and withdrawal events from VU memory.",
    "card_records": "Card record snapshots stored in the VU for each driver card seen.",
    "time_adjustments": "VU clock adjustment records (manual time changes by workshops or drivers).",
    "its_consents": "ITS (Intelligent Transport System) consent records for data transmission.",
    "download_activities": "VU download activity records (company or enforcement data extractions).",
    "speed_blocks": "Detailed speed data blocks: 60 speed samples per second, 1 block per second.",
    "workshops": "Calibration workshop records found in VU memory from previous calibrations.",
    "inserted_drivers": "Driver card information for each card inserted into the VU.",
    "company_holders": "Company card holder identification data.",
    "signed_daily_records": "Cryptographically signed daily activity records.",
    "locations": "GPS coordinates captured during driving activity.",
    "ef_signature_verification": "Card EF (Elementary File) digital signature verification results.",
    "previous_vehicle": "Previous vehicle used before the current vehicle assignment.",
    "calibration_vins": "VINs (Vehicle Identification Numbers) extracted from calibration records.",
    "card_numbers": "Card numbers observed by the VU from inserted driver and company cards.",
    "vu_record_arrays": "Raw VU RecordArray data: structural audit of all VU memory sections.",
    "vu_units": (
        "One row per decoded unit (TREP or RecordArray section): where it starts, how "
        "long it is and whether it was read by the normative decoder, recovered by the "
        "byte scan inside its own range, could not be read, or was not decoded because "
        "the decoded-data limit was reached. The units are ordered, "
        "never overlap and cover every byte of the file. This is information."),
    "co_driver_activities": (
        "Co-driver ActivityChangeInfo records of the Activities section. The record "
        "type 0x29 is not part of the Annex 1C array list: it is an observed "
        "extension (seen on Stoneridge V6006) and read as empirical."),
    "unmapped_record_types": (
        "Record arrays whose type has no regulation-defined name (RFU 0x25-0x7F and "
        "manufacturer-specific 0x80-0xFF). Code, declared size, record count and the "
        "raw bytes are shown so the extension is visible."),
    "sensor_daily_records": (
        "Motion sensor daily speed records with min/max/average speeds. The payload "
        "layout is manufacturer-specific."),
}


def fmt_iso(s):
    """ISO timestamp → ``'YYYY-MM-DD HH:MM'``, keeping a ``Z`` for UTC.

    ``2025-04-23T08:37:00+00:00`` → ``2025-04-23 08:37Z``;
    ``2025-04-23T08:37:00`` (no zone) → ``2025-04-23 08:37``.

    Tachograph event timestamps are UTC, but the trailing offset used to be
    dropped, so an exported time was indistinguishable from the (formerly
    local) "Parsed at" field (REPORT-TIMEZONE: XF-F11). A UTC offset (``Z`` or
    ``+00:00``) is now surfaced as a trailing ``Z`` so the zone is explicit;
    other offsets are left to the raw value. A non-string (``None``, a number
    from a malformed/None-shaped field) is returned unchanged instead of
    raising ``TypeError`` (XF-F9).
    """
    if not isinstance(s, str):
        return s
    m = _ISO_RE.match(s)
    if not m:
        return s
    stamp = f"{m.group(1)} {m.group(2)}"
    return stamp + "Z" if m.group(3) in ("Z", "+00:00") else stamp


def humanize_key(key):
    """'vehicle_plate' → 'Vehicle Plate', 'gnss_accuracy' → 'GNSS Accuracy'."""
    words = str(key).split("_")
    out = []
    for w in words:
        if not w:
            continue
        out.append(w.upper() if w.lower() in _ACRONYMS else w.capitalize())
    return " ".join(out) if out else str(key)


def _fmt_coords(lat, lon):
    if lat is None or lon is None:
        return ""
    return f"{lat:.5f}, {lon:.5f}"


_HEX_KEY = re.compile(r"^0x[0-9A-Fa-f]{2}$")


def _record_type_words(code):
    """A record type's name as words: ``0x0C`` → ``Vu Calibration Record``."""
    name = _RECORD_TYPE_MAP.get(int(code, 16))
    if name is None:
        return f"Record {code.upper().replace('0X', '0x')}"
    name = name.replace("_", " ")
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name)


def _fmt_record_counts(d):
    """``{"0x06": 1, "0x01": 88}`` → ``Date Of Day Downloaded ×1, Vu Activity …``.

    The per-section record count of the VU RecordArray summary. The hex code
    alone told the reader nothing; the name says what the records are.
    """
    if not d or not all(_HEX_KEY.match(str(k)) and isinstance(v, int)
                        and not isinstance(v, bool) for k, v in d.items()):
        return None
    return ", ".join(f"{_record_type_words(k)} \u00d7{v}" for k, v in d.items())


def fmt_known_structure(d):
    """Render a known tachograph nested structure, or ``None`` if ``d`` is not one.

    Handles the shapes every renderer (GUI + report/export) shares: an absent
    card slot, GNSS coordinates carried either nested under ``geo`` or directly
    on the dict, a FullCardNumber, and a vehicle registration plate/nation. A
    ``None`` return means the caller supplies its own generic fallback for
    everything else.
    """
    if d.get("present") is False:
        return "—"
    geo = d.get("geo") if isinstance(d.get("geo"), dict) else None
    if geo and ("latitude_deg" in geo or "longitude_deg" in geo):
        return _fmt_coords(geo.get("latitude_deg"), geo.get("longitude_deg"))
    if "latitude_deg" in d or "longitude_deg" in d:
        return _fmt_coords(d.get("latitude_deg"), d.get("longitude_deg"))
    counts = _fmt_record_counts(d)
    if counts is not None:
        return counts
    if "card_number" in d:
        # FullCardNumber — an empty number means no card in the slot.
        return str(d["card_number"]).strip() or "—"
    if "plate" in d:
        plate = (d.get("plate") or "").strip()
        nation = (d.get("nation") or "").strip()
        if not plate or set(plate) <= {"?"}:
            return "—"
        return f"{nation} {plate}".strip() if "No information" not in nation else plate
    return None


def _fmt_dict(d):
    """Readable summary of known tachograph nested structures."""
    known = fmt_known_structure(d)
    if known is not None:
        return known
    items = ", ".join(f"{humanize_key(k)}: {fmt_value(v)}"
                      for k, v in d.items()
                      if k not in HIDDEN_KEYS and not str(k).startswith("_"))
    return items if len(items) <= 120 else items[:120] + "…"


def fmt_scalar(v, key=None, *, include_code_label=False, label_translator=None):
    """Format a non-container decoded value for human-readable display.

    ``include_code_label`` is for views that show the numeric code alongside
    its tachograph name; report exports retain their existing numeric output.

    ``label_translator`` is an optional ``str -> str`` hook applied to the
    labels this function *derives* from a decoded value — the full nation name
    and the ``code_label`` suffix — never to the value itself. The GUI passes
    the display-text layer here so the user can choose whether file-decoded
    labels are translated; ``None`` (the default, and what every report/export
    path uses) keeps the output byte-identical to before.
    """
    if v is None:
        return ""
    if key in NATION_COLS and v not in (None, ""):
        from core.decoders.common import nation_full_name
        nation = nation_full_name(v)
        return label_translator(nation) if label_translator else nation
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, float):
        s = f"{v:.6f}".rstrip("0").rstrip(".")
        return s if s else "0"
    if isinstance(v, int):
        if v in _NOT_AVAILABLE_INTS:
            return "N/A"
        label = code_label(v, key=key) if include_code_label and key in _CODE_LABEL_KEYS else ""
        if label and label_translator:
            label = label_translator(label)
        suffix = f"  ({label})" if label else ""
        return (f"{v:,}".replace(",", " ") if abs(v) >= 10000 else str(v)) + suffix
    if isinstance(v, (bytes, bytearray)):
        h = v.hex()
        return h if len(h) <= 64 else h[:64] + "…"
    if isinstance(v, str):
        label = code_label(v, key=key) if include_code_label and key in _CODE_LABEL_KEYS else ""
        if key == "trep":
            label = ""   # the cell is "0x32": "(TREP 32)" only said the same again
        if label and label_translator:
            label = label_translator(label)
        text = fmt_iso(v)
        return f"{text}  ({label})" if label else text
    return str(v)


def fmt_value(v):
    """Format any decoded value as compact human-readable text."""
    if isinstance(v, dict):
        return _fmt_dict(v)
    if isinstance(v, (list, tuple, set, frozenset)):
        v = sorted(v) if isinstance(v, (set, frozenset)) else list(v)
        if not v:
            return ""
        if all(not isinstance(x, (dict, list)) for x in v):
            text = ", ".join(fmt_value(x) for x in v)
            return text if len(text) <= 200 else text[:200] + "…"
        return f"[{len(v)} items]"
    return fmt_scalar(v)


def visible_columns(records, *, hidden_keys=HIDDEN_KEYS, leading_keys=LEADING_KEYS,
                    trailing_keys=TRAILING_KEYS, value_column_for_non_dict=False):
    """Return visible record keys in leading, natural, trailing order.

    Callers may provide a presentation policy without importing UI code. The
    optional value column preserves views that represent scalar records.
    """
    natural = []
    present = set()
    for rec in records:
        if not isinstance(rec, dict):
            if value_column_for_non_dict:
                return ["Value"]
            continue
        for k in rec:
            present.add(k)
            if (k in hidden_keys or k in leading_keys or k in trailing_keys
                    or k in natural or str(k).startswith("_")):
                continue
            natural.append(k)
    cols = [k for k in leading_keys if k in present]
    cols += natural
    cols += [k for k in trailing_keys if k in present]
    return cols


def records_to_table(records):
    """Convert a list of record dicts to (header_labels, rows) of formatted
    strings, hiding internal keys and humanising the column names. Nation code
    columns are expanded to full English country names, and card types and
    other nation codes are named as the window names them (:func:`decoded_label`)."""
    records = [r for r in records if isinstance(r, dict)]
    if not records:
        return [], []
    from core.decoders.common import nation_full_name
    cols = visible_columns(records)
    headers = [humanize_key(c) for c in cols]

    def _cell(col, rec):
        value = rec.get(col)
        if col in NATION_COLS and value not in (None, ""):
            return nation_full_name(value)
        label = decoded_label(value, col)     # as the window shows it
        return fmt_value(value) if label is None else label

    rows = [[_cell(c, rec) for c in cols] for rec in records]
    return headers, rows


def _hours_str(minutes):
    h = minutes // 60
    m = minutes % 60
    return f"{h:02d}:{m:02d}"


ACTIVITY_COLS = ["Drive", "Work", "Rest", "Available", "Unknown"]
ACTIVITY_COL_KEYS = ["drive", "work", "rest", "available", "unknown"]


def _compute_day_hours(day, one_driver=False):
    """Per-day activity buckets in minutes, grouped by card slot.

    Delegates to :func:`core.utils.activity_stats.compute_activity_totals`, the
    single slot-aware engine also used by the PDF cover (``app/export.py``), the
    GUI dashboard and the CLI summary. The old in-file implementation walked
    ``changes`` in list order, ignored ``slot`` and never sorted, so it summed
    overlapping periods from both card slots (an impossible >24h REST/Available
    day) and disagreed with the cover stats in the same document. The invariant
    now is agreement, not a 24h ceiling: report tables, cover, GUI and CLI all
    derive from this one engine for the same input.
    """
    changes = day.get("changes") or []
    buckets = {"drive": 0, "work": 0, "rest": 0, "available": 0, "unknown": 0}
    if not isinstance(changes, list) or not changes:
        return buckets, 0
    totals = compute_activity_totals(changes, recorded_until_seconds(day),
                                     one_driver=one_driver)
    buckets["drive"] = totals["DRIVE"]
    buckets["work"] = totals["WORK"]
    buckets["rest"] = totals["REST"]
    buckets["available"] = totals["AVAILABLE"]
    buckets["unknown"] = totals["UNKNOWN"]
    return buckets, sum(buckets.values())


def _as_dict(value):
    """Coerce a possibly-absent/mis-shaped mapping field to a dict.

    Report/export consumers index decoded containers with ``.get``; a field
    that is ``None`` or a scalar must degrade to an empty mapping rather than
    raising ``AttributeError`` (XF-F9: formatter robustness).
    """
    return value if isinstance(value, dict) else {}


def _parse_state_rows(meta):
    """Rows disclosing a partial/uncertain parse in the exported summary.

    The in-session GUI warns about these conditions (``_check_integrity``) but
    the persistent export omitted them, so a partial download was written out
    identically to a complete one (D2-009). Returns [] for a clean parse.
    """
    rows = []
    trep = _as_dict(meta.get("trep_report"))
    if trep.get("is_partial"):
        rows.append(("Download completeness",
                     f"{trep.get('mandatory_ok', 0)}/{trep.get('mandatory_total', 0)} "
                     f"mandatory sections ({trep.get('completeness_pct', 0)}%)"))
        missing = trep.get("mandatory_missing") or []
        if missing:
            rows.append(("Missing mandatory sections",
                         ", ".join(str(t.get("name", "")) for t in missing
                                   if isinstance(t, dict))))
        suspect = trep.get("decoded_suspect") or []
        if suspect:
            rows.append(("Corrupted sections (data discarded)",
                         ", ".join(str(t.get("name", "")) for t in suspect
                                   if isinstance(t, dict))))
        if not trep.get("complete_walk", True):
            rows.append(("Structural walk", "did not reach end of file"))
    cut = _as_dict(meta.get("truncated_record"))
    if cut:
        rows.append(("Download cut short",
                     f"inside record {cut.get('tag', '?')} at offset "
                     f"{cut.get('offset', '?')}; the records after it are missing"))
    limit = meta.get("decoded_data_limit")
    if isinstance(limit, dict):
        from core.utils.decode_budget import describe
        rows.append(("Decoding stopped", describe(limit)))
    if meta.get("trust_roots") == "injected":
        rows.append(("Trusted roots",
                     "test roots given by the caller, not the program's own "
                     "certs/: the signature verdict is not a check against "
                     "the real ERCA roots"))
    salvaged = meta.get("salvage_recovered") or []
    if salvaged:
        rows.append(("Recovered data (low confidence)",
                     ", ".join(str(s) for s in salvaged)))
    warnings = meta.get("parse_warnings") or []
    if warnings:
        rows.append(("Parse warnings",
                     f"{len(warnings)} parsing phase(s) failed"))
    decoder_failures = meta.get("decoder_failure_count", 0)
    if isinstance(decoder_failures, int) and decoder_failures > 0:
        rows.append(("Decoder failures", decoder_failures))
    if meta.get("origin_note"):
        rows.append(("Origin", meta["origin_note"]))
    return rows


def _day_km_value(day):
    """The km figure of one activity day: an odometer reading if the file has
    one, else the day's own distance.

    VU activity blocks carry ``odometer_km``/``odometer_midnight`` (the reading
    at midnight); driver-card activity records carry only ``day_distance_km``
    (ActivityDayDistance, Annex 1B §2.24) — the kilometres driven that day.
    """
    for key in ("odometer_km", "odometer_midnight", "day_distance_km"):
        value = day.get(key)
        if value not in (None, ""):
            return value
    return 0


_DAY_DATE_RE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")
_ISO_DAY_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def _month_key(date_str):
    """The ``MM/YYYY`` a daily record's date belongs to.

    Two shapes reach here: the report formatter's ``dd/mm/yyyy`` and the ISO
    ``yyyy-mm-dd`` a raw decoder emits. The month is read from the date rather
    than from its last seven characters — which only works for the first shape,
    where an ISO day became a month of its own (``03-20 TOTAL``).
    """
    text = str(date_str).strip()[:10]
    match = _DAY_DATE_RE.match(text)
    if match:
        return f"{match.group(2)}/{match.group(3)}"
    match = _ISO_DAY_DATE_RE.match(text)
    if match:
        return f"{match.group(2)}/{match.group(1)}"
    return text[-7:] if len(text) >= 7 else text


def build_monthly_activity_report(activities, one_driver=False):
    months = {}
    for day in activities:
        if not isinstance(day, dict):
            continue
        month_key = _month_key(day.get("date", ""))
        months.setdefault(month_key, []).append(day)

    headers = ["Date", "Odometer km", "Drive (h)", "Work (h)",
               "Rest (h)", "Available (h)", "Unknown (h)", "Total (h)"]
    rows = []
    # 'MM/YYYY' labels sort lexicographically (01/2024 before 02/2023), so sort
    # by a year-major key while keeping the displayed label 'MM/YYYY'.
    def _month_sort_key(month_key):
        if len(month_key) == 7 and month_key[2] == "/":
            try:
                return (int(month_key[3:7]), int(month_key[0:2]))
            except ValueError:
                pass
        return (9999, 0)

    for month_key in sorted(months.keys(), key=_month_sort_key):
        days = sorted(months[month_key], key=lambda d: str(d.get("date", "")))
        month_totals = {"drive": 0, "work": 0, "rest": 0, "available": 0, "unknown": 0}
        month_total = 0
        for day in days:
            date_str = str(day.get("date", ""))
            # G1 VU activity blocks carry ``odometer_midnight`` (no
            # ``odometer_km``), so the monthly Odometer column rendered a
            # hard 0 for every heuristic G1 VU day (F-F2 / XF-F5). Use the
            # same fallback as ``expand_activities`` below.
            km = fmt_value(_day_km_value(day))
            buckets, total = _compute_day_hours(day, one_driver)
            unknown_str = _hours_str(buckets["unknown"])
            if buckets["unknown"] > 0:
                unknown_str = "\u26a0 " + unknown_str
            rows.append([
                date_str, km,
                _hours_str(buckets["drive"]),
                _hours_str(buckets["work"]),
                _hours_str(buckets["rest"]),
                _hours_str(buckets["available"]),
                unknown_str,
                _hours_str(total),
            ])
            for k in month_totals:
                month_totals[k] += buckets[k]
            month_total += total
        rows.append([
            f"{month_key} TOTAL", "",
            _hours_str(month_totals["drive"]),
            _hours_str(month_totals["work"]),
            _hours_str(month_totals["rest"]),
            _hours_str(month_totals["available"]),
            _hours_str(month_totals["unknown"]),
            _hours_str(month_total),
        ])
    return headers, rows


def expand_activities(activities):
    """Flatten daily activity blocks into one row per activity change."""
    rows = []
    H = {k: k for k in ("Date", "Time", "Activity", "Odometer km",
                            "Slot", "Crew", "Card", "Driver")}
    for day in activities:
        if not isinstance(day, dict):
            continue
        date_str = fmt_value(day.get("date", day.get("timestamp", "N/A")))
        km = _day_km_value(day)
        driver = day.get("driver", "")
        changes = day.get("changes", [])
        if not isinstance(changes, list) or not changes:
            rows.append({H["Date"]: date_str, H["Time"]: "",
                         H["Activity"]: "(no event)",
                         H["Odometer km"]: fmt_value(km), H["Slot"]: "",
                         H["Crew"]: "", H["Card"]: "", H["Driver"]: driver})
            continue
        for ev in changes:
            if not isinstance(ev, dict):
                continue
            minute = ev.get("minute")
            time_str = ev.get("time", "")
            if not time_str and isinstance(minute, int):
                time_str = f"{minute // 60:02d}:{minute % 60:02d}"
            card = ev.get("card_inserted")
            rows.append({
                H["Date"]: date_str,
                H["Time"]: time_str,
                H["Activity"]: str(ev.get("activity", ev.get("type", ""))).capitalize(),
                H["Odometer km"]: fmt_value(km),
                H["Slot"]: fmt_value(ev.get("slot", "")),
                H["Crew"]: fmt_value(ev.get("crew", "")),
                H["Card"]: "" if card is None else ("Inserted" if card else "Not inserted"),
                H["Driver"]: driver,
            })
    return rows


def revoked_certificate_text(data):
    """What the file's chain has on the list of revoked certificates, or ``""``.

    One sentence for the summary rows (window, PDF, Excel, CSV) and the CLI. It
    says what the list is, that it gives no date of revocation, and that this
    neither verifies the file nor shows its data to be false.
    """
    revoked = data.get("certificate_revoked")
    if not isinstance(revoked, list) or not revoked:
        return ""
    from core.crypto.revocation import describe
    matches = [m for m in revoked if isinstance(m, dict)]
    read_on = next((m.get("list_read_on") for m in matches if m.get("list_read_on")), "")
    return (
        "; ".join(describe(m) for m in matches)
        + " is on the list of revoked certificates built into this version"
        + (f" (JRC site, read {read_on})" if read_on else "")
        + ". The list gives no date of revocation: the program cannot tell whether "
        "the file was signed before or after it, so the signatures do not make "
        "the file verified. This does not by itself show the data to be false.")


def revoked_certificate_short(data):
    """The revoked certificates in a few words (country and reference), or ``""``.

    For the overview panel, whose value column is narrow; the whole sentence
    is :func:`revoked_certificate_text`.
    """
    revoked = data.get("certificate_revoked")
    if not isinstance(revoked, list):
        return ""
    return "; ".join(
        " ".join(part for part in (m.get("country"), m.get("reference")
                                   or m.get("sha1") or m.get("sha256")) if part)
        for m in revoked if isinstance(m, dict))


def summary_rows(data):
    """(Field, Value) rows for the file/driver/vehicle summary."""
    meta = _as_dict(data.get("metadata"))
    coverage = _as_dict(data.get("coverage"))
    driver = _as_dict(data.get("driver"))
    vehicle = _as_dict(data.get("vehicle"))
    sv = _as_dict(data.get("signature_verification"))
    efv = _as_dict(data.get("ef_signature_verification"))

    byte_accounted_pct = coverage.get("byte_accounted_pct", meta.get("coverage_pct", 0))
    byte_accounted_bytes = coverage.get("byte_accounted_bytes")
    byte_accounted_value = f"{byte_accounted_pct}%"
    if byte_accounted_bytes is not None:
        byte_accounted_value += (
            f" ({byte_accounted_bytes:,} / {meta.get('file_size_bytes', 0):,} bytes)"
        ).replace(",", " ")

    rows = [
        ("File", meta.get("filename", "N/A")),
        ("Generation", meta.get("generation", "N/A")),
        ("Source", "Vehicle Unit (VU)" if meta.get("is_vu") else "Driver Card"),
        ("File size", f"{meta.get('file_size_bytes', 0):,} bytes".replace(",", " ")),
        ("Byte-accounted coverage", byte_accounted_value),
        ("Integrity", meta.get("integrity_check", "N/A")),
        ("Parsed at", fmt_value(meta.get("parsed_at", ""))),
    ]
    if "unknown_bytes" in coverage:
        rows.insert(5, (
            "Unknown bytes",
            f"{coverage['unknown_bytes']:,} ({coverage.get('unknown_pct', 0)}%)".replace(",", " "),
        ))
    if "structurally_identified_pct" in coverage:
        rows.insert(6, (
            "Structurally identified coverage",
            f"{coverage['structurally_identified_pct']}% "
            "(not a semantic decoding rate)",
        ))
    envelope = meta.get("envelope")
    if isinstance(envelope, dict) and envelope.get("type"):
        # A card image relayed through the vehicle unit: the two leading bytes are
        # the transfer header (SID + TREP 06) the saving tool kept, not the storage
        # form DDP_050 describes. The data are the standard card's; this row says so
        # in the report exactly as the window does, and it is not a defect line.
        rows.append((
            "Transfer header",
            "Card image downloaded through the vehicle unit: the two leading bytes "
            "are that header (SID 76 + TREP 06), kept by the tool that saved the "
            "file and not the standard storage form of a card file (DDP_050, which "
            "strips them). Some other programs report such a file as corrupt; the "
            "card's own signature verdict is reported separately.",
        ))
    if meta.get("app_version"):
        rows.append(("Reader version", meta["app_version"]))
    if sv.get("summary"):
        rows.append(("Signature verification", sv["summary"]))
    if efv.get("summary"):
        rows.append(("EF card data signatures", efv["summary"]))
    revoked = revoked_certificate_text(data)
    if revoked:
        rows.append(("Revoked certificate", revoked))
    certs = data.get("certificates") or []
    certs = [c for c in certs if isinstance(c, dict)] if isinstance(certs, list) else []
    if certs:
        rows.append(("Certificates", f"{len(certs)} decoded ({', '.join(sorted(set(c.get('format', '') for c in certs if c.get('format'))))})"))
    vu_certs = data.get("vu_certificates") or []
    vu_certs = [c for c in vu_certs if isinstance(c, dict)] if isinstance(vu_certs, list) else []
    if vu_certs:
        rows.append(("VU Certificates (CVC)", f"{len(vu_certs)} decoded"))

    if driver.get("surname", "N/A") != "N/A" or driver.get("card_number", "N/A") != "N/A":
        rows.append(("", ""))
        rows.append(("Driver", f"{driver.get('firstname', '')} {driver.get('surname', '')}".strip()))
        for key in ("card_number", "issuing_nation", "expiry_date", "birth_date",
                    "licence_number", "preferred_language"):
            val = driver.get(key, "N/A")
            if val and val != "N/A":
                rows.append((humanize_key(key), fmt_scalar(val, key=key)))

    if vehicle.get("plate", "N/A") != "N/A" or vehicle.get("vin", "N/A") != "N/A":
        rows.append(("", ""))
        for key in ("plate", "vin", "registration_nation"):
            val = vehicle.get(key, "N/A")
            if val and val != "N/A":
                rows.append((f"Vehicle {humanize_key(key)}", fmt_scalar(val, key=key)))

    # Disclose a partial/uncertain parse in the exported report (D2-009), so a
    # truncated download is not written out as if it were complete.
    rows.extend(_parse_state_rows(meta))
    return rows


def _hoist_constant_record_type(headers, rows):
    """Lift a ``Record Type`` that is the same on every row out of the table.

    Returns ``(headers, rows, note)``. When every row carries the same record
    type the column is only noise, repeated down the page; the value moves to a
    one-line note the exports print beside the section title. When the types
    differ the column stays (it tells the rows apart). ``note`` is ``""`` when
    nothing was lifted.
    """
    label = humanize_key("record_type")
    if label not in headers or len(headers) < 2 or not rows:
        return headers, rows, ""
    idx = headers.index(label)
    values = {row[idx] for row in rows}
    if len(values) != 1 or not next(iter(values)):
        return headers, rows, ""
    value = values.pop()
    name = code_label(value, key="record_type")
    note = f"Record type: {value}" + (f" ({name})" if name else "")
    headers = headers[:idx] + headers[idx + 1:]
    return headers, [row[:idx] + row[idx + 1:] for row in rows], note


def _add_note_column(key, items, headers, rows):
    """Give a record whose payload was cut its own informational column.

    Every export table ends up here, derived monthly report included: when any
    record of the section carries a `note` — the informational text of a cut day or
    speed block — the table gains a visible ``Note`` column, empty for the complete
    records. Nothing is added when no record has a note, so an intact file's tables
    are byte-for-byte what they were.
    """
    if "Note" in headers or not isinstance(items, list):
        return headers, rows
    flagged = [item for item in items
               if isinstance(item, dict) and item.get("note")]
    if not flagged:
        return headers, rows
    # Match on the rendered identity the table shows: the day date for activities,
    # the minute range otherwise. A table without either still gets the column when
    # it holds exactly one row (the whole section is that one cut record).
    identity_keys = ("date",) if key == "activities" else ("begin_time_raw", "record_day")
    wanted = {}
    for item in flagged:
        for name in identity_keys:
            value = item.get(name)
            if value not in (None, ""):
                wanted.setdefault(fmt_value(value), fmt_value(item.get("note")))
    column = [headers.index(h) for h in headers
              if h in ("Date", "Time Range", "Day")]
    new_rows, ran_out = [], False
    for row in rows:
        note = ""
        for col in column:
            if col < len(row) and fmt_value(row[col]) in wanted:
                note = wanted[fmt_value(row[col])]
                break
        if not note and not column and len(rows) == 1 and len(flagged) == 1:
            note = fmt_value(flagged[0].get("note"))
        ran_out = ran_out or bool(note)
        new_rows.append(list(row) + [note])
    if not ran_out:
        return headers, rows
    return headers + ["Note"], new_rows


def section_tables(data, max_rows=None):
    """Yield (label, description, headers, rows, truncated) for every populated export section."""
    for key, label in EXPORT_SECTIONS:
        items = data.get(key) or []
        if not items:
            continue
        desc = section_description(key)
        if key == "activities":
            if not isinstance(items, list):
                items = [items]
            headers, rows = build_monthly_activity_report(
                items, one_driver=is_card_result(data))
            if not rows:
                continue
        elif key == "ef_signature_verification" and isinstance(items, dict):
            ef_results = items.get("ef_results") or []
            if not ef_results:
                continue
            headers, rows = records_to_table(ef_results)
        else:
            if not isinstance(items, list):
                items = [items]
            if all(not isinstance(x, dict) for x in items):
                headers, rows = ["Value"], [[fmt_value(x)] for x in items]
            else:
                headers, rows = records_to_table(items)
        if not rows:
            continue
        headers, rows, type_note = _hoist_constant_record_type(headers, rows)
        if type_note:
            desc = f"{desc} {type_note}.".strip()
        headers, rows = _add_note_column(key, items, headers, rows)
        truncated = False
        if max_rows is not None and len(rows) > max_rows:
            rows = rows[:max_rows]
            truncated = True
        yield label, desc, headers, rows, truncated

    for key, label in DICT_SECTIONS:
        section = data.get(key) or {}
        if not isinstance(section, dict) or not section:
            continue
        rows = []
        # `confidence` and BOOKKEEPING_KEYS are not facts of the unit; the skip is
        # that explicit set, never the whole HIDDEN_KEYS set (`name` is shown).
        for k, formatted in dict_section_rows(section, fmt_value):
            if formatted:
                rows.append([humanize_key(k), formatted])
        if not rows:
            continue
        desc = section_description(key)
        yield label, desc, ["Field", "Value"], rows, False


# ── Code-name mappings (shared across GUI + exports) ─────────────────────────

# TREP markers (second byte after 0x76).  The same marker set appears in
# G1 (0x01–0x06), G2 (0x21–0x26) and G2.2 (0x31–0x36) generations.
_TREP_MAP = {
    0x01: "TREP 01",   0x21: "TREP 21",   0x31: "TREP 31",
    0x02: "TREP 02",   0x22: "TREP 22",   0x32: "TREP 32",
    0x03: "TREP 03",   0x23: "TREP 23",   0x33: "TREP 33",
    0x04: "TREP 04",   0x24: "TREP 24",   0x34: "TREP 34",
    0x05: "TREP 05",   0x25: "TREP 25",   0x35: "TREP 35",
    0x06: "TREP 06",   0x11: "TREP 11",
    0x14: "TREP 14",
}

# G2/G2.2 VU RecordArray record types (Annex 1C Appendix 7).
_RECORD_TYPE_MAP = {
    0x01: "ActivityChangeInfo",
    0x02: "CardSlotsStatus",
    0x03: "CurrentDateTime",
    0x04: "MemberStateCertificate",
    0x05: "OdometerValueMidnight",
    0x06: "DateOfDayDownloaded",
    0x07: "SensorPaired",
    0x08: "SignatureRecord",
    0x09: "VuSpecificConditionRecord",
    0x0A: "VehicleIdentificationNumber",
    0x0B: "VehicleRegistrationNumber",
    0x0C: "VuCalibrationRecord",
    0x0D: "VuCardIWRecord",
    0x0E: "VuCardRecord",
    0x0F: "VUCertificate",
    0x10: "VuCompanyLocksRecord",
    0x11: "VuControlActivityRecord",
    0x12: "VuDetailedSpeedBlock",
    0x13: "VuDownloadablePeriod",
    0x14: "VuDownloadActivityData",
    0x15: "VuEventRecord",
    0x16: "VuGNSSADRecord",
    0x17: "VuITSConsentRecord",
    0x18: "VuFaultRecord",
    0x19: "VuIdentification",
    0x1A: "VuOverSpeedingControlData",
    0x1B: "VuOverSpeedingEventRecord",
    0x1C: "VuPlaceDailyWorkPeriodRecord",
    0x1D: "VuTimeAdjustmentGNSSRecord",
    0x1E: "VuTimeAdjustmentRecord",
    0x1F: "VuPowerSupplyInterruptionRecord",
    0x20: "VuSensorPairedRecord",
    0x21: "VuSensorExternalGNSSCoupledRecord",
    0x22: "VuBorderCrossingRecord",
    0x23: "VuLoadUnloadRecord",
    0x24: "VehicleRegistrationIdentification",
    0x29: "RFU_0x29_Slot2Activity",
    0x40: "RFU_0x40_DetailedSpeedSample",
    0x60: "RFU_0x60_Terminator",
}

# Consolidated lookup: every known numeric code → human label(s).
_KNOWN_CODES: dict[int, str] = {}
for _src_map in (_RECORD_TYPE_MAP, _TREP_MAP):
    for k, v in _src_map.items():
        if k in _KNOWN_CODES and _KNOWN_CODES[k] != v:
            _KNOWN_CODES[k] = f"{v} / {_KNOWN_CODES[k]}"
        else:
            _KNOWN_CODES[k] = v


def code_label(value, key=None) -> str:
    """Return a human-readable label for a tachograph hex code, or ``""``."""
    if isinstance(value, int):
        v = value
    elif isinstance(value, str):
        try:
            v = int(value, 16)
        except (ValueError, TypeError):
            return ""
    else:
        return ""

    trep_name = _TREP_MAP.get(v)
    rec_name  = _RECORD_TYPE_MAP.get(v)

    if key == "trep":
        return trep_name or ""
    if key == "record_type":
        return rec_name or ""
    if trep_name and rec_name and trep_name != rec_name:
        return f"{trep_name} / {rec_name}"
    return trep_name or rec_name or ""
