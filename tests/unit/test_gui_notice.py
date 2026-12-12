"""P-2/P-2b: no legal-notice bar; the two notice windows and their texts.

* P-2b: there is no bar under the toolbar any more, with or without a file —
  the notice is the small note under computed judgments
  (``test_gui_analysis_note.py``).
* The note's link opens one window: P2-5b, then the introduction, the 14
  points N1–N14 and the border crossings of art. 34(7) Reg. 165/2014.
* Help › Legal notice opens the Legal notice window: the three paragraphs
  approved in ``testi-avviso-legale.md`` §1.2, and the same link.
* The texts are the ones agreed with DDD Normativa (testi-gui-P2-P5.md,
  testi-avviso-legale.md), in English and in Italian.
"""
import os
import time
from pathlib import Path

import pytest

pytest.importorskip("tkinter")

import app.gui as gui  # noqa: E402
import app.gui_regulation as reg  # noqa: E402
import app.i18n as i18n  # noqa: E402
from app.gui_notice import (  # noqa: E402
    ACTIVATE_KEYS,
    LegalNoticeWindow,
    NotAssessedWindow,
    legal_notice_label,
    legal_notice_paragraphs,
    link_text,
    not_assessed_items,
    not_official_paragraph,
)
from tests.unit.test_gui_summary_default import close, new_explorer  # noqa: E402

MOCK = Path(__file__).resolve().parents[2] / "tests" / "mock_data" / "mock_g2_card.ddd"

P5_11 = "Indicative only; not a legal determination."
P2_3 = "What is not assessed ›"
P2_5B = ("This program is not official control software, and what it shows has no "
         "legal value. The original .ddd download is the reference.")
#: testi-avviso-legale.md §1.2, approved by the Revisore.
NOTICE = (
    "DDD Tachograph Reader is open-source software. It is not official control "
    "software, and what it shows has no legal value: it shows what the program "
    "decoded from the file. The original .ddd download is the reference.",
    "Where the program judges the data, its result is indicative and is not a "
    "legal determination. Some provisions are not assessed, and unrecorded "
    "periods can make a result indeterminate (“To be checked”).",
    "For legal questions, see the official texts on EUR-Lex: Regulation (EC) "
    "No 561/2006 and Regulation (EU) No 165/2014.",
    # B06 §2.4 (testi-avviso-scarico-B06.md), agreed with DDD Normativa.
    "Download limits: data must be downloaded from a driver card within 28 days "
    "and from a vehicle unit within 90 days, counting only days with a recorded "
    "activity (Regulation (EU) No 581/2010, art. 1 and recital 3). At a roadside "
    "check a driver must be able to show the card and the records of the current "
    "day and the preceding 56 days (Regulation (EU) No 165/2014, art. 36, as "
    "amended by Regulation (EU) 2020/1054, from 31 December 2024).",
)

#: The Italian agreed with DDD Normativa, word for word.
IT = {
    P5_11: "Risultato indicativo, non un accertamento legale.",
    P2_5B: ("Questo programma non è un software di controllo ufficiale e quanto mostra "
            "non ha valore legale. Il riferimento è lo scarico .ddd originale."),
    NOTICE[0]: ("DDD Tachograph Reader è un software open source. Non è un software di "
                "controllo ufficiale e quanto mostra non ha valore legale: mostra ciò che "
                "il programma ha decodificato dal file. Il riferimento è lo scarico .ddd "
                "originale."),
    NOTICE[1]: ("Dove il programma giudica i dati, il risultato è indicativo e non è un "
                "accertamento legale. Alcune norme non sono valutate e i periodi non "
                "registrati possono rendere un risultato indeterminato («Da verificare»)."),
    NOTICE[2]: ("Per questioni legali, vedi i testi ufficiali su EUR-Lex: Reg. (CE) "
                "561/2006 e Reg. (UE) 165/2014."),
    "What is not assessed ›": "Cosa non viene valutato ›",
    "What this analysis does not assess": "Cosa questa analisi non valuta",
    "Two drivers (crew mode).": "Due conducenti (multipresenza).",
    "Severity and penalties.": "Gravità e sanzioni.",
    ("Infringements are not classified by seriousness and no penalty is "
     "indicated."): ("Le infrazioni non sono classificate per gravità e non è "
                     "indicata alcuna sanzione."),
}


@pytest.fixture(autouse=True)
def english_afterwards():
    yield
    i18n.install(i18n.DEFAULT_LANGUAGE)


@pytest.fixture
def explorer(monkeypatch):
    if not os.environ.get("DISPLAY"):
        pytest.skip("needs a display")
    app = new_explorer(monkeypatch)
    app.geometry("1200x800")
    app.update()
    try:
        yield app
    finally:
        for cls in (NotAssessedWindow, LegalNoticeWindow):
            window = cls._open_window
            if window is not None:
                try:
                    window.destroy()
                except gui.tk.TclError:
                    pass
                cls._open_window = None
        close(app)


