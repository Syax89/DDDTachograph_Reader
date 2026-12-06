"""The pseudonymised export (F03, decision D-7): no personal value is left.

A synthetic vehicle-unit result carries every kind of personal value the
parser publishes (names, card numbers in their dict form, the licence, plates,
VINs, the serial numbers of the VU, the motion sensor, the GNSS facility, the
card chip and the seals, companies, workshops, addresses, GNSS positions,
certificates, raw bytes, the source file's name), also hidden in free text in
the forms a value takes elsewhere: lower case, with spaces, a card number
without its two indexes, an identifier as the hex of its characters, a serial
as its decimal. The copy, and the PDF, Excel, CSV and JSON written from it,
must contain none of them, and the placeholders and the note must be there.

Synthetic data only.
"""
import base64
import copy
import json
import re
import zlib

import pytest

from core.utils import pseudonymise as pseudo
from core.utils.encoding import BytesEncoder
from core.utils.legal_notice import legal_notice_rows
from core.utils.pseudonymise import PseudonymisationError, pseudonymise

SOURCE = "/home/fleet/flotta-rossi/ROSSI_MARIO_I999100000000000.ddd"

# The original values, as the synthetic file holds them.
DRIVER_CARD = "I999100000000000"        # 14 + replacement index + renewal index
CODRIVER_CARD = "I999200000000001"
COMPANY_CARD = "I999300000000002"
WORKSHOP_CARD = "I999400000000003"
CONTROL_CARD = "I999500000000004"
PLATE = "AB123CD"
OLD_PLATE = "XY987ZZ"
VIN = "WVWZZZ3CZ9E123456"
OLD_VIN = "TESTVIN0000654321"
LICENCE = "U1M9999999A"
VU_SERIAL_HEX = "1A2B3C4D05230107"       # ExtendedSerialNumber: serial 0x1A2B3C4D
VU_SERIAL = 0x1A2B3C4D                   # 439041101
SENSOR_SERIAL_HEX = "0BADCAFE06220207"
SENSOR_SERIAL = 0x0BADCAFE               # 195939070
GNSS_SERIAL_HEX = "5E5E5E5E07210307"
ICC_SERIAL = "0x00C0FFEE"
SEAL = "SEAL778899"

SECRETS = [
    "ROSSI", "MARIO", "VERDI", "ANNA", "TRASPORTI ESEMPIO", "OFFICINA PROVA",
    "Via Sintetica 1", DRIVER_CARD, CODRIVER_CARD, COMPANY_CARD, WORKSHOP_CARD, CONTROL_CARD,
    PLATE, OLD_PLATE, VIN, OLD_VIN, LICENCE, VU_SERIAL_HEX, str(VU_SERIAL),
    SENSOR_SERIAL_HEX, str(SENSOR_SERIAL), GNSS_SERIAL_HEX, "00C0FFEE", SEAL,
    "12/03/1980", "45.0683333", "9.2083333", "/home/fleet/flotta-rossi", "ROSSI_MARIO",
    "c0ffee0000000000aa", "5f20",
]


def _card(number, card_type=1):
    return {"card_type": card_type, "nation": "Italy", "card_number": number}


def _serial(number, month=5, year=23, maker=0x01):
    return {"serial_number": number, "month_year_bcd": f"{month:02d}{year:02d}",
            "month": month, "year_suffix": year, "equipment_type": 6,
            "manufacturer_code": maker}


def _vu():
    """A synthetic VU result in the parser's own field names."""
    return {
        "metadata": {"filename": "ROSSI_MARIO_I999100000000000.ddd", "is_vu": True,
                     "generation": "G1 (Digital)", "file_sha256": "ab" * 32,
                     "file_size_bytes": 4096, "app_version": "2.11.0",
                     "parse_warnings": [f"could not read {SOURCE}"]},
        "vehicle": {"plate": PLATE, "vin": VIN, "registration_nation": "Italy"},
        "vu_info": {"serial_number": VU_SERIAL_HEX,
                    "vu_serial": f"{VU_SERIAL} · 05/23 · Maker",
                    "vu_serial_decoded": _serial(VU_SERIAL),
                    "sensor_serial_number": SENSOR_SERIAL_HEX,
                    "sensor_serial": f"{SENSOR_SERIAL} · 06/22 · Maker",
                    "sensor_serial_extended": _serial(SENSOR_SERIAL, 6, 22),
                    "manufacturer_name": "Synthetic Tachographs SpA",
                    "manufacturer_address": "Industrial Road 9",
                    "vu_software_version": "0101"},
        "sensor_gnss_couplings": [{"sensor_gnss_serial_hex": GNSS_SERIAL_HEX,
                                   "sensor_gnss_serial": _serial(0x5E5E5E5E, 7, 21)}],
        "card_icc": {"ic_serial_number": ICC_SERIAL, "ic_identifier": "0x2020",
                     "extended_serial_number": "00C0FFEE04230108",
                     "extended_serial_number_label": str(0x00C0FFEE)},
        "seal_data_vu": [{"equipment_type": 6, "manufacturer_code": "SY",
                          "seal_identifier": SEAL, "raw_hex": SEAL.encode().hex()}],
        "company_locks": [{"lock_in_time": "2025-01-01T00:00:00+00:00",
                           "company_name": "TRASPORTI ESEMPIO SRL",
                           "company_address": "Via Sintetica 1, Roma",
                           "company_card": _card(COMPANY_CARD, 4)}],
        "control_activities": [{"control_type": 1, "control_card": _card(CONTROL_CARD, 3)}],
        "card_iw_records": [
            {"holder_surname": "ROSSI", "holder_first_names": "MARIO",
             "card": _card(DRIVER_CARD), "card_expiry": "2030-01-01",
             "previous_vehicle": {"plate": OLD_PLATE, "nation": "Italy"},
             "odometer_insertion_km": 120000},
            {"holder_surname": "VERDI", "holder_first_names": "ANNA",
             "card": _card(CODRIVER_CARD), "card_expiry": "2031-02-02"},
        ],
        "drivers": [{"surname": "ROSSI", "firstname": "MARIO", "card_number": DRIVER_CARD,
                     "birth_date": "12/03/1980", "licence_number": LICENCE}],
        "card_numbers": [DRIVER_CARD, CODRIVER_CARD],
        "calibrations": [{"purpose": "activation", "workshop_name": "OFFICINA PROVA",
                          "workshop_address": "Via Sintetica 1, Milano",
                          "workshop_card": _card(WORKSHOP_CARD, 2),
                          "vin": OLD_VIN, "plate": OLD_PLATE,
                          "k_constant": 6200, "speed_limit": 90}],
        "calibration_vins": [OLD_VIN, VIN],
        "events": [{"description": "Card conflict",
                    "card_driver_begin": _card(DRIVER_CARD),
                    "note": "first seen on ab 123 cd, card i9991000000000 (no indexes)"},
                   {"description": f"Vehicle {VIN.lower()} / {PLATE.encode().hex()}"}],
        "places": [{"timestamp": "2025-05-02T08:00:00+00:00", "country": "Italy",
                    "region": "Lombardia",
                    "gnss_place": {"geo": {"latitude_deg": 45.0683333,
                                           "longitude_deg": 9.2083333}}}],
        "border_crossings": [{"latitude": 45.0683333, "longitude": 9.2083333,
                              "nation_from": "I", "nation_to": "F"}],
        "vu_certificates": [{"format": "G1", "chr": "c0ffee0000000000aa",
                             "car": "4952FF0001", "public_key_hex": "5f20" + "00" * 8,
                             "signature_valid": True}],
        "signature_verification": {"summary": "All signatures valid",
                                   "signature_hex": "deadbeef"},
        "raw_tags": {"7601": [{"tag_name": "VuOverview", "data_hex": "00" * 8}]},
        "generations": {"Generation 1": {"_RawTags": {"x": [1]},
                                         "VehicleIdentification": {"plate": PLATE,
                                                                   "vin": VIN}}},
        "activities": [{"date": "02/05/2025", "day_distance_km": 450,
                        "changes": [{"time": "08:00", "activity": "DRIVE",
                                     "slot": "First", "card_inserted": True}]}],
        "card_bytes": b"ROSSI MARIO",
    }


