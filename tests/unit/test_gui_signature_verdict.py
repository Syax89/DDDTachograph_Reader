"""P-1: one signature verdict, with the same words everywhere.

* The verdict is one of four categories, built from the same kinds of problem
  as the integrity window's plain sentences: a mismatch, data incomplete,
  not all signatures checked, signatures verified. The most serious wins.
* The top label, File Info, the overview and the PDF show the same words; the
  fixed scope note follows the verdict in File Info, the overview, the
  signature sections and the PDF (P-2b).
* The words (EN and IT) and the note are the ones agreed with DDD Normativa.
"""
import os
from pathlib import Path

import pytest

import app.i18n as i18n
from app.integrity_findings import (
    CATEGORY_INCOMPLETE,
    CATEGORY_LABELS,
    CATEGORY_MISMATCH,
    CATEGORY_UNCHECKED,
    CATEGORY_VERIFIED,
    KIND_INCOMPLETE,
    KIND_MISMATCH,
    KIND_UNCHECKED,
    SCOPE_NOTE,
    category_label,
    integrity_findings,
    signature_category,
)
from core.utils.report_format import VERDICT_VERIFIED, integrity_verdict

MOCK_DIR = Path(__file__).resolve().parents[2] / "tests" / "mock_data"

#: The wording agreed with DDD Normativa (proposta-etichette.md, 5/12).
AGREED_EN = {
    CATEGORY_MISMATCH: "Signature mismatch",
    CATEGORY_INCOMPLETE: "Data incomplete",
    CATEGORY_UNCHECKED: "Not all signatures checked",
    CATEGORY_VERIFIED: "Signatures verified",
}
AGREED_IT = {
    CATEGORY_MISMATCH: "Firma non corrispondente",
    CATEGORY_INCOMPLETE: "Dati incompleti",
    CATEGORY_UNCHECKED: "Firme non tutte controllate",
    CATEGORY_VERIFIED: "Firme verificate",
}
NOTE_EN = ("Technical check, not an official verification; certificate "
           "revocation checked only against the list built into this version.")
NOTE_IT = ("Controllo tecnico, non verifica ufficiale; revoca dei certificati "
           "controllata solo in base all'elenco incorporato in questa versione.")


@pytest.fixture(autouse=True)
def english_afterwards():
    yield
    i18n.install(i18n.DEFAULT_LANGUAGE)


# ── fixtures: one per situation ───────────────────────────────────────────

def card(integrity="Verified", ef=None, **meta):
    data = {"metadata": dict({"is_vu": False, "integrity_check": integrity}, **meta)}
    if ef is not None:
        data["ef_signature_verification"] = ef
    return data


def vu(sv, integrity="Verified", **meta):
    return {"metadata": dict({"is_vu": True, "integrity_check": integrity}, **meta),
            "signature_verification": sv}


VERIFIED_EF = {"verified": 3, "failed": 0, "skipped": 0, "total": 3,
               "ef_results": [{"tag": "0x0501", "status": "verified"}]}
ANCHORED = {"available": True, "all_treps_valid": True, "msca_to_vu": True,
            "root_anchored": True, "treps": [{"signature_valid": True}]}
FAILED_EF = {"failed": 1, "total": 3,
             "ef_results": [{"tag": "0x0501", "status": "failed"}]}

