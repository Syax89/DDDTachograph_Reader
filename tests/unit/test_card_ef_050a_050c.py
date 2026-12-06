"""Card EF identifiers 050Ah and 050Ch (F09).

Annex IC (Implementing Regulation (EU) 2016/799), 4.3 and 4.4: on a workshop
card EF Calibration is FID 050Ah (WorkshopCardCalibrationData) and on a
control card EF Controller_Activity_Data is FID 050Ch
(ControlCardControlActivityData). The registry used to decode 050Ch as
calibration data and had no card decoder for 050Ah.

Synthetic data only: made-up VINs, plates, card numbers and dates.
"""
import struct

import pytest

from app.engine import TachoParser
from core.decoders.card_ef import (parse_controller_activity_data,
                                   parse_workshop_card_calibration)
from core.registry.registry import DecoderRegistry

T0 = 1_700_000_000          # 14/11/2023


def _stap(tag, dtype, value):
    return struct.pack(">HBH", tag, dtype, len(value)) + value


def _text(value, size):
    return value.encode("ascii").ljust(size, b" ")


def _serial(number):
    # ExtendedSerialNumber: serialNumber (4), monthYear BCD (2), type (1), manufacturer (1)
    return struct.pack(">I", number) + bytes([0x05, 0x23, 0x06, 0xA1])


def _calibration_g1(new_time, vin="ZZZTESTVIN0000001"):
    record = (bytes([0x02]) + _text(vin, 17)                      # purpose, VIN
              + bytes([0x1A, 0x01]) + _text("ZZ999ZZ", 13)        # nation, codepage, number
              + struct.pack(">HHH", 8000, 8000, 3200)             # w, k, l
              + _text("315/80 R22.5", 15) + bytes([90])           # tyre size, speed
              + (1000).to_bytes(3, "big") + (1200).to_bytes(3, "big")
              + struct.pack(">III", new_time - 3600, new_time, new_time + 2 * 365 * 86400)
              + _text("PARTNUMBER-0001", 16) + _serial(11) + _serial(22))
    assert len(record) == 105
    return record


def _calibration_g2(new_time, vin="ZZZTESTVIN0000001"):
    seals = bytes([1]) + bytes([0x06]) + bytes(range(1, 9)) + bytes(36)
    record = (_calibration_g1(new_time, vin) + _serial(33) + _serial(44)
              + bytes([0x01]) + seals)
    assert len(record) == 168
    return record


def _workshop_calibration_ef(generation, records, slots=3):
    size = 105 if generation == 1 else 168
    body = b"".join(records).ljust(slots * size, b"\x00")
    header = (struct.pack(">HB", len(records), 0) if generation == 1
              else struct.pack(">HH", len(records), 0))
    return header + body


def _control_record(when, card="ZZ00000000000001", plate="ZZ999ZZ"):
    record = (bytes([0xC0]) + struct.pack(">I", when)
              + bytes([0x01, 0x1A]) + _text(card, 16)
              + bytes([0x1A, 0x01]) + _text(plate, 13)
              + struct.pack(">II", when - 28 * 86400, when))
    assert len(record) == 46
    return record


def _controller_ef(records, slots=4):
    return struct.pack(">H", len(records) - 1) + b"".join(records).ljust(slots * 46, b"\x00")


def _app_identification(card_type):
    return bytes([card_type, 0x01, 0x00]) + bytes(7)


def _parse(tmp_path, data):
    path = tmp_path / "card.ddd"
    path.write_bytes(data)
    DecoderRegistry.reset_instance()
    return TachoParser(str(path)).parse()


# ── the registry ─────────────────────────────────────────────────────────────