def _hit(secret, text):
    """Whether *secret* is in *text*, also without spaces and in any case."""
    squeezed = re.sub(r"\s", "", text).upper()
    target = re.sub(r"\s", "", secret).upper()
    if len(target) >= 6:
        return target in squeezed
    return re.search(rf"(?<![0-9A-Za-z]){re.escape(secret)}(?![0-9A-Za-z])", text, re.I)


def _dump(data):
    return json.dumps(data, cls=BytesEncoder, ensure_ascii=False, default=str)


@pytest.fixture
def copied():
    return pseudonymise(_vu(), SOURCE)


# ── the copy ───────────────────────────────────────────────────────────────

def test_no_personal_value_is_left_in_any_form(copied):
    text = _dump(copied)
    left = [secret for secret in SECRETS if _hit(secret, text)]
    assert not left, left


def test_the_original_is_not_changed():
    original = _vu()
    before = copy.deepcopy(original)
    pseudonymise(original, SOURCE)
    assert original == before


def test_one_value_gets_one_placeholder_everywhere(copied):
    assert copied["vehicle"]["plate"] == "PLATE-0001"
    assert copied["generations"]["Generation 1"]["VehicleIdentification"]["plate"] == "PLATE-0001"
    driver = copied["card_iw_records"][0]
    card = driver["card"]["card_number"]
    assert re.fullmatch(r"CARD-\d{4}", card)
    assert copied["card_numbers"][0] == card
    assert copied["events"][0]["card_driver_begin"]["card_number"] == card
    assert copied["drivers"][0]["card_number"] == card
    # The same person in two records: one "Driver n".
    assert driver["holder_surname"] == copied["drivers"][0]["surname"] == "Driver 1"
    assert copied["card_iw_records"][1]["holder_surname"] == "Driver 2"
    # The free text takes the same placeholders.
    assert "PLATE-0001" in copied["events"][0]["note"]
    assert card in copied["events"][0]["note"]
    assert copied["events"][1]["description"] == "Vehicle VIN-0001 / PLATE-0001"


def test_each_kind_has_its_placeholder(copied):
    text = _dump(copied)
    for placeholder in ("Driver 1", "Driver 2", "Company 1", "Workshop 1", "CARD-0005",
                        "LICENCE-0001", "PLATE-0002", "VIN-0002", "VU-0001", "SENSOR-0001",
                        "GNSS-0001", "ICC-0001", "SEAL-0001"):
        assert placeholder in text, placeholder


def test_a_serial_in_its_three_renderings_is_one_device(copied):
    info = copied["vu_info"]
    assert info["serial_number"] == info["vu_serial"] == "VU-0001"
    assert info["vu_serial_decoded"]["serial_number"] == "VU-0001"
    assert info["sensor_serial_number"] == info["sensor_serial"] == "SENSOR-0001"
    assert info["sensor_serial_extended"]["serial_number"] == "SENSOR-0001"
    # The manufacturer and type codes stay.
    assert info["vu_serial_decoded"]["manufacturer_code"] == 0x01
    assert info["vu_serial_decoded"]["equipment_type"] == 6
    assert copied["seal_data_vu"][0]["manufacturer_code"] == "SY"


def test_placeholders_are_numbered_not_hashed(copied):
    cards = sorted(set(re.findall(r"CARD-\d{4}", _dump(copied))))
    assert cards == [f"CARD-{n:04d}" for n in range(1, 6)]


def test_removed_values(copied):
    assert copied["drivers"][0]["birth_date"] == pseudo.REMOVED
    assert copied["company_locks"][0]["company_address"] == pseudo.REMOVED
    assert copied["calibrations"][0]["workshop_address"] == pseudo.REMOVED
    geo = copied["places"][0]["gnss_place"]["geo"]
    assert geo == {"latitude_deg": None, "longitude_deg": None}
    assert copied["border_crossings"][0]["latitude"] is None
    assert copied["metadata"]["file_sha256"] == pseudo.REMOVED
    assert copied["metadata"]["filename"] == ""
    assert copied["raw_tags"] == {}
    assert copied["generations"]["Generation 1"]["_RawTags"] == {}
    assert copied["vu_certificates"][0]["chr"] == pseudo.REMOVED
    assert copied["vu_certificates"][0]["public_key_hex"] == pseudo.REMOVED
    assert copied["card_bytes"] == pseudo.REMOVED
    assert SOURCE not in copied["metadata"]["parse_warnings"][0]


def test_what_a_report_needs_is_kept(copied):
    original = _vu()
    assert copied["activities"] == original["activities"]
    assert copied["places"][0]["country"] == "Italy"
    assert copied["places"][0]["region"] == "Lombardia"
    assert copied["calibrations"][0]["k_constant"] == 6200
    assert copied["card_iw_records"][0]["odometer_insertion_km"] == 120000
    assert copied["card_iw_records"][0]["card_expiry"] == "2030-01-01"
    assert copied["vu_info"]["manufacturer_name"] == "Synthetic Tachographs SpA"
    assert copied["vu_info"]["manufacturer_address"] == "Industrial Road 9"
    assert copied["vu_certificates"][0]["car"] == "4952FF0001"
    assert copied["signature_verification"]["summary"] == "All signatures valid"
    assert copied["metadata"]["pseudonymised"] is True
    assert copied["metadata"]["pseudonymised_note"] == pseudo.NOTE