def _focus(app, widget):
    app.focus_force()
    widget.focus_set()
    app.update()


# ── the texts ─────────────────────────────────────────────────────────────

def test_the_texts_are_the_agreed_ones():
    assert reg.notice() == P5_11
    assert link_text() == P2_3
    assert not_official_paragraph() == P2_5B
    assert legal_notice_paragraphs() == NOTICE
    assert legal_notice_label() == "Legal notice"
    items = not_assessed_items()
    assert len(items) == 16                  # N1–N14, the country after a border and the card-out gaps
    assert [title for title, _sentence in items].index("Country after a border crossing.") == 6
    assert items[0][0] == "Two drivers (crew mode)."
    assert items[-1] == ("Severity and penalties.",
                         "Infringements are not classified by seriousness and no "
                         "penalty is indicated.")
    assert all(title.endswith(".") and sentence.endswith(".") for title, sentence in items)


def test_the_italian_is_the_agreed_one():
    assert i18n.install("it") == "it"
    for english, italian in IT.items():
        assert i18n._(english) == italian
    assert legal_notice_label() == "Avviso legale"


def test_every_language_translates_the_notice():
    """No catalog leaves the notice in English (the text has legal weight)."""
    for code in i18n.LANGUAGES:
        if code == i18n.DEFAULT_LANGUAGE:
            continue
        i18n.install(code)
        for english, shown in ((P5_11, reg.notice()), (P2_3, link_text()),
                               (P2_5B, not_official_paragraph()),
                               ("Legal notice", legal_notice_label()),
                               *zip(NOTICE, legal_notice_paragraphs(), strict=True)):
            assert shown != english, (code, english)
        # The regulations keep their numbers in every language.
        assert all(number in legal_notice_paragraphs()[2]
                   for number in ("561/2006", "165/2014")), code
        assert all(i18n._(title) != title for title in (
            "Two drivers (crew mode).", "Week and time zone.")), code


# ── no bar ────────────────────────────────────────────────────────────────

def test_there_is_no_bar_under_the_toolbar(explorer):
    """Toolbar, status bar and the two panes: nothing else, with or without a file."""
    def slaves():
        return [w.winfo_class() for w in explorer.pack_slaves()]
    assert explorer.__dict__.get("notice_bar") is None
    assert slaves() == ["TFrame", "TFrame", "TPanedwindow"]
    if not MOCK.is_file():
        pytest.skip("mock_g2_card.ddd is not generated")
    from app.engine import TachoParser
    explorer._parse_done(TachoParser(str(MOCK)).parse(), str(MOCK))
    end = time.monotonic() + 5
    while time.monotonic() < end and (explorer._rendering or not explorer.tree.get_children("")):
        explorer.update()
        time.sleep(0.01)
    assert slaves() == ["TFrame", "TFrame", "TPanedwindow"]


# ── the window ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("sequence", ACTIVATE_KEYS + ("<Button-1>",))
def test_the_link_opens_one_window(explorer, sequence):
    from app.gui_notice import AnalysisNote
    note = AnalysisNote(explorer, P5_11, explorer._show_not_assessed)
    note.pack()
    link = note.link
    _focus(explorer, link)
    link.event_generate(sequence)
    explorer.update()
    window = NotAssessedWindow._open_window
    assert window is not None and window.winfo_exists()
    assert window.title() == "What this analysis does not assess"
    _focus(explorer, link)                        # again: the same window
    link.event_generate(sequence)
    explorer.update()
    assert NotAssessedWindow._open_window is window
    assert len([w for w in explorer.winfo_children()
                if isinstance(w, NotAssessedWindow)]) == 1


def test_the_window_starts_with_p2_5b_then_the_16_points(explorer):
    explorer._show_not_assessed()
    explorer.update()
    window = NotAssessedWindow._open_window
    text = window.list.get("1.0", "end")
    # B06: a general opening, then the 561 sentence, the 16 points and the
    # download intervals last.
    assert text.startswith("\n".join((P2_5B,
                                       "The program does not assess the points below.",
                                       "The program checks the driving and rest limits of "
                                       "Regulation (EC) No 561/2006")))
    assert window.list.yview()[0] == 0.0                     # opens at its top
    titles = window.list.tag_ranges("title")
    assert len(titles) == 2 * (16 + 1)
    for title, sentence in not_assessed_items():
        assert f"{title} {sentence}" in text
    assert str(window.list.cget("state")) == "disabled"


def test_escape_and_close_shut_the_window(explorer):
    explorer._show_not_assessed()
    explorer.update()
    window = NotAssessedWindow._open_window
    assert window.focus_get() is window.close_button
    window.event_generate("<Escape>")
    explorer.update()
    assert NotAssessedWindow._open_window is None
    explorer._show_not_assessed()
    explorer.update()
    NotAssessedWindow._open_window.close_button.invoke()
    explorer.update()
    assert NotAssessedWindow._open_window is None


