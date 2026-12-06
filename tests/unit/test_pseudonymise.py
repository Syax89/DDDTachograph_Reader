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

SOURCE = "/home/fleet/flotta-rossi/ROSSI_MARIO_I100000000000000.ddd"

# The original values, as the synthetic file holds them.
DRIVER_CARD = "I100000000000000"        # 14 + replacement index + renewal index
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
        "metadata": {"filename": "ROSSI_MARIO_I100000000000000.ddd", "is_vu": True,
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
                    "note": "first seen on ab 123 cd, card i10000000000000 (no indexes)"},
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