def test_a_value_left_over_stops_everything(monkeypatch):
    monkeypatch.setattr(pseudo._Pseudonymiser, "scrub", lambda self, node, forms: node)
    with pytest.raises(PseudonymisationError) as caught:
        pseudonymise(_vu(), SOURCE)
    assert "ROSSI" not in str(caught.value), "the error must not repeat the value"


def test_the_note_says_it_is_not_an_anonymisation():
    assert "Pseudonymised, not anonymised" in pseudo.NOTE
    rows = legal_notice_rows(pseudonymise(_vu(), SOURCE))
    assert rows[1] == (pseudo.LABEL, pseudo.NOTE)
    assert pseudo.LABEL not in dict(legal_notice_rows(_vu()))


# ── the files ──────────────────────────────────────────────────────────────

def _pdf_text(raw):
    text = b""
    for body in re.findall(rb"\d+ 0 obj(.*?)endobj", raw, re.S):
        if b"stream" not in body:
            continue
        stream = body.partition(b"stream")[2].lstrip(b"\r\n")
        stream = stream[:stream.rfind(b"endstream")].strip()
        try:
            text += zlib.decompress(stream)
        except zlib.error:
            if stream.endswith(b"~>") and not stream.startswith(b"<~"):
                stream = stream[:-2]
            text += zlib.decompress(base64.a85decode(stream, adobe=stream.startswith(b"<~")))
    return text.decode("latin-1")


def _excel_text(path):
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.load_workbook(path)
    cells = [str(cell.value) for sheet in book.worksheets for row in sheet.iter_rows()
             for cell in row if cell.value is not None]
    return "\n".join(cells + book.sheetnames)


def _sources():
    from app.engine import TachoParser
    yield "vu", _vu()
    yield "card", TachoParser("tests/mock_data/mock_g2_card.ddd").parse()


@pytest.mark.parametrize("kind", ["PDF", "Excel", "CSV", "JSON"])
def test_the_written_files_hold_no_personal_value(kind, tmp_path):
    from app.export import ExportManager
    for name, data in _sources():
        copied = pseudonymise(data, SOURCE)
        extension = {"PDF": "pdf", "Excel": "xlsx", "CSV": "csv", "JSON": "json"}[kind]
        path = tmp_path / f"{name}.{extension}"
        if kind == "PDF":
            pytest.importorskip("reportlab")
            ExportManager.export_to_pdf(copied, str(path))
            text = _pdf_text(path.read_bytes())
        elif kind == "Excel":
            ExportManager.export_to_excel(copied, str(path))
            text = _excel_text(path)
        elif kind == "CSV":
            ExportManager.export_to_csv(copied, str(path))
            text = path.read_text(encoding="utf-8-sig")
        else:
            path.write_text(_dump(copied), encoding="utf-8")
            text = path.read_text(encoding="utf-8")
        secrets = SECRETS + (["BIANCHI", "LUCA", "mock_g2_card", "AB123CD", "DE456FG",
                              "WVWZZZ3CZ9E123456", "TACHOCOMPANY", "TRASPORTI SRL",
                              "123456789ABCDEF0", "305419896", "15/07/1990"]
                             if name == "card" else [])
        left = [secret for secret in secrets if _hit(secret, text)]
        assert not left, f"{kind} of the {name}: {left}"
        assert "CARD-0001" in text, f"{kind} of the {name}: no placeholder, nothing read"
        # The note opens the file (the PDF breaks it into lines: its first words).
        assert "Pseudonymised export: names, card numbers" in text, kind
        if kind != "PDF":
            assert pseudo.NOTE in text, kind


# ── values met where the walk by field name does not look (review of #92) ──

def _minimal(**fields):
    data = {"metadata": {"generation": "G2", "is_vu": True}}
    data.update(fields)
    return data


def test_a_removed_value_copied_in_a_text_is_removed():
    """Birth date, address and position are removed from the free text too."""
    data = _minimal(
        drivers=[{"surname": "ROSSI", "firstname": "MARIO", "birth_date": "12/03/1980"}],
        calibrations=[{"workshop_address": "Via Sintetica 1, 20100 Milano"}],
        places=[{"gnss_place": {"geo": {"latitude_deg": 45.0683333,
                                        "longitude_deg": 9.2083333}}}],
        events=[{"note": "born 12/03/1980 (1980-03-12), at Via Sintetica 1 "
                         "and 20100 Milano, seen at 45.0683333 / 9.2083333, "
                         "also written 45.0683, 9,20833; office in Milano"}])
    note = pseudonymise(data)["events"][0]["note"]
    for secret in ("12/03/1980", "1980-03-12", "Sintetica", "20100", "45.068", "9.208", "9,208"):
        assert secret not in note, (secret, note)
    assert pseudo.REMOVED in note
    # A town alone is not a personal value: it stays.
    assert note.endswith("office in Milano")


def test_a_name_written_together_is_replaced():
    data = _minimal(drivers=[{"surname": "ROSSI", "firstname": "MARIO"}],
                    events=[{"note": "MarioRossi, rossi.mario, ROSSI_MARIO, Mario-Rossi"}])
    note = pseudonymise(data)["events"][0]["note"]
    assert "ROSSI" not in note.upper() and "MARIO" not in note.upper(), note
    assert note.count("Driver 1") == 4


def test_a_hex_serial_is_also_met_as_its_decimal():
    data = _minimal(vu_info={"serial_number": "1A2B3C4D05230107"},
                    events=[{"note": "serial 439041101 replaced"}])
    copied = pseudonymise(data)
    assert copied["events"][0]["note"] == "serial VU-0001 replaced"
    assert copied["vu_info"]["serial_number"] == "VU-0001"


@pytest.mark.parametrize("key", ["owner_name", "full_name", "display_name", "last_name",
                                 "co_driver_name", "contact_name"])
def test_a_person_name_under_any_name_field_is_replaced(key):
    data = _minimal(company_locks=[{key: "Luigi Bianchi"}],
                    events=[{"note": "locked by LUIGI BIANCHI"}])
    copied = pseudonymise(data)
    assert copied["company_locks"][0][key] == "Driver 1"
    assert copied["events"][0]["note"] == "locked by Driver 1"


