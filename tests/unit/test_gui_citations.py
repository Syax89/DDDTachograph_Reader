"""GUI-CITATIONS: the regulations the window names are the right ones.

Reviewed with the compliance agent against EUR-Lex:
* smart tachograph version 2 (G2.2) is Regulation (EU) 2021/1228; 2023/980
  covers the transitional tachograph and Galileo OSNMA only;
* Appendix 11 (common security mechanisms) is published in Annex IC of
  Regulation (EU) 2016/799 (OJ L 139, 2016), so it is not "not public";
* Regulation (EU) No 165/2014 is the tachograph regulation itself and belongs
  in the credits.
"""
from tests.unit.gui_sources import gui_source

from app.gui_text import about_text


def test_g22_group_cites_2021_1228():
    source = gui_source()
    assert '_("Annex 1C \\u00b7 2021/1228")' in source
    assert "Annex 1C \\u00b7 2023/980" not in source


def test_appendix_11_is_never_called_not_public():
    assert "not public" not in gui_source()


def test_credits_name_the_tachograph_regulation():
    assert "Regulation (EU) No 165/2014" in about_text()
