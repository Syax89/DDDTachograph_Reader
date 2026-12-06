"""The calibration countdown of the Vehicle summary (Normativa §4.1).

The days are counted from today's date, so the text says so ("as of today" /
"from today"), and the number takes its language's plural form: "1 day ago",
never "1 days ago"; Polish and Russian get all three of their forms.
"""
import gettext
import io

import pytest

pytest.importorskip("tkinter")

import app.gui as gui  # noqa: E402
import app.gui_explorer_summary as summary  # noqa: E402
from app import i18n  # noqa: E402


@pytest.fixture(autouse=True)
def _english():
    i18n.install("en")
    yield
    i18n.install("en")


def _next_calibration(monkeypatch, days_left, lang="en"):
    """The "Next calibration" value for a calibration *days_left* from today."""
    monkeypatch.setattr(summary, "_calibration_days_left", lambda _date: days_left)
    i18n.install(lang)
    explorer = object.__new__(gui.TachoExplorer)
    data = {"vehicle": {"plate": "AB123CD", "vin": "SYNTHETIC0000001"},
            "calibrations": [{"next_calibration_date": "2030-01-01T00:00:00+00:00"}]}
    _cols, rows = explorer._build_vehicle_summary(data)
    label = i18n._("  Next calibration")
    values = [row[1] for row in rows if not hasattr(row, "icon") and row[0] == label]
    assert len(values) == 1
    return str(values[0])


@pytest.mark.parametrize(("days_left", "text"), [
    (-1, "  EXPIRED (1 day ago, as of today)"),
    (-2, "  EXPIRED (2 days ago, as of today)"),
    (1, "  Due in 1 day (from today)"),
    (30, "  Due in 30 days (from today)"),
    (0, "  Due in 0 days (from today)"),
])
def test_the_countdown_is_counted_from_today_in_english(monkeypatch, days_left, text):
    assert _next_calibration(monkeypatch, days_left).endswith(text)


@pytest.mark.parametrize(("days_left", "text"), [
    (-1, "  SCADUTO (1 giorno fa, rispetto a oggi)"),
    (-12, "  SCADUTO (12 giorni fa, rispetto a oggi)"),
    (1, "  Scade tra 1 giorno (da oggi)"),
    (45, "  Scade tra 45 giorni (da oggi)"),
])
def test_the_countdown_in_italian_is_the_agreed_text(monkeypatch, days_left, text):
    assert _next_calibration(monkeypatch, days_left, "it").endswith(text)


@pytest.mark.parametrize(("lang", "days_left", "word"), [
    ("pl", 1, "dzień"), ("pl", 3, "dni"), ("pl", 22, "dni"),
    ("ru", -1, "день"), ("ru", -3, "дня"), ("ru", -5, "дней"), ("ru", -21, "день"),
    ("cs", 1, "den"), ("cs", 3, "dny"), ("cs", 5, "dní"),
    ("sl", 2, "dneva"), ("sl", 3, "dni"),
])
def test_every_plural_form_is_used(monkeypatch, lang, days_left, word):
    value = _next_calibration(monkeypatch, days_left, lang)
    assert f"{abs(days_left)} {word} " in value, value


def test_the_compiled_header_carries_each_languages_plural_rule():
    compiler = i18n._compiler()
    for lang in compiler.PLURAL_FORMS:
        catalog = gettext.GNUTranslations(io.BytesIO(compiler.compile_catalog([], lang)))
        assert catalog.info()["plural-forms"] == compiler.PLURAL_FORMS[lang]
    assert set(compiler.PLURAL_FORMS) == set(i18n.LANGUAGES) - {"en"}