def test_other_name_fields_are_kept():
    data = _minimal(events=[{"event_name": "Card conflict", "tag_name": "VuOverview",
                             "manufacturer_name": "Synthetic Tachographs SpA"}])
    assert pseudonymise(data)["events"][0] == data["events"][0]


def test_a_short_surname_does_not_replace_a_common_word():
    data = _minimal(drivers=[{"surname": "LI", "firstname": "WEI"}],
                    events=[{"note": "li vedi qui: LI WEI, card of Li"}])
    copied = pseudonymise(data)
    assert copied["drivers"][0]["surname"] == "Driver 1"
    assert copied["events"][0]["note"] == "li vedi qui: Driver 1, card of Driver 1"


def test_g1_workshop_and_company_fields_are_replaced():
    """The G1 vehicle unit names a workshop and a company under their bare keys."""
    data = _minimal(
        calibrations=[{"workshop": "OFFICINA PROVA", "workshop_address": "Via Sintetica 1"}],
        workshops=["OFFICINA PROVA", "SECONDA OFFICINA"],
        download_activities=[{"company": "TRASPORTI ESEMPIO SRL", "card": "I999300000000002"}],
        vu_overview={"last_download": {"company": "TRASPORTI ESEMPIO SRL"}},
        events=[{"note": "calibrated by Officina Prova for Trasporti Esempio Srl"}])
    copied = pseudonymise(data)
    assert copied["calibrations"][0]["workshop"] == "Workshop 1"
    assert copied["workshops"] == ["Workshop 1", "Workshop 2"]
    assert copied["download_activities"][0]["company"] == "Company 1"
    assert copied["vu_overview"]["last_download"]["company"] == "Company 1"
    assert copied["events"][0]["note"] == "calibrated by Workshop 1 for Company 1"


#: Keys the parsers emit whose name looks personal but whose value is not a
#: person, a company, an address or an identifier of this download.
NOT_PERSONAL = {
    "ca_identifier": "the certificate authority's reference",
    "co_driver_activities": "a container: its fields are walked",
    "company_holders": "a container", "company_info": "a container",
    "company_locks": "a container", "inserted_drivers": "a container",
    "seal_data_vu": "a container", "vu_identifications": "a container",
    "seals": "a container (seal_identifier inside)",
    "trailer_registrations": "a container (trailer_plate inside)",
    "vehicle_registration": "a container (plate inside)",
    "driver": "a container (card_number, surname… inside); as a text it is a name",
    "days_driving": "a count", "file_identifier": "an elementary file ID",
    "ic_identifier": "the chip maker's code", "identified_oids": "certificate OIDs",
    "licence_issuing_nation": "a country", "registration_code_page": "a code page",
    "registration_nation": "a country", "registration_nation_code": "a country code",
    "manufacturer_address": "the tachograph maker", "manufacturer_name": "the tachograph maker",
    "personaliser_id": "the card personaliser", "personaliser_id_label": "the card personaliser",
    "structurally_identified_bytes": "coverage", "structurally_identified_pct": "coverage",
    "tag_name": "a tag name", "vin_status": "a status", "name": "a section or OID name; "
    "a company's or workshop's name is classified by its parent",
    "workshop_card_expiry": "a date", "entity_name": "the period report, not a parsed result",
}
_LOOKS_PERSONAL = re.compile(
    r"name|address|surname|holder|workshop|compan|plate|vrn|vin|card_?num|serial|licen[cs]e|"
    r"birth|latitude|longitude|owner|driver|person|seal|registration|identif|phone|mail|"
    r"street|city|postal|zip")