CASES = {
    "card verified": (card(ef=VERIFIED_EF), CATEGORY_VERIFIED),
    "vu verified": (vu(ANCHORED), CATEGORY_VERIFIED),
    "card mismatch": (card("EF Signature Verification Failed", FAILED_EF),
                      CATEGORY_MISMATCH),
    "vu mismatch": (vu(dict(ANCHORED, all_treps_valid=False,
                            treps=[{"signature_valid": False}])), CATEGORY_MISMATCH),
    "card incomplete": (card(ef=VERIFIED_EF, decoder_failure_count=2),
                        CATEGORY_INCOMPLETE),
    "vu incomplete": (vu(ANCHORED, salvage_recovered=["0x05"]), CATEGORY_INCOMPLETE),
    "card chain unanchored": (card("Missing ERCA root", {}), CATEGORY_UNCHECKED),
    "card ef skipped": (card(ef=dict(VERIFIED_EF, skipped=2)), CATEGORY_UNCHECKED),
    "card ef counter only": (card("Invalid", {"failed": 1}), CATEGORY_UNCHECKED),
    "vu chain unverified": (vu(dict(ANCHORED, msca_to_vu=False, root_anchored=False)),
                            CATEGORY_UNCHECKED),
    "vu key unavailable": (vu({"available": False}, "Incomplete Certificates"),
                           CATEGORY_UNCHECKED),
    # Verdicts that no bullet explained before P-1: the window now says why.
    "vu unsigned bytes": (vu(dict(ANCHORED, unsigned_bytes=12)), CATEGORY_UNCHECKED),
    "vu certificate dates": (vu(dict(ANCHORED, certificate_dates_invalid=True)),
                             CATEGORY_UNCHECKED),
    "vu chain ok, treps not valid": (
        vu({"all_treps_valid": False, "msca_to_vu": True, "root_anchored": True},
           "Partial (VU — chain ok)"), CATEGORY_UNCHECKED),
    # Several kinds at once: the most serious one names the file.
    "mismatch and incomplete": (card("EF Signature Verification Failed", FAILED_EF,
                                     decoder_failure_count=1), CATEGORY_MISMATCH),
    "incomplete and unchecked": (card("Missing ERCA root", {},
                                      decoder_failure_count=1), CATEGORY_INCOMPLETE),
}


# ── the category ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", sorted(CASES))
def test_each_situation_has_its_category(name):
    data, expected = CASES[name]
    assert signature_category(data) == expected


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_category_is_the_most_serious_kind_of_the_window(name):
    """Label and window come from the same kinds: they cannot disagree."""
    data, _expected = CASES[name]
    kinds, warnings, _notices = integrity_findings(data)
    for kind in (KIND_MISMATCH, KIND_INCOMPLETE, KIND_UNCHECKED):
        if kind in kinds:
            assert signature_category(data) == kind
            break
    else:
        assert signature_category(data) == CATEGORY_VERIFIED
        assert not warnings


@pytest.mark.parametrize("name", sorted(CASES))
def test_verified_only_when_the_core_verdict_is_verified(name):
    """Never better than the core verdict, and every other verdict has a bullet
    the window shows (a signature not checked or a mismatch)."""
    data, _expected = CASES[name]
    kinds, warnings, _notices = integrity_findings(data)
    if integrity_verdict(data) != VERDICT_VERIFIED:
        assert signature_category(data) != CATEGORY_VERIFIED
        assert kinds & {KIND_MISMATCH, KIND_UNCHECKED}
        assert warnings


def test_an_unexplained_verdict_gets_a_technical_bullet():
    _kinds, warnings, _notices = integrity_findings(CASES["vu unsigned bytes"][0])
    assert warnings == ["• Signature verdict: bytes outside every signed section"]
    _kinds, warnings, _notices = integrity_findings(CASES["vu certificate dates"][0])
    assert warnings == ["• Signature verdict: a certificate was not valid "
                        "when the download was signed"]


@pytest.mark.parametrize("name", ["mock_g1_card.ddd", "mock_g2_card.ddd",
                                  "mock_g22_card.ddd", "mock_g1_vu.ddd",
                                  "mock_g2_vu.ddd", "mock_g22_vu.ddd"])
def test_the_synthetic_files_agree_with_their_window(name):
    """The synthetic card read "Signature mismatch" at the top while its window
    spoke of missing data and signatures not checked, and no mismatch."""
    path = MOCK_DIR / name
    if not path.is_file():
        pytest.skip(f"{name} is not generated")
    from app.engine import TachoParser
    data = TachoParser(str(path)).parse()
    kinds, _warnings, _notices = integrity_findings(data)
    category = signature_category(data)
    assert category in kinds or (category == CATEGORY_VERIFIED and not kinds)
    if category != CATEGORY_MISMATCH:
        assert KIND_MISMATCH not in kinds


# ── the words ─────────────────────────────────────────────────────────────

def test_the_english_words_are_the_agreed_ones():
    assert CATEGORY_LABELS == AGREED_EN
    assert SCOPE_NOTE == NOTE_EN
    for category, words in AGREED_EN.items():
        assert category_label(category) == words


