"""GUI-NOTICE-LANG: the two card-form notes follow the language chosen at startup.

``CARD_ENVELOPE_NOTICE`` and ``CARD_HEADER_NOTICE`` used to be passed through
``_()`` when ``app/gui_text.py`` was imported, which happens before
``TachoExplorer.__init__`` calls ``install(saved_language())``. The catalogs
translate both, yet the notes always came out in English inside an otherwise
translated window. They are now translated where the bullet is built.
"""
import app.gui_text as gui_text
import app.i18n as i18n

ENVELOPE = {"metadata": {"envelope": {"trep": 6}, "is_vu": False}}
HEADER = {"metadata": {"header_form": {"first_record": "0x1234"}, "is_vu": False},
          "ef_signature_verification": {"total": 9, "failed": 0, "skipped": 0}}


def test_the_notes_are_english_by_default():
    assert gui_text._envelope_notice(ENVELOPE) == (
        "• " + gui_text.CARD_ENVELOPE_NOTICE)
    assert gui_text._header_notice(HEADER).startswith(
        "• File header differs from a standard download")


def test_the_notes_follow_a_language_installed_after_import():
    """The module is already imported (English); the language comes later."""
    assert i18n.install("it") == "it"

    envelope = gui_text._envelope_notice(ENVELOPE)
    header = gui_text._header_notice(HEADER)

    expected = i18n._(gui_text.CARD_ENVELOPE_NOTICE)
    assert expected != gui_text.CARD_ENVELOPE_NOTICE, "the catalog translates it"
    assert envelope == "• " + expected
    assert "Card image downloaded" not in envelope
    assert "File header differs" not in header
    assert "0x1234" in header


def test_the_italian_envelope_note_has_no_repeated_sentence():
    """The Italian catalog repeated "Alcuni altri programmi …" twice."""
    assert i18n.install("it") == "it"
    text = i18n._(gui_text.CARD_ENVELOPE_NOTICE)
    assert text.count("Alcuni altri programmi") == 1