def _emitted_keys():
    """Every dict key the parsers and decoders write (card and VU, G1 and G2)."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    keys = set()
    for path in [*(root / "core").rglob("*.py"), root / "app" / "engine.py"]:
        if path.name == "pseudonymise.py":
            continue
        text = path.read_text(encoding="utf-8")
        keys |= set(re.findall(r"[\"']([a-z][a-z0-9_]*)[\"']\s*:", text))
        keys |= set(re.findall(r"\[\s*[\"']([a-z][a-z0-9_]*)[\"']\s*\]\s*=", text))
        keys |= set(re.findall(r"setdefault\(\s*[\"']([a-z][a-z0-9_]*)[\"']", text))
    return keys


def test_every_personal_looking_key_the_parsers_emit_is_classified():
    """A new parser field named like a name, address or identifier needs a decision."""
    keys = _emitted_keys()
    assert {"workshop", "workshops", "company", "surname", "plate"} <= keys
    unclassified = sorted(
        key for key in keys
        if _LOOKS_PERSONAL.search(key) and key not in NOT_PERSONAL
        and pseudo._category(key, [], "X1234") is None
        and pseudo._category(key, [], ["X1234"]) is None)
    assert not unclassified, unclassified


def test_field_names_are_never_rewritten():
    data = _minimal(drivers=[{"surname": "DAY", "firstname": "ANNA"}],
                    activities=[{"date": "02/05/2025", "day_distance_km": 450,
                                 "changes": []}],
                    events=[{"note": "Anna Day, day shift"}])
    copied = pseudonymise(data)
    assert list(copied["activities"][0]) == ["date", "day_distance_km", "changes"]
    assert copied["events"][0]["note"] == "Driver 1, day shift"


@pytest.mark.parametrize("surname", ["CARD", "DATE", "PERSON", "VIN", "DRIVER", "NAMES"])
def test_a_name_that_is_a_word_of_the_note_or_a_placeholder(surname):
    """The program's note and placeholders are not the driver's words."""
    data = _minimal(drivers=[{"surname": surname, "firstname": "ANNA",
                              "card_number": "I999200000000001"}],
                    vehicle={"plate": "AB123CD", "vin": "TESTVIN0000000001"})
    copied = pseudonymise(data)
    assert copied["metadata"]["pseudonymised_note"] == pseudo.NOTE
    assert copied["drivers"][0]["card_number"] == "CARD-0001"
    assert copied["vehicle"] == {"plate": "PLATE-0001", "vin": "VIN-0001"}
    assert copied["drivers"][0]["surname"] == "Driver 1"


def test_dashes_dots_and_spaces_do_not_hide_an_identifier():
    data = _minimal(vehicle={"plate": "AB123CD"},
                    calibrations=[{"plate": "AB-123-CD"}],
                    events=[{"note": "seen on AB-123-CD, ab.123.cd and AB 123 CD"}])
    copied = pseudonymise(data)
    assert copied["vehicle"]["plate"] == copied["calibrations"][0]["plate"] == "PLATE-0001"
    assert copied["events"][0]["note"] == "seen on PLATE-0001, PLATE-0001 and PLATE-0001"


def test_the_g1_driver_field_is_a_name():
    """The G1 vehicle unit writes "SURNAME FIRSTNAME" under "driver" in its records."""
    data = _minimal(drivers=[{"surname": "ROSSI", "firstname": "MARIO"}],
                    activities=[{"date": "02/05/2025", "driver": "ROSSI MARIO"}],
                    events=[{"description": "Card conflict", "driver": "VERDI ANNA"}])
    copied = pseudonymise(data)
    assert copied["activities"][0]["driver"] == "Driver 1"
    assert copied["events"][0]["driver"] == "Driver 2"
    assert copied["events"][0]["description"] == "Card conflict"


def test_a_name_that_is_a_code_of_the_file_leaves_the_code():
    """A driver called Rest or First: the activity REST and the slot First stay."""
    data = _minimal(drivers=[{"surname": "REST", "firstname": "FIRST"}],
                    activities=[{"date": "02/05/2025", "changes": [
                        {"time": "08:00", "activity": "REST", "slot": "First"},
                        {"time": "09:00", "activity": "DRIVE", "slot": "First"}]}],
                    events=[{"note": "card of First Rest, seen by REST FIRST"}])
    copied = pseudonymise(data)
    changes = copied["activities"][0]["changes"]
    assert [(c["activity"], c["slot"]) for c in changes] == [("REST", "First"),
                                                             ("DRIVE", "First")]
    assert copied["drivers"][0]["surname"] == "Driver 1"
    assert copied["events"][0]["note"] == "card of Driver 1, seen by Driver 1"


def test_accents_do_not_hide_a_name():
    data = _minimal(drivers=[{"surname": "MÜLLER", "firstname": "JÜRGEN"},
                             {"surname": "WEISS", "firstname": "ANNA"}],
                    events=[{"note": "Jürgen Müller, JURGEN MULLER, Juergen Mueller; "
                                     "Anna Weiß"}])
    note = pseudonymise(data)["events"][0]["note"]
    assert note == "Driver 1, Driver 1, Driver 1; Driver 2", note


# ── third review (Reviewer, bbee6af) ──────────────────────────────────────

def test_a_one_word_name_alone_in_a_text_field_is_replaced():
    """Only a code field keeps a value equal to a one-word name (the activity REST)."""
    data = _minimal(drivers=[{"surname": "BIANCHI", "firstname": "LUCA"}],
                    company_locks=[{"company_name": "ESEMPIO"}],
                    calibrations=[{"workshop_name": "PROVA"}],
                    activities=[{"date": "02/05/2025", "changes": [
                        {"time": "08:00", "activity": "BIANCHI", "slot": "LUCA"}]}],
                    events=[{"note": "BIANCHI"}, {"note": "luca"}, {"note": "Esempio"},
                            {"description": "PROVA"}])
    copied = pseudonymise(data)
    assert [e.get("note", e.get("description")) for e in copied["events"]] == [
        "Driver 1", "Driver 1", "Company 1", "Workshop 1"]
    change = copied["activities"][0]["changes"][0]
    assert (change["activity"], change["slot"]) == ("BIANCHI", "LUCA")


def test_every_rendering_of_a_serial_is_found():
    """The 16 hex digits, their first 8 or 12, the decimal, and "decimal · MM/YY · maker"."""
    for original in ("1A2B3C4D05230107", "439041101 · 05/23 · VDO"):
        data = _minimal(vu_info={"vu_serial": original},
                        events=[{"note": "hex 1A2B3C4D, with the date 1a2b3c4d0523, "
                                         "decimal 439041101, whole 1A2B3C4D05230107"}])
        note = pseudonymise(data)["events"][0]["note"]
        assert note == "hex VU-0001, with the date VU-0001, decimal VU-0001, whole VU-0001", \
            (original, note)


def test_a_key_that_holds_a_name_is_replaced_or_reported():
    data = _minimal(drivers=[{"surname": "BIANCHI", "firstname": "LUCA"}],
                    events=[{"seen_by": {"Luca Bianchi": 3, "BIANCHI": 1}}])
    copied = pseudonymise(data)
    assert copied["events"][0]["seen_by"] == {"Driver 1": 1}
    worker = pseudo._Pseudonymiser()
    worker.replace(copy.deepcopy(data), [])
    matcher = worker.matcher(worker.forms())
    assert worker.leftovers({"bianchi_luca": 1, "luca": 2, "day_distance_km": 3,
                             "Luca Bianchi": 4}, matcher) == ["$ (key)"] * 3


def test_umlauts_written_out_are_found_both_ways():
    for card, other in (("MUELLER", ("Müller", "MULLER", "Mueller")),
                        ("MULLER", ("Müller", "MUELLER", "Mueller"))):
        data = _minimal(drivers=[{"surname": card, "firstname": "JAN"}],
                        events=[{"note": ", ".join(f"Jan {name}" for name in other)}])
        note = pseudonymise(data)["events"][0]["note"]
        assert note == "Driver 1, Driver 1, Driver 1", (card, note)


@pytest.mark.parametrize("key", ["controlling_officer_name", "vehicle_owner_full_name",
                                 "workshop_technician_name"])
def test_a_name_field_with_a_prefix_is_a_name(key):
    data = _minimal(controls=[{key: "Luigi Bianchi"}])
    assert pseudonymise(data)["controls"][0][key] == "Driver 1"


# ── a vehicle unit of a real download's size (QA, bbee6af) ────────────────

def big_vu(cards=300, days=365, changes_per_day=60, events=3000, places=5000):
    """A synthetic G2 vehicle-unit result of a real VU's size: about 4.5 MB as JSON.

    Hundreds of cards, names and plates, a year of activity changes, thousands
    of events naming them in free text, and thousands of GNSS positions.
    """
    surnames = ["ROSSI", "BIANCHI", "VERDI", "MÜLLER", "WEISS", "NOWAK", "LI", "SILVA",
                "PAPADOPOULOS", "JANSEN", "DUBOIS", "HORVAT", "KOVAC", "NIELSEN", "POPESCU"]
    firsts = ["MARIO", "ANNA", "JAN", "LUCA", "ELENA", "PIOTR", "SOFIA", "IVAN", "EVA"]
    people = [{"holder_surname": f"{surnames[n % 15]}{'' if n < 15 else n}",
               "holder_first_names": firsts[n % 9],
               "card": {"card_type": 1, "nation": "Italy", "card_number": f"I999{n:09d}00"},
               "card_expiry": "2030-01-01",
               "previous_vehicle": {"plate": f"ZZ9{n % 100:02d}ZZ", "nation": "Italy"}}
              for n in range(cards)]
    kinds = ["DRIVE", "REST", "WORK", "AVAILABLE"]
    activities = [{"date": f"{1 + d % 28:02d}/{1 + d // 28 % 12:02d}/2025",
                   "odometer_midnight_km": 100000 + d * 400,
                   "changes": [{"time": f"{(m * 24) // changes_per_day:02d}:{m % 60:02d}",
                                "activity": kinds[(d + m) % 4], "slot": ("First", "Second")[m % 2],
                                "card_status": "inserted", "driving_status": "single"}
                               for m in range(changes_per_day)]}
                  for d in range(days)]
    return {
        "metadata": {"generation": "G2", "is_vu": True, "file_size_bytes": 3_000_000},
        "vehicle": {"plate": "ZZ999ZZ", "vin": "TESTVIN0000123456"},
        "vu_info": {"serial_number": "1A2B3C4D05230107", "vu_serial": "439041101 · 05/23 · VDO"},
        "card_iw_records": people,
        "activities": activities,
        "events": [{"description": "Card conflict", "event_type": 1 + e % 40,
                    "card_driver_begin": people[e % cards]["card"],
                    "note": f"seen on {people[e % cards]['previous_vehicle']['plate']} "
                            f"by {people[e % cards]['holder_first_names']} "
                            f"{people[e % cards]['holder_surname']}, "
                            f"card {people[e % cards]['card']['card_number']}"}
                   for e in range(events)],
        "places": [{"timestamp": f"2025-05-02T08:{p % 60:02d}:00+00:00", "country": "Italy",
                    "gnss_place": {"geo": {"latitude_deg": 45 + p / 1e4,
                                           "longitude_deg": 9 + p / 1e4}},
                    "odometer_km": 120000 + p} for p in range(places)],
        "detailed_speed": [{"timestamp": f"2025-05-02T{h % 24:02d}:00:00Z",
                            "speeds": [(h * 7 + s) % 90 for s in range(60)]}
                           for h in range(2000)],
    }


def test_a_vehicle_unit_of_a_real_size_is_done_in_seconds():
    """QA: a real G2 VU did not finish in 90 s. Target 5 s; the limit is wide for slow CI."""
    import time
    data = big_vu()
    assert len(json.dumps(data, cls=BytesEncoder)) > 4_000_000
    started = time.perf_counter()
    copied = pseudonymise(data)
    elapsed = time.perf_counter() - started
    assert elapsed < 20, f"{elapsed:.1f} s"
    text = json.dumps(copied, cls=BytesEncoder, ensure_ascii=False)
    for secret in ("ROSSI", "MÜLLER", "I99900000000700", "ZZ901ZZ", "TESTVIN0000123456",
                   "439041101", "1A2B3C4D", "45.0123"):
        assert secret.lower() not in text.lower(), secret
    assert re.fullmatch(r"seen on PLATE-\d{4} by Driver \d+, card CARD-\d{4}",
                        copied["events"][7]["note"]), copied["events"][7]["note"]


def test_the_control_and_workshop_card_fields_of_f09_are_replaced():
    """#101: a control card's Controls Performed, a workshop card's calibrations."""
    data = _minimal(
        controller_activities=[{"control_type": 192, "controlled_card_type": 1,
                                "controlled_card_nation": "I",
                                "controlled_card_number": "I999100000000000",
                                "controlled_vehicle_nation": "I",
                                "controlled_vehicle_plate": "ZZ999ZZ"}],
        calibrations=[{"vin": "TESTVIN0000123456", "sensor_gnss_serial_number": "5E5E5E5E07210307",
                       "rcm_serial_number": "6F6F6F6F07210308",
                       "seals": [{"equipment_type": 6, "seal_identifier": "0a0b0c0d01020304"}]}],
        events=[{"note": "controlled I999100000000000 on ZZ999ZZ, seal 0a0b0c0d01020304"}])
    copied = pseudonymise(data)
    control = copied["controller_activities"][0]
    assert control["controlled_card_number"].startswith("CARD-")
    assert control["controlled_vehicle_plate"].startswith("PLATE-")
    assert control["controlled_card_nation"] == "I" and control["control_type"] == 192
    calibration = copied["calibrations"][0]
    assert calibration["seals"][0]["seal_identifier"].startswith("SEAL-")
    assert calibration["sensor_gnss_serial_number"].startswith("GNSS-")
    assert calibration["rcm_serial_number"].startswith("RCM-")
    note = copied["events"][0]["note"]
    assert "I999" not in note and "ZZ999ZZ" not in note and "0a0b0c0d" not in note, note