def test_the_italian_words_are_the_agreed_ones():
    assert i18n.install("it") == "it"
    for category, words in AGREED_IT.items():
        assert category_label(category) == words
    assert i18n._(SCOPE_NOTE) == NOTE_IT


def test_no_label_says_altered_or_tampered():
    """A mismatch can be file corruption: the label stays neutral."""
    for words in AGREED_EN.values():
        assert not {"altered", "tampered", "manipulated", "forged"} & set(
            words.lower().split())


def test_every_language_translates_the_words_and_the_note():
    for code in i18n.LANGUAGES:
        if code == i18n.DEFAULT_LANGUAGE:
            continue
        i18n.install(code)
        texts = [category_label(c) for c in AGREED_EN] + [i18n._(SCOPE_NOTE)]
        assert all(text and text not in AGREED_EN.values() and text != NOTE_EN
                   for text in texts), code
        assert len(set(texts)) == len(texts), code      # four distinct words


# ── the window ────────────────────────────────────────────────────────────

pytest.importorskip("tkinter")

from unittest.mock import Mock  # noqa: E402

import app.gui as gui  # noqa: E402
from app.theme import DANGER, MUTED, WARNING  # noqa: E402

BADGES = {
    CATEGORY_MISMATCH: ("status-error", DANGER),
    CATEGORY_INCOMPLETE: ("status-warning", WARNING),
    CATEGORY_UNCHECKED: ("status-unknown", WARNING),
}


def _badge(data, monkeypatch):
    import app.gui_explorer_status as status
    asked = []
    monkeypatch.setattr(status, "_icon",
                        lambda name, *_a, **_k: asked.append(name) or name)
    app = object.__new__(gui.TachoExplorer)
    app.lbl_status = Mock()
    app.current_file = "file.ddd"
    app.title = Mock()
    app._set_status_text = Mock()
    app._update_status_badge(data)
    text, image = app._set_status_text.call_args.args
    return text, image, app._set_status_text.call_args.kwargs["foreground"], \
        app.title.call_args.args[0]


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_top_label_shows_the_category(name, monkeypatch):
    data, category = CASES[name]
    text, image, colour, title = _badge(data, monkeypatch)
    assert gui.TachoExplorer._integrity_label(None, data) == AGREED_EN[category]
    if category == CATEGORY_VERIFIED:
        # No badge: its absence is the "all good" signal, as before.
        assert (text, image, colour) == ("", None, MUTED)
        assert title == "  ".join(("Tacho Explorer v" + gui.__version__, "file.ddd"))
    else:
        assert text == AGREED_EN[category]
        assert (image, colour) == BADGES[category]


@pytest.fixture
def explorer(monkeypatch):
    if not os.environ.get("DISPLAY"):
        pytest.skip("needs a display")
    from tests.unit.test_gui_summary_default import close, new_explorer
    app = new_explorer(monkeypatch)
    try:
        yield app
    finally:
        close(app)


def _select(app, title):
    from tests.unit.test_gui_accessibility import _find_node
    node = _find_node(app, title)
    assert node is not None, title
    app.tree.selection_set(node)
    app.update()


def _open(app, data):
    from tests.unit.test_gui_summary_default import open_file
    data = dict(data, metadata=dict(data["metadata"], filename="file.ddd"))
    open_file(app, data, path="/data/file.ddd")
    return data


@pytest.mark.parametrize("name", ["card verified", "card mismatch",
                                  "card incomplete", "card chain unanchored"])
def test_file_info_shows_the_same_words_and_the_note(explorer, name):
    data, category = CASES[name]
    data = _open(explorer, data)
    info = explorer._build_file_info(data)
    assert info[gui._("Integrity")] == AGREED_EN[category]
    _select(explorer, gui._("File Info"))
    rows = {row[0]: row[1] for row in explorer.table._all_rows}
    assert rows[gui._("Integrity")] == AGREED_EN[category]
    note = explorer.table.note_lbl
    assert note.winfo_ismapped()
    assert note.cget("text") == NOTE_EN
    # Under the title, above the filter and the table.
    assert explorer.table.title_lbl.winfo_rooty() < note.winfo_rooty() \
        < explorer.table.tv.winfo_rooty()