def test_the_registry_names_050a_and_050c_as_the_annex_does():
    registry = DecoderRegistry()
    calibration = registry.get_decoder(0x050A, generation="G1", is_vu=False, dtype=0x00)
    controller = registry.get_decoder(0x050C, generation="G1", is_vu=False, dtype=0x00)
    assert calibration.name == "Calibration"
    assert calibration.decoder_fn is parse_workshop_card_calibration
    assert controller.name == "ControllerActivityData"
    assert controller.decoder_fn is parse_controller_activity_data
    # 050Ch is no calibration data anywhere
    for is_vu in (True, False, None):
        decoder = registry.get_decoder(0x050C, is_vu=is_vu)
        assert decoder is None or decoder.decoder_fn is not None and "Calibration" not in decoder.name
    # the vehicle-unit 050Ah record keeps its own decoder
    assert registry.get_decoder(0x050A, generation="G2", is_vu=True).name == "VuCardIWRecord"


# ── workshop card: EF Calibration (050Ah) ────────────────────────────────────

@pytest.mark.parametrize("generation", [1, 2])
def test_workshop_calibration_records_follow_the_annex_layout(generation):
    build = _calibration_g1 if generation == 1 else _calibration_g2
    results = {"calibrations": []}
    parse_workshop_card_calibration(
        _workshop_calibration_ef(generation, [build(T0), build(T0 + 86400, "ZZZTESTVIN0000002")]),
        results)
    first, second = results["calibrations"]
    assert first["vin_at_calibration"] == "ZZZTESTVIN0000001"
    assert second["vin_at_calibration"] == "ZZZTESTVIN0000002"
    assert first["plate_at_calibration"] == "ZZ999ZZ"
    assert (first["w_characteristic_constant"], first["k_constant"],
            first["l_tyre_circumference"]) == (8000, 8000, 3200)
    assert first["tyre_size"] == "315/80 R22.5"
    assert first["speed_limit"] == 90
    assert (first["old_odometer"], first["new_odometer"]) == (1000, 1200)
    assert first["new_time"].startswith("2023-11-14")
    assert first["next_calibration_date"].startswith("2025-11-13")
    assert first["vu_part_number"] == "PARTNUMBER-0001"
    assert first["vu_serial_number"] and first["sensor_serial_number"]
    assert first["generation"] == ("G1" if generation == 1 else "G2")
    if generation == 2:
        assert first["sensor_gnss_serial_number"] and first["rcm_serial_number"]
        assert first["vu_ability"] == 1
        assert first["seals"] == [{"equipment_type": 6,
                                   "seal_identifier": "0102030405060708"}]


def test_the_two_copies_of_a_calibration_are_listed_once():
    results = {"calibrations": []}
    parse_workshop_card_calibration(_workshop_calibration_ef(1, [_calibration_g1(T0)]), results)
    parse_workshop_card_calibration(_workshop_calibration_ef(2, [_calibration_g2(T0)]), results)
    assert len(results["calibrations"]) == 1


def test_a_length_that_is_no_calibration_layout_is_not_decoded():
    results = {"calibrations": []}
    parse_workshop_card_calibration(bytes(2 + 105), results)
    parse_workshop_card_calibration(_workshop_calibration_ef(1, [_calibration_g1(T0)])[:-1], results)
    assert results["calibrations"] == []


def test_a_workshop_card_file_lists_its_calibrations(tmp_path):
    data = (_stap(0x0501, 0x00, _app_identification(0x02))
            + _stap(0x050A, 0x00, _workshop_calibration_ef(1, [_calibration_g1(T0)])))
    result = _parse(tmp_path, data)
    assert [c["vin_at_calibration"] for c in result["calibrations"]] == ["ZZZTESTVIN0000001"]
    assert "050A_Calibration" in result["raw_tags"]
    assert not result.get("controller_activities")


# ── control card: EF Controller_Activity_Data (050Ch) ────────────────────────

def test_controller_activity_records_follow_the_annex_layout():
    results = {}
    parse_controller_activity_data(
        _controller_ef([_control_record(T0), _control_record(T0 + 3600, "ZZ00000000000002")]),
        results)
    first, second = results["controller_activities"]
    assert first["timestamp"].startswith("2023-11-14")
    assert first["control_type"] == 0xC0
    assert first["controlled_card_type"] == 1
    assert first["controlled_card_number"] == "ZZ00000000000001"
    assert first["controlled_vehicle_plate"] == "ZZ999ZZ"
    assert first["download_period_begin"].startswith("2023-10-17")
    assert first["download_period_end"] == first["timestamp"]
    assert second["controlled_card_number"] == "ZZ00000000000002"