# ── numbers of the file's layout (QA, a real VU, 8337197) ─────────────────

#: A VU serial whose decimal is a plausible offset in a download of some MB.
SMALL_SERIAL = 1234567


def _vu_with_offsets(**extra):
    """A VU whose serial's decimal is also the offset of one of its sections."""
    return _minimal(
        vu_info={"serial_number": f"{SMALL_SERIAL:08X}05230107",
                 "vu_serial": f"{SMALL_SERIAL} · 05/23 · VDO"},
        metadata={"generation": "G2", "is_vu": True, "file_size_bytes": 3_000_000,
                  "vu_units": [{"section": "Activities", "trep": 2, "offset": 1_000_000,
                                "length": 4096},
                               {"section": "Events", "trep": 3, "offset": SMALL_SERIAL,
                                "length": SMALL_SERIAL, "record_counts": {"events": 12}}]},
        raw_index={"tag": SMALL_SERIAL, "no_of_records": SMALL_SERIAL,
                   "record_size": SMALL_SERIAL, "pointer": SMALL_SERIAL,
                   "offsets": [12, SMALL_SERIAL]},
        events=[{"note": f"VU serial {SMALL_SERIAL} at the depot"}], **extra)


def test_an_offset_equal_to_a_serial_s_decimal_is_not_a_personal_value():
    """QA: the export of a real VU stopped at $.metadata.vu_units[57].offset."""
    copied = pseudonymise(_vu_with_offsets())
    units = copied["metadata"]["vu_units"]
    assert units[1]["offset"] == SMALL_SERIAL and units[1]["length"] == SMALL_SERIAL
    assert copied["raw_index"]["tag"] == SMALL_SERIAL
    assert copied["raw_index"]["no_of_records"] == SMALL_SERIAL
    assert copied["raw_index"]["offsets"] == [12, SMALL_SERIAL]
    # The serial itself, and its decimal in a text, are still replaced.
    assert copied["vu_info"]["vu_serial"].startswith("VU-")
    assert copied["events"][0]["note"] == f"VU serial {copied['vu_info']['vu_serial']} at the depot"


