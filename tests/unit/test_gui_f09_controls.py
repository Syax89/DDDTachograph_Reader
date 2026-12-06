"""F09 in the window and the exports: a control card's Controls Performed.

After #101 the window named the section "Controller Activity Data" (English
in every language), its five "Controlled ..." columns were not translated, a
control card's application identification was called the *driver card* one
when the file's bytes were not at hand, the exports wrote the card type and
the nations as codes ("1", "I") where the window shows "Driver card" and
"Italy", and in the PDF a date and time broke in two in one column and not
in the next.

Synthetic data only: made-up card numbers and plates.
"""
import os
import re
import zlib
from pathlib import Path

import pytest

from app import i18n
from app.engine import TachoParser
from app.gui_base import fmt_val
from core.utils.report_format import records_to_table
from tests.unit.test_card_ef_050a_050c import (
    T0,
    _app_identification,
    _control_record,
    _controller_ef,
    _stap,
)

NEW_TEXTS = ["Controls Performed", "Controlled Card Type", "Controlled Card Nation",
             "Controlled Card Number", "Controlled Vehicle Nation", "Controlled Vehicle Plate",
             "Workshop Card Application Identification",
             "Control Card Application Identification",
             "Company Card Application Identification", "Application Identification",
             "Application Identification V2"]

COLUMNS_IT = ["Tipo di carta controllata", "Nazione carta controllata",
              "Numero carta controllata", "Nazione del veicolo controllato",
              "Targa del veicolo controllato"]


def _control_card(card_type=3):
    return (_stap(0x0501, 0x00, _app_identification(card_type))
            + _stap(0x050C, 0x00, _controller_ef(
                [_control_record(T0), _control_record(T0 + 86400, "ZZ00000000000002",
                                                      "ZZ902ZZ")])))


@pytest.fixture
def control_card(tmp_path):
    path = tmp_path / "carta_controllo_sintetica.ddd"
    path.write_bytes(_control_card())
    return path


# ── the names ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("card_type, title", [
    (1, "Driver Card Application Identification"),
    (2, "Workshop Card Application Identification"),
    (3, "Control Card Application Identification"),
    (4, "Company Card Application Identification"),
    (None, "Application Identification"),
])
def test_the_application_identification_is_named_by_the_card(card_type, title):
    from app.gui_base import card_section_title
    data = {"card_application": {"type": card_type}} if card_type else {}
    for name in ("DriverCardApplicationIdentification", "EF 0x0501"):
        assert card_section_title(name, data) == title


def test_the_controls_are_named_as_their_export_section():
    from app.gui_base import card_section_title
    from core.utils.report_format import EXPORT_SECTIONS
    assert ("controller_activities", "Controls Performed") in EXPORT_SECTIONS
    control = {"card_application": {"type": 3}}
    assert card_section_title("ControllerActivityData", control) == "Controls Performed"
    assert card_section_title("EF 0x050C", control) == "Controls Performed"
    # On another card 050Ch is not decoded as controls: its name stays.
    assert card_section_title("EF 0x050C", {"card_application": {"type": 1}}) is None
    assert card_section_title("EF 0x0504", control) is None


def test_the_version_2_identification_is_a_driver_card_s_only_on_a_driver_card():
    from app.gui_base import card_section_title
    name = "DriverCardApplicationIdentificationV2"
    assert card_section_title(name, {"card_application": {"type": 1}}) == \
        "Driver Card Application Identification V 2"
    assert card_section_title(name, {"card_application": {"type": 2}}) == \
        "Application Identification V2"


def test_every_catalog_translates_the_new_names():
    try:
        for code in i18n.LANGUAGES:
            if code == i18n.DEFAULT_LANGUAGE:
                continue
            i18n.install(code)
            for text in NEW_TEXTS:
                assert i18n._(text) != text, (code, text)
    finally:
        i18n.install("en")


# ── the window ───────────────────────────────────────────────────────────────


@pytest.fixture
def explorer(monkeypatch):
    pytest.importorskip("tkinter")
    if not os.environ.get("DISPLAY"):
        pytest.skip("needs a display")
    from tests.unit.test_empty_state import close, new_explorer
    app = new_explorer(monkeypatch)
    i18n.install("it")
    try:
        yield app
    finally:
        close(app)
        i18n.install("en")