#: Every view that shows the integrity verdict or the signature results
#: carries the scope note (P-2b, testi-avviso-legale.md §2 row 3).
SCOPED_VIEWS = {
    "card verified": ("File Info", "Summary", "EF Signatures (Card Data Integrity)",
                      "EF Signature Details"),
    "vu verified": ("File Info", "Summary", "Signature Verification",
                    "Section Signatures (TREP)"),
}


@pytest.mark.parametrize("name", sorted(SCOPED_VIEWS))
def test_the_note_goes_with_the_verdict_and_the_signatures(explorer, name):
    _open(explorer, CASES[name][0])
    for title in SCOPED_VIEWS[name]:
        _select(explorer, gui._(title))
        assert explorer.table.note_lbl.winfo_ismapped(), title
        assert explorer.table.note_lbl.cget("text") == NOTE_EN, title


def test_the_ef_verification_is_one_node_with_the_note(explorer):
    """The generation's "Security" item (EF verification) is not drawn again.

    It held the same result as "EF Signatures (Card Data Integrity)" under
    Security & Certificates, as a top-level node with untranslated raw keys.
    """
    from tests.unit.test_gui_regulation_561 import _mock
    from tests.unit.test_gui_summary_default import open_file
    open_file(explorer, _mock("mock_g1_card.ddd"), path="/tmp/esempio_carta.ddd")

    def texts(parent=""):
        for iid in explorer.tree.get_children(parent):
            yield explorer.tree.item(iid, "text")
            yield from texts(iid)

    assert "EF Signature Verification" not in set(texts())
    title = "EF Signatures (Card Data Integrity)"
    _select(explorer, gui._(title))
    assert explorer.table.note_lbl.winfo_ismapped(), title
    assert explorer.table.note_lbl.cget("text") == NOTE_EN, title


@pytest.mark.parametrize(("efv", "shown"), [
    (dict(VERIFIED_EF, summary="3/3 EF signatures verified"), True),
    (VERIFIED_EF, False),          # no summary: no SIGNATURES block, no note
    (None, False),
])
def test_the_driver_section_has_the_note_with_its_signatures_block(explorer, efv, shown):
    data = card(ef=efv)
    data["driver"] = {"surname": "ESEMPIO", "first_names": "MARIO"}
    _open(explorer, data)
    _select(explorer, gui._("Driver / Cardholder"))
    values = [row[1] for row in explorer.table._all_rows]
    assert ("3/3 EF signatures verified" in values) is shown
    assert bool(explorer.table.note_lbl.winfo_ismapped()) is shown
    assert explorer.table.note_lbl.cget("text") == (NOTE_EN if shown else "")


def test_the_note_belongs_to_those_views_only(explorer):
    _open(explorer, CASES["card verified"][0])
    _select(explorer, gui._("File Info"))
    assert explorer.table.note_lbl.winfo_ismapped()
    # The group above the signature sections only lists them: no verdict.
    _select(explorer, gui._("Security & Certificates"))
    assert not explorer.table.note_lbl.winfo_ismapped()
    assert explorer.table.note_lbl.cget("text") == ""
    _select(explorer, gui._("File Info"))
    assert explorer.table.note_lbl.cget("text") == NOTE_EN


def test_the_note_is_read_whole_at_the_minimum_size_in_every_language(explorer):
    """The agreed sentence wraps inside the table: never cut, in any catalog."""
    from tkinter import font as tkfont

    from tests.unit.test_gui_accessibility import MINIMUM_SIZE
    explorer.geometry(MINIMUM_SIZE)
    explorer.update()
    _open(explorer, CASES["card verified"][0])
    _select(explorer, gui._("File Info"))
    note, table = explorer.table.note_lbl, explorer.table
    font = tkfont.Font(font=note.cget("font") or "TkDefaultFont")
    for code in i18n.LANGUAGES:
        i18n.install(code)
        table.set_note(i18n._(SCOPE_NOTE))
        explorer.update()
        wrap = int(str(note.cget("wraplength")))
        assert 0 < wrap <= table.winfo_width(), code
        assert note.winfo_x() + note.winfo_width() <= table.winfo_width(), code
        if font.measure(i18n._(SCOPE_NOTE)) > wrap:
            assert note.winfo_reqheight() >= 2 * font.metrics("linespace"), code