@pytest.mark.parametrize("field", [
    {"reference": 0x1A2B3C4D},                       # a long number under another key
    {"odometer_km": 0x1A2B3C4D},                     # …the same under a measure key
    {"vu_serial_count": f"serial {SMALL_SERIAL}"},   # a layout key with a text
    {"offset": f"{SMALL_SERIAL}"},                   # a layout key with a number as text
    {"card_number_index": "I999100000000000"},       # a personal value under it
])
def test_the_layout_rule_lets_nothing_else_through(field):
    """Only an *integer* under a layout key is skipped; anything else is checked."""
    data = _vu_with_offsets(other=field, drivers=[{"card_number": "I999100000000000"}],
                            sensor={"sensor_serial_number": "1A2B3C4D06220207"})
    try:
        copied = pseudonymise(data)
    except PseudonymisationError as error:
        assert "$.other" in str(error), error            # reported: never written
        return
    name = next(iter(field))
    if name == "odometer_km":            # a reading is a measure: kept as it is
        assert copied["other"][name] == 0x1A2B3C4D
        return
    value = copied["other"][name]
    assert str(SMALL_SERIAL) not in str(value) and "I999" not in str(value), value


def test_a_short_number_is_replaced_only_as_a_word_of_its_own():
    """Below 8 digits the decimal of a serial is searched only as a word of its own."""
    data = _vu_with_offsets()
    data["events"] = [{"note": f"serial {SMALL_SERIAL}, ({SMALL_SERIAL})."},
                      {"note": f"code A{SMALL_SERIAL}B, ref {SMALL_SERIAL}9, "
                               f"1{SMALL_SERIAL}, 12 34 567"}]
    copied = pseudonymise(data)
    serial = copied["vu_info"]["vu_serial"]
    assert copied["events"][0]["note"] == f"serial {serial}, ({serial})."
    assert copied["events"][1]["note"] == data["events"][1]["note"]


def test_a_number_of_eight_digits_or_more_is_found_anywhere():
    """439041101 (9 digits) is the serial also inside a longer word, as before."""
    data = _minimal(vu_info={"serial_number": "1A2B3C4D05230107"},
                    events=[{"note": "ref A439041101B"}])
    assert pseudonymise(data)["events"][0]["note"] == "ref AVU-0001B"


def test_a_removed_number_equal_to_an_odometer_reading_is_not_a_personal_value():
    """QA, a real VU: 44 odometer readings and 2 offsets equal to a removed 5-digit number.

    In a text the removed numbers go, as words of their own (5442 too: from 4 digits).
    """
    data = _minimal(
        gnss_places=[{"timestamp": "2025-05-02T08:00:00+00:00", "latitude": 27072,
                      "longitude": 5442, "odometer_km": 33000}],
        card_iw_records=[{"odometer_insertion_km": 27072, "odometer_withdrawal_km": 27100,
                          "odometer_raw": 27072}],
        metadata={"generation": "G2", "is_vu": True,
                  "vu_units": [{"offset": 27072, "length": 512}]},
        activities=[{"date": "02/05/2025", "odometer_km": 27072, "day_distance_km": 28}],
        events=[{"note": "position 27072 / 5442; trip 27072km, ref A27072"}])
    copied = pseudonymise(data)
    assert copied["gnss_places"][0]["latitude"] is None            # removed
    assert copied["card_iw_records"][0]["odometer_insertion_km"] == 27072
    assert copied["card_iw_records"][0]["odometer_raw"] == 27072
    assert copied["activities"][0]["odometer_km"] == 27072
    assert copied["metadata"]["vu_units"][0]["offset"] == 27072
    # In a text, the removed number is removed as a word of its own only.
    assert copied["events"][0]["note"] == "position — / —; trip 27072km, ref A27072"


# ── the Reviewer's probes on 8337197 ──────────────────────────────────────

@pytest.mark.parametrize("surname, text", [
    ("ÆGIR", "seen ÆGIR, Ægir"), ("ŒUVRE", "seen ŒUVRE"),
    ("AEGIR", "seen ÆGIR"), ("OEUVRE", "seen Œuvre"),
])
def test_a_ligature_is_found_as_written_and_written_out(surname, text):
    data = _minimal(drivers=[{"surname": surname, "firstname": "MARIO"}],
                    events=[{"note": text}])
    note = pseudonymise(data)["events"][0]["note"]
    assert "Æ" not in note.upper() and "Œ" not in note.upper(), note
    assert "Driver 1" in note, note


def test_a_short_accented_name_is_found_as_written():
    data = _minimal(drivers=[{"surname": "ÅSE", "firstname": "MARIO"}],
                    events=[{"note": "ÅSE, Åse and ASE"}])
    note = pseudonymise(data)["events"][0]["note"]
    assert note == "Driver 1, Driver 1 and Driver 1", note


def test_a_one_letter_name_is_replaced_in_its_field():
    """One letter is not searched in a text (it is in every word), but its field is replaced."""
    data = _minimal(card_iw_records=[{"holder_surname": "Ø", "holder_first_names": "J"}],
                    drivers=[{"surname": "Q", "firstname": "MARIO"}])
    copied = pseudonymise(data)
    assert copied["card_iw_records"][0]["holder_surname"].startswith("Driver ")
    assert copied["card_iw_records"][0]["holder_first_names"] == ""
    assert copied["drivers"][0]["surname"].startswith("Driver ")


@pytest.mark.parametrize("surname, firstname, text", [
    ("D'ANGELO", "MARIO", "seen DANGELO, D ANGELO, d’angelo"),
    ("O'NEILL", "ANNA", "seen ONEILL and O NEILL"),
    ("ROSSI", "ANNE-MARIE", "seen ANNE MARIE, ANNEMARIE, Anne-Marie"),
])
def test_an_apostrophe_or_a_hyphen_left_out_does_not_hide_a_name(surname, firstname, text):
    data = _minimal(drivers=[{"surname": surname, "firstname": firstname}],
                    events=[{"note": text}])
    note = pseudonymise(data)["events"][0]["note"]
    for part in re.split(r"[^A-Z]+", f"{surname} {firstname}"):
        if len(part) > 2:
            assert part.lower() not in note.lower().replace(" ", ""), (part, note)


def test_an_identifier_with_underscores_or_slashes_is_found():
    data = _minimal(vehicle={"plate": "ZZ999ZZ", "vin": "TESTVIN0000123456"},
                    drivers=[{"card_number": "I999100000000000"}],
                    events=[{"note": "ZZ_999_ZZ, ZZ/999/ZZ, TESTVIN_0000/123456, "
                                     "I999/1000/0000/0000"}])
    note = pseudonymise(data)["events"][0]["note"]
    assert "999" not in note and "TESTVIN" not in note, note