# ── Help › Legal notice ───────────────────────────────────────────────────

def test_the_legal_notice_window_has_the_approved_text(explorer):
    explorer._show_legal_notice()
    explorer.update()
    window = LegalNoticeWindow._open_window
    assert window is not None and window.title() == "Legal notice"
    assert window.text.get("1.0", "end-1c") == "\n".join(NOTICE)
    assert str(window.text.cget("state")) == "disabled"
    assert window.focus_get() is window.close_button
    explorer._show_legal_notice()                    # again: the same window
    explorer.update()
    assert LegalNoticeWindow._open_window is window


@pytest.mark.parametrize("sequence", ACTIVATE_KEYS + ("<Button-1>",))
def test_the_legal_notice_links_to_what_is_not_assessed(explorer, sequence):
    explorer._show_legal_notice()
    explorer.update()
    link = LegalNoticeWindow._open_window.link
    assert link.cget("text") == P2_3
    assert int(link.cget("takefocus")) == 1
    _focus(LegalNoticeWindow._open_window, link)
    link.event_generate(sequence)
    explorer.update()
    window = NotAssessedWindow._open_window
    assert window is not None and window.winfo_exists()


# ── EUR-Lex wording required by DDD Normativa (verifica-normativa-P2.md) ──

N6 = ("Access to a sleeper cabin, bunk or couchette, and the conditions for a "
      "regular weekly rest on board, are not recorded. Rests around a recorded "
      "crossing are assessed both with and without the interruptions allowed "
      "(at most two, 1 h in total).")

#: The three places of rest of art. 9(1), first subparagraph, as each
#: language's official text names them.
N6_OFFICIAL = {
    "fr": "L'accès à une cabine couchette ou à une couchette,",
    "ro": "Accesul la o cabină de dormit sau la o cușetă",
    "fi": "Pääsyä lepohyttiin, vuoteeseen tai makuusijaan",
    "et": "Juurdepääsu magamiskajutile või -kupeele või magamis- või lamamisasemele",
    "lv": "Piekļuve guļamvagonam, guļasvietai vai kušetei",
    "lt": "Prieiga prie miegamosios kajutės (kupė), gulto ar lovos",
    "mt": "L-aċċess għal kabina tal-irqad, sodda jew couchette,",
    "ga": "ar chábán codlata, ar bhunc nó ar leaba shuíocháin,",
}

#: The title of N8 (art. 12) uses the verb of art. 12 in each language.
N8_TITLE = {
    "fr": "Dérogations exceptionnelles.",
    "es": "Excepciones (artículo 12).",
    "ro": "Derogări excepționale.",
    "fi": "Poikkeaminen poikkeuksellisissa olosuhteissa.",
}


@pytest.mark.parametrize("code", sorted(N6_OFFICIAL))
def test_n6_names_the_places_of_rest_as_article_9(code):
    i18n.install(code)
    assert N6_OFFICIAL[code] in i18n._(N6)


@pytest.mark.parametrize("code", sorted(N8_TITLE))
def test_n8_title_uses_the_wording_of_article_12(code):
    i18n.install(code)
    assert i18n._("Exceptional departures.") == N8_TITLE[code]


# ── N14: the week's time zone (F05, #100) ─────────────────────────────────

N14_IT = ("Le settimane vanno dal lunedì alle 00:00 alla domenica alle 24:00 nel fuso "
          "scelto per l'analisi (UTC, l'ora registrata dal tachigrafo, se non cambiato). "
          "Il Regolamento non indica un fuso e il programma non sa quale usi un "
          "controllo: i risultati vicini all'inizio o alla fine di una settimana "
          "possono cambiare. I calcoli interni del tachigrafo usano settimane UTC "
          "(allegato IC del Reg. (UE) 2016/799).")


def _n14():
    """N14's sentence in the installed language (the item titled "Week and time zone.")."""
    items = not_assessed_items()
    return items[-2][1] if i18n._("Week and time zone.") == items[-2][0] else None


def test_n14_says_what_the_core_says():
    """The window and the analysis's own list name the same rule: the zone is a choice."""
    from core.analysis.regulation_561 import NOT_MODELLED
    i18n.install("en")
    core = [entry for entry in NOT_MODELLED if entry.startswith("Art. 4(i) week: ")]
    assert len(core) == 1
    expected = core[0][len("Art. 4(i) week: "):]
    assert _n14() == expected[0].upper() + expected[1:]


def test_n14_in_italian_is_the_agreed_one():
    assert i18n.install("it") == "it"
    assert _n14() == N14_IT


def test_n14_is_translated_in_every_catalog():
    for code in i18n.LANGUAGES:
        if code == i18n.DEFAULT_LANGUAGE:
            continue
        i18n.install(code)
        shown = _n14()
        assert shown and "UTC" in shown and "00:00" in shown, code
        i18n.install("en")
        english = _n14()
        i18n.install(code)
        assert shown != english, code