def test_a_control_card_file_lists_its_controls_and_no_calibration(tmp_path):
    data = (_stap(0x0501, 0x00, _app_identification(0x03))
            + _stap(0x050C, 0x00, _controller_ef([_control_record(T0)]))
            + _stap(0x050C, 0x02, _controller_ef([_control_record(T0)])))
    result = _parse(tmp_path, data)
    assert len(result["controller_activities"]) == 1
    assert result["calibrations"] == []
    assert not result["control_activities"]
    assert "050C_ControllerActivityData" in result["raw_tags"]
    assert not result["metadata"].get("decoder_validation_warnings")


def test_the_controls_performed_are_an_export_section():
    from core.utils.report_format import EXPORT_SECTIONS, SECTION_DESCRIPTIONS
    assert ("controller_activities", "Controls Performed") in EXPORT_SECTIONS
    assert "controller_activities" in SECTION_DESCRIPTIONS


def test_the_file_structure_names_the_workshop_and_company_efs():
    from core.structure.layout import _EF_NAMES
    assert _EF_NAMES[0x0509] == "Card Download"           # workshop card
    assert _EF_NAMES[0x050A] == "Workshop Calibration Data"
    assert _EF_NAMES[0x050C] == "Controller Activity Data"
    assert _EF_NAMES[0x050D] == "Company Activity Data"


# ── vehicle units: the calibration section keeps its name ────────────────────

def _vu_calibration_g1():
    from tests.unit.test_g1_calibration_time_status import _body, _calibration
    return b"\x76\x05" + _body(_calibration(), _calibration()) + bytes(128)


def _vu_calibration_g2():
    from tests.unit import vu_synthetic as S
    from tests.unit.test_g1_calibration_time_status import _calibration
    record = _calibration() + bytes(222 - 167)          # + SealDataVu
    return S.section(0x25, S.record_array(0x0C, 222, [record, record]))


@pytest.mark.parametrize("build, tree_generation", [
    (_vu_calibration_g1, "Generation 1"),
    (_vu_calibration_g2, "Generation 2"),
])
def test_a_vehicle_unit_keeps_its_calibration_data_section(tmp_path, build, tree_generation):
    """050Ah is also the VU record VuCardIWRecord: the VU calibration records
    must stay under "CalibrationData", as before F09."""
    result = _parse(tmp_path, build())
    assert result["metadata"]["is_vu"] is True
    assert result["calibrations"]
    section = result["generations"][tree_generation]
    assert "CalibrationData" in section
    assert section["CalibrationData"] is result["calibrations"] or \
        section["CalibrationData"] == result["calibrations"]
    names = {name for generation in result["generations"].values()
             if isinstance(generation, dict) for name in generation}
    assert not names & {"VuCardIWRecord", "Calibration", "ControllerActivityData"}


def test_a_workshop_card_names_its_calibration_section_by_the_card_ef(tmp_path):
    data = (_stap(0x0501, 0x00, _app_identification(0x02))
            + _stap(0x050A, 0x00, _workshop_calibration_ef(1, [_calibration_g1(T0)])))
    section = _parse(tmp_path, data)["generations"]["Generation 1"]
    assert "Calibration" in section
    assert "VuCardIWRecord" not in section and "CalibrationData" not in section


def test_a_control_card_names_its_controls_section_by_the_card_ef(tmp_path):
    data = (_stap(0x0501, 0x00, _app_identification(0x03))
            + _stap(0x050C, 0x00, _controller_ef([_control_record(T0)])))
    section = _parse(tmp_path, data)["generations"]["Generation 1"]
    assert "ControllerActivityData" in section


# ── the card type decides (typeOfTachographCardId in EF 0501h) ───────────────

CARD_TYPES = {0x01: "driver", 0x02: "workshop", 0x03: "control", 0x04: "company"}