@pytest.mark.parametrize("written", ["9.057", "9.056", "9,057", "45.068", "45,0683"])
def test_a_position_rounded_or_cut_to_three_decimals_is_removed(written):
    data = _minimal(places=[{"gnss_place": {"geo": {"latitude_deg": 45.0683333,
                                                    "longitude_deg": 9.0567}}}],
                    events=[{"note": f"stopped at {written} for 2 h, ref 19.0571"}])
    note = pseudonymise(data)["events"][0]["note"]
    assert note == "stopped at \u2014 for 2 h, ref 19.0571", note


# ── short removed values (Lead, 4b41962) ──────────────────────────────────

@pytest.mark.parametrize("written", [
    "12/03/1980", "12.03.1980", "12-03-1980", "12 03 1980", "12/3/1980", "12/03/80",
    "1980-03-12", "1980/03/12", "12031980", "19800312", "12 March 1980", "12 Mar 1980",
    "March 12, 1980", "12 march 1980",
])
def test_a_birth_date_is_removed_however_it_is_written(written):
    data = _minimal(drivers=[{"surname": "ROSSI", "firstname": "MARIO", "birth_date": "12/03/1980"}],
                    events=[{"note": f"born {written}; with the firm since 1980, 12 trips"}])
    note = pseudonymise(data)["events"][0]["note"]
    assert note == "born —; with the firm since 1980, 12 trips", note


def test_a_raw_coordinate_of_four_digits_is_removed_as_a_word_of_its_own():
    """9°12.5' E is the raw longitude 9125: removed in its field and as a word in a text."""
    data = _minimal(
        gnss_places=[{"position": {"latitude_raw": 45312, "longitude_raw": 9125,
                                   "latitude_deg": 45.52, "longitude_deg": 9.2083333}}],
        activities=[{"date": "02/05/2025", "odometer_km": 9125}],
        events=[{"note": "fix 45312 9125 (-9125), ref A9125, 19125 km"}])
    copied = pseudonymise(data)
    assert copied["gnss_places"][0]["position"]["longitude_raw"] is None
    assert copied["activities"][0]["odometer_km"] == 9125            # a reading: kept
    assert copied["events"][0]["note"] == "fix — — (-—), ref A9125, 19125 km"


# ── coordinates anywhere (QA, 82441f7) and the Reviewer's last two ────────

_COORD_NAME = re.compile(r"(?:^|_)(?:lat|lon|lng|latitude|longitude)(?:_|$)")


def _coordinates(node, path="$"):
    """``(path, value)`` of every field named after a latitude or a longitude."""
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{path}.{key}"
            if _COORD_NAME.search(str(key).lower()) and not isinstance(value, (dict, list)):
                yield here, value
            yield from _coordinates(value, here)
    elif isinstance(node, (list, tuple)):
        for index, item in enumerate(node):
            yield from _coordinates(item, f"{path}[{index}]")


def _g2_vu_with_gnss():
    """A G2 VU result whose GNSS accumulated driving is decoded from synthetic bytes."""
    import struct
    from core.parser.vu_dispatcher import decode_gnss_ad, decode_place_daily
    card = bytes([1, 0x1A]) + b"I999100000000000" + bytes([0])          # FullCardNumberAndGeneration
    records = []
    for n, (lat, lon) in enumerate([(45312, 9125), (-45312, -9125), (12345, 54321)]):
        place = (struct.pack(">I", 1_700_000_000 + n * 3600) + bytes([3])
                 + lat.to_bytes(3, "big", signed=True) + lon.to_bytes(3, "big", signed=True))
        rec = (struct.pack(">I", 1_700_000_000 + n * 3600) + card + bytes(19) + place
               + (27072 + n).to_bytes(3, "big"))
        records.append(decode_gnss_ad(rec, with_auth=False))
    place = (struct.pack(">I", 1_700_000_000) + bytes([3]) + (44000).to_bytes(3, "big", signed=True)
             + (8000).to_bytes(3, "big", signed=True))
    daily = decode_place_daily(card + struct.pack(">I", 1_700_000_000) + bytes([1, 0x1A, 0])
                               + (27072).to_bytes(3, "big") + place, with_auth=False)
    assert daily["gnss_place"]["geo"]["latitude_raw"] == 44000
    assert all(r["gnss_place"]["geo"]["latitude_raw"] for r in records)
    data = _minimal(gnss_ad_records=records, places=[daily],
                    border_crossings=[{"position": {"lat": 45.0683333, "lon": 9.0567,
                                                    "lat_raw": 45041}}],
                    workshops=[{"workshop_name": "OFFICINA PROVA",
                                "position": {"latitude": 44.1234567, "longitude": 8.7654321}}])
    data["generations"] = {"Generation 2": {"GNSSAccumulatedDriving": records}}  # shared, as the parser does
    return data


def test_every_coordinate_is_removed_in_its_field_wherever_it_is():
    """QA, ID08: raw coordinates under gnss_ad_records[].gnss_place.geo were left."""
    data = _g2_vu_with_gnss()
    before = dict(_coordinates(data))
    assert any(".gnss_place.geo.latitude_raw" in path for path in before)
    copied = pseudonymise(data)
    left = [(path, value) for path, value in _coordinates(copied)
            if value not in (None, pseudo.REMOVED)]
    assert left == [], left
    for path, value in before.items():
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value:
            assert str(value) not in _dump(copied), path
    assert copied["workshops"][0]["workshop_name"].startswith("Workshop ")


@pytest.mark.parametrize("key", ["tag", "offset", "count", "no_of_records"])
def test_a_long_integer_under_a_layout_key_is_still_checked(key):
    """The Reviewer: tag=439041101 is the VU serial's decimal, not a tag."""
    data = _minimal(vu_info={"serial_number": "1A2B3C4D05230107"},
                    raw_index={key: 439041101, "length": 4096})
    with pytest.raises(PseudonymisationError, match=rf"\$\.raw_index\.{key}"):
        pseudonymise(data)


def test_a_position_with_two_decimals_is_removed_as_a_number_of_its_own():
    data = _minimal(places=[{"gnss_place": {"geo": {"latitude_deg": 45.0683333,
                                                    "longitude_deg": 9.0567}}}],
                    events=[{"note": "near 45.07, 9.06 (9,06); 19.06 km, v9.061, 45.0"}])
    note = pseudonymise(data)["events"][0]["note"]
    assert note == "near —, — (—); 19.06 km, v9.061, 45.0", note
