"""P-2: the legal-notice bar (A05) and the "What is not assessed" window.

* The bar is always under the toolbar, with or without a file: P2-1, or P2-2
  while Regulation 561/2006 results are on screen (P-5 switches it).
* Its link is a keyboard control (Tab, Enter, keypad Enter, Space) and opens
  one window with the introduction and the 14 points N1–N14.
* The texts are the ones agreed with DDD Normativa (testi-gui-P2-P5.md), in
  English and in Italian; text and link are readable (WCAG AA).
"""
import os
import time
from pathlib import Path

import pytest

pytest.importorskip("tkinter")

import app.gui as gui  # noqa: E402
import app.i18n as i18n  # noqa: E402
import app.theme as theme  # noqa: E402
from app.gui_notice import (  # noqa: E402
    ACTIVATE_KEYS,
    FOCUS_RING,
    NotAssessedWindow,
    not_assessed_items,
    notice_text,
)
from tests.unit.test_gui_summary_default import close, new_explorer  # noqa: E402
from tests.unit.test_theme_contrast import contrast_ratio  # noqa: E402

MOCK = Path(__file__).resolve().parents[2] / "tests" / "mock_data" / "mock_g2_card.ddd"

P2_1 = ("Not official control software: what is shown here has no legal value. "
        "The original .ddd download is the reference.")
P2_2 = ("Indicative analysis of the recorded tachograph data only; not a legal "
        "determination and not official control software. Some provisions of "
        "Regulation (EC) No 561/2006 are not assessed, and unrecorded periods can "
        "make a result indeterminate.")

#: The Italian agreed with DDD Normativa, word for word.
IT = {
    P2_1: ("Non è un software di controllo ufficiale: quanto mostrato non ha valore "
           "legale. Il riferimento è lo scarico .ddd originale."),
    P2_2: ("Analisi indicativa dei soli dati registrati dal tachigrafo: non è un "
           "accertamento legale né un software di controllo ufficiale. Alcune norme "
           "del Reg. (CE) 561/2006 non sono valutate e i periodi non registrati "
           "possono rendere un risultato indeterminato."),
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
        window = NotAssessedWindow._open_window
        if window is not None:
            try:
                window.destroy()
            except gui.tk.TclError:
                pass
            NotAssessedWindow._open_window = None
        close(app)


def _focus(app, widget):
    app.focus_force()
    widget.focus_set()
    app.update()


def _tab_chain(widget, limit=300):
    chain, current = [], str(widget)
    for _ in range(limit):
        current = str(widget.tk.call("tk_focusNext", current))
        if not current or current == str(widget) or current in chain:
            break
        chain.append(current)
    return chain


# ── the texts ─────────────────────────────────────────────────────────────

def test_the_texts_are_the_agreed_ones():
    assert notice_text(False) == P2_1
    assert notice_text(True) == P2_2
    items = not_assessed_items()
    assert len(items) == 14                                   # N1–N14
    assert items[0][0] == "Two drivers (crew mode)."
    assert items[-1] == ("Severity and penalties.",
                         "Infringements are not classified by seriousness and no "
                         "penalty is indicated.")
    assert all(title.endswith(".") and sentence.endswith(".") for title, sentence in items)


def test_the_italian_is_the_agreed_one():
    assert i18n.install("it") == "it"
    for english, italian in IT.items():
        assert i18n._(english) == italian


def test_every_language_translates_the_bar():
    """No catalog leaves the notice in English (the text has legal weight)."""
    for code in i18n.LANGUAGES:
        if code == i18n.DEFAULT_LANGUAGE:
            continue
        i18n.install(code)
        assert notice_text(False) != P2_1, code
        assert notice_text(True) != P2_2, code
        assert all(i18n._(title) != title for title, _s in [
            ("Two drivers (crew mode).", None), ("Week and time zone.", None)]), code


# ── the bar in the window ─────────────────────────────────────────────────

def test_the_bar_is_under_the_toolbar_with_no_file(explorer):
    bar = explorer.notice_bar
    assert bar.winfo_ismapped()
    assert bar.text.cget("text") == P2_1
    assert bar.winfo_y() > explorer.btn_open.winfo_rooty() - explorer.winfo_rooty()
    assert bar.winfo_y() + bar.winfo_height() <= explorer.tree.winfo_rooty() - explorer.winfo_rooty()


def test_the_bar_stays_with_a_file(explorer):
    if not MOCK.is_file():
        pytest.skip("mock_g2_card.ddd is not generated")
    from app.engine import TachoParser
    explorer._parse_done(TachoParser(str(MOCK)).parse(), str(MOCK))
    end = time.monotonic() + 5
    while time.monotonic() < end and (explorer._rendering or not explorer.tree.get_children("")):
        explorer.update()
        time.sleep(0.01)
    assert explorer.notice_bar.winfo_ismapped()
    assert explorer.notice_bar.text.cget("text") == P2_1   # 561 results: not shown yet


def test_the_561_variant_comes_and_goes(explorer):
    explorer._show_analysis_notice(True)
    assert explorer.notice_bar.text.cget("text") == P2_2
    explorer._show_analysis_notice(False)
    assert explorer.notice_bar.text.cget("text") == P2_1


def test_the_text_wraps_and_the_link_stays_visible_in_a_narrow_window(explorer):
    explorer.geometry("760x600")
    for _ in range(5):
        explorer.update()
    bar, link = explorer.notice_bar, explorer.notice_bar.link
    assert int(str(bar.text.cget("wraplength"))) < bar.winfo_width()
    assert link.winfo_ismapped()
    assert link.winfo_x() + link.winfo_width() <= bar.winfo_width()
    assert bar.text.winfo_reqheight() > bar.link.winfo_reqheight()   # more than one line


def test_text_and_link_are_readable():
    assert contrast_ratio(theme.TEXT_PRIMARY, theme.LINK_BUTTON_BG) >= 4.5
    assert contrast_ratio(theme.ACCENT, theme.LINK_BUTTON_BG) >= 4.5
    assert contrast_ratio(theme.ACCENT, theme.LINK_BUTTON_BG) >= 3      # the focus ring


# ── the link and its window ───────────────────────────────────────────────

def test_the_link_is_reached_with_tab_and_shows_a_ring(explorer):
    link = explorer.notice_bar.link
    assert str(link) in _tab_chain(explorer)
    _focus(explorer, explorer.tree)
    before = (link.winfo_x(), link.winfo_y(), link.winfo_width(), link.winfo_height())
    _focus(explorer, link)
    assert int(link.cget("highlightthickness")) == FOCUS_RING
    assert str(link.cget("highlightcolor")) == theme.ACCENT
    assert str(link.cget("highlightbackground")) == theme.LINK_BUTTON_BG
    assert (link.winfo_x(), link.winfo_y(), link.winfo_width(), link.winfo_height()) == before


@pytest.mark.parametrize("sequence", ACTIVATE_KEYS + ("<Button-1>",))
def test_the_link_opens_one_window(explorer, sequence):
    link = explorer.notice_bar.link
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


def test_the_window_lists_the_introduction_and_the_14_points(explorer):
    explorer._show_not_assessed()
    explorer.update()
    window = NotAssessedWindow._open_window
    text = window.list.get("1.0", "end")
    assert text.startswith("The program checks the driving and rest limits of "
                           "Regulation (EC) No 561/2006")
    titles = window.list.tag_ranges("title")
    assert len(titles) == 2 * 14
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