def test_the_note_is_readable():
    from app.theme import SURFACE, TEXT_SECONDARY
    from tests.unit.test_theme_contrast import contrast_ratio
    assert contrast_ratio(TEXT_SECONDARY, SURFACE) >= 4.5
    assert contrast_ratio(TEXT_SECONDARY, "#ffffff") >= 4.5


def test_the_overview_status_row_shows_the_same_words(explorer):
    from tests.unit.test_gui_summary_default import open_file, row_value, summary_rows
    data, category = CASES["card incomplete"]
    open_file(explorer, data, path="/data/file.ddd")
    assert row_value(summary_rows(explorer), gui._("  Status")) == AGREED_EN[category]


# ── the PDF ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["card verified", "card mismatch",
                                  "card incomplete", "card chain unanchored",
                                  "vu unsigned bytes"])
def test_the_pdf_cover_states_the_verdict_and_the_note(tmp_path, name):
    pytest.importorskip("reportlab")
    from tests.unit.test_export_pdf_layout import render
    data, category = CASES[name]
    data = dict(data, metadata=dict(data["metadata"], filename="file.ddd"))
    _path, spy = render(tmp_path, data)
    pairs = spy.pairs()
    assert pairs["Integrity"] == AGREED_EN[category]
    assert pairs["Note"] == NOTE_EN
    # The parser's own text stays, as a technical detail of the appendix.
    assert pairs["Integrity check (technical)"] == data["metadata"]["integrity_check"]


def test_the_pdf_never_reads_better_than_the_window_on_a_broken_container(tmp_path):
    from app.export import _pdf_summary
    data = {"metadata": {"is_vu": False, "integrity_check": "Verified"},
            "ef_signature_verification": "not a dict"}
    rows = dict(_pdf_summary(data))
    assert rows["Integrity"] == AGREED_EN[CATEGORY_UNCHECKED]
    assert rows["Note"] == NOTE_EN


def test_the_verifier_summaries_leave_the_cover_for_the_appendix(tmp_path):
    """The cover states the verdict in one word; the verifiers' own summaries
    (which count a missing signature as failed) follow the parser's integrity
    text in the appendix, word for word."""
    pytest.importorskip("reportlab")
    from app.export import _pdf_summary
    from tests.unit.test_export_pdf_layout import render
    data = card("EF Signature Verification Failed", dict(
        FAILED_EF, summary="All 9 EF signature(s) FAILED"), filename="file.ddd")
    data["signature_verification"] = {"summary": "2/2 TREP verified"}

    labels = [field for field, _value in _pdf_summary(data)]
    at = labels.index("Integrity")
    assert labels[at:at + 5] == ["Integrity", "Note", "Integrity check (technical)",
                                 "Signature verification", "EF card data signatures"]

    _path, spy = render(tmp_path, data)
    cover = [rows for _ncols, rows in spy.tables
             if any("Integrity" in row for row in rows)]
    assert cover, "the cover's File State table is missing"
    cover_cells = {cell for rows in cover for row in rows for cell in row}
    assert "EF card data signatures" not in cover_cells
    assert "Signature verification" not in cover_cells
    pairs = spy.pairs()
    assert pairs["EF card data signatures"] == "All 9 EF signature(s) FAILED"
    assert pairs["Signature verification"] == "2/2 TREP verified"


def test_the_files_no_signature_covers_have_their_own_node(explorer):
    """EF_ICC, EF_IC, EF_Card_Download: listed, never implied by the verdict.

    They were shown only by the duplicate top-level node (raw keys) that is
    gone; the Security group now lists them, with the scope note.
    """
    from tests.unit.test_gui_regulation_561 import _mock
    from tests.unit.test_gui_summary_default import open_file
    data = _mock("mock_g1_card.ddd")
    unsigned = data["ef_signature_verification"]["unsigned_by_specification"]
    assert unsigned, "the G1 mock carries EF_ICC and EF_IC"
    open_file(explorer, data, path="/tmp/esempio_carta.ddd")
    title = "Files Not Signed (by Specification)"
    _select(explorer, gui._(title))
    iid = explorer.tree.selection()[0]
    _label, columns, rows = explorer._payloads[iid][:3]
    assert columns == [gui._("Section"), gui._("Offset"), gui._("Length")]
    assert [row[0] for row in rows] == [entry["file"] for entry in unsigned]
    assert explorer.table.note_lbl.cget("text") == NOTE_EN