def _nodes(tree, parent=""):
    for iid in tree.get_children(parent):
        yield iid
        yield from _nodes(tree, iid)


def _texts(app):
    return [app.tree.item(iid, "text") for iid in _nodes(app.tree)]


def _show(app, text):
    node = next(iid for iid in _nodes(app.tree) if app.tree.item(iid, "text") == text)
    app.tree.selection_set(node)
    app._on_tree_select_impl(None)
    app.update()
    return list(app.table._cols)


@pytest.mark.parametrize("with_bytes", [True, False], ids=["structure", "generations"])
def test_a_control_card_shows_controls_performed_in_italian(explorer, control_card, with_bytes):
    data = TachoParser(str(control_card)).parse()
    if not with_bytes:
        control_card.unlink()               # the file's bytes are gone: generation groups
    explorer._parse_done(data, str(control_card))
    explorer.update()
    texts = _texts(explorer)
    assert "Controlli effettuati" in texts
    assert "Identificazione applicazione carta di controllo" in texts
    assert not any("conducente" in text or "Controller" in text for text in texts), texts
    columns = _show(explorer, "Controlli effettuati")
    for column in COLUMNS_IT:
        assert column in columns, columns


# ── the exports ──────────────────────────────────────────────────────────────

RECORD = {"control_type": 192, "control_type_label": "Card downloaded, VU downloaded",
          "timestamp": "2023-11-14T22:13:20+00:00", "controlled_card_type": 1,
          "controlled_card_nation": "I", "controlled_card_number": "ZZ00000000000001",
          "controlled_vehicle_nation": "I", "controlled_vehicle_plate": "ZZ999ZZ"}


def test_the_exports_name_the_card_type_and_the_nations_as_the_window():
    headers, rows = records_to_table([RECORD])
    row = dict(zip(headers, rows[0], strict=True))
    assert row["Controlled Card Type"] == "Driver card"
    assert row["Controlled Card Nation"] == "Italy"
    assert row["Controlled Vehicle Nation"] == "Italy"
    assert row["Control Type"] == "192"           # the code keeps its own column


@pytest.mark.parametrize("key, value", [
    ("controlled_card_type", 1), ("controlled_card_type", 3), ("card_type", 0),
    ("card_type", 2), ("equipment_type", 6), ("controlled_card_nation", "I"),
    ("controlled_vehicle_nation", "D"), ("card_nation", "F"),
    ("licence_issuing_nation", "E"),
])
def test_the_window_and_the_exports_decode_alike(key, value):
    headers, rows = records_to_table([{key: value}])
    assert rows[0][0] == fmt_val(value, key) != str(value)


def test_the_csv_of_a_control_card(control_card, tmp_path):
    from app.export import ExportManager
    out = tmp_path / "controls.csv"
    ExportManager.export_to_csv(TachoParser(str(control_card)).parse(), str(out))
    text = out.read_text(encoding="utf-8-sig")
    section = text.split("=== CONTROLS PERFORMED ===", 1)[1].split("\n\n", 1)[0]
    assert ";192;Driver card;Italy;ZZ00000000000001;Italy;ZZ999ZZ;" in section, section


def _pdf_strings(raw):
    """The text drawn on the PDF's pages, one string per drawing operation."""
    import base64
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
    return [s.decode("latin-1") for s in re.findall(rb"\((.*?)\) Tj", text)]


def test_the_pdf_keeps_a_date_and_time_and_a_card_number_on_one_line(control_card, tmp_path):
    from app.export import ExportManager
    out = tmp_path / "controls.pdf"
    ExportManager.export_to_pdf(TachoParser(str(control_card)).parse(), str(out))
    strings = _pdf_strings(Path(out).read_bytes())
    assert "ZZ00000000000001" in strings
    for when in ("2023-11-14 22:13Z", "2023-10-17 22:13Z"):
        assert when in strings, [s for s in strings if s.startswith("2023")]
    assert "Driver card" in strings and "Italy" in strings