@pytest.mark.parametrize("card_type", sorted(CARD_TYPES))
def test_050a_is_calibration_only_on_a_workshop_card(tmp_path, card_type):
    data = (_stap(0x0501, 0x00, _app_identification(card_type))
            + _stap(0x050A, 0x00, _workshop_calibration_ef(1, [_calibration_g1(T0)])))
    result = _parse(tmp_path, data)
    sections = {name for generation in result["generations"].values()
                if isinstance(generation, dict) for name in generation}
    if card_type == 0x02:
        assert len(result["calibrations"]) == 1
        assert "Calibration" in sections
    else:
        # as on master: the bytes stay a raw element, no new section
        assert result["calibrations"] == []
        assert "Calibration" not in sections
        assert any(key.startswith("050A") for key in result["raw_tags"])
    assert not result.get("controller_activities")


@pytest.mark.parametrize("card_type", sorted(CARD_TYPES))
def test_050c_is_controller_activity_only_on_a_control_card(tmp_path, card_type):
    data = (_stap(0x0501, 0x00, _app_identification(card_type))
            + _stap(0x050C, 0x00, _controller_ef([_control_record(T0)])))
    result = _parse(tmp_path, data)
    sections = {name for generation in result["generations"].values()
                if isinstance(generation, dict) for name in generation}
    if card_type == 0x03:
        assert len(result["controller_activities"]) == 1
        assert "ControllerActivityData" in sections
    else:
        assert not result.get("controller_activities")
        assert "ControllerActivityData" not in sections
        assert any(key.startswith("050C") for key in result["raw_tags"])
    assert result["calibrations"] == []


def test_without_an_application_identification_neither_ef_is_decoded(tmp_path):
    data = (_stap(0x050A, 0x00, _workshop_calibration_ef(1, [_calibration_g1(T0)]))
            + _stap(0x050C, 0x00, _controller_ef([_control_record(T0)])))
    result = _parse(tmp_path, data)
    assert result["calibrations"] == []
    assert not result.get("controller_activities")


@pytest.mark.parametrize("card_type, tag, decoded", [
    (0x02, 0x050A, True), (0x01, 0x050A, False),
    (0x03, 0x050C, True), (0x04, 0x050C, False),
])
def test_file_structure_follows_the_card_type(tmp_path, card_type, tag, decoded):
    from core.structure.layout import build_layout
    value = (_workshop_calibration_ef(1, [_calibration_g1(T0)]) if tag == 0x050A
             else _controller_ef([_control_record(T0)]))
    data = _stap(0x0501, 0x00, _app_identification(card_type)) + _stap(tag, 0x00, value)
    result = _parse(tmp_path, data)
    def walk(units):
        for unit in units:
            yield unit
            yield from walk(unit.children)
    units = [unit for unit in walk(build_layout(data, result)) if unit.tag == f"EF 0x{tag:04X}"]
    assert len(units) == 1
    content = units[0].decoder()
    key = "calibrations" if tag == 0x050A else "controller_activities"
    assert bool(content.get(key)) is decoded


@pytest.mark.parametrize("card_type", sorted(CARD_TYPES))
@pytest.mark.parametrize("tag", [0x050A, 0x050C])
def test_a_cut_050a_or_050c_decodes_nothing_and_is_never_verified(tmp_path, card_type, tag):
    """A file that ends inside 050Ah/050Ch (#55): the record is reported cut,
    and nothing of it is decoded on any card type (neither EF has a
    fixed-record layout for a cut, and the card-type rule applies as well)."""
    value = (_workshop_calibration_ef(1, [_calibration_g1(T0), _calibration_g1(T0 + 86400)])
             if tag == 0x050A
             else _controller_ef([_control_record(T0), _control_record(T0 + 3600)]))
    data = (_stap(0x0501, 0x00, _app_identification(card_type))
            + _stap(tag, 0x00, value))[:-20]
    result = _parse(tmp_path, data)
    assert result["metadata"]["truncated_record"]["tag"] == f"0x{tag:04X}"
    assert result["calibrations"] == []
    assert not result.get("controller_activities")
    assert not result["metadata"]["integrity_check"].startswith("Verified")
