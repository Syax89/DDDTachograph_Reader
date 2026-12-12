"""The working-time section (Directive 2002/15/EC): its texts and its two views.

It is a section of its own, apart from the Reg. 561/2006 results: a driver card gets it,
a vehicle unit does not, and each result is explained under the table. Synthetic data only.
"""
import pytest

pytest.importorskip("tkinter")

from app import gui_notice as notice  # noqa: E402
from app import gui_working_time as view  # noqa: E402
from app import i18n  # noqa: E402
from core.analysis import working_time as wt  # noqa: E402
from tests.unit.test_gui_regulation_561 import explorer  # noqa: E402,F401
from tests.unit.test_regulation_561 import make_days  # noqa: E402

# Tuesday: 7 h of driving with no break, then a short one. Wednesday: the same with
# availability, which is no break but hides whether there was one.
BLOCKS = [("REST", 1740), ("DRIVE", 420), ("REST", 20), ("WORK", 260), ("REST", 740),
          ("DRIVE", 380), ("AVAILABLE", 45), ("WORK", 60), ("REST", 1440)]
# 06:00-16:45, 9h15 of rest, night work 02:00-06:00: over 10 h only across the two days.
ACROSS = [("REST", 1800), ("WORK", 300), ("REST", 45), ("WORK", 300), ("REST", 555),
          ("WORK", 240), ("REST", 1440)]


def _data(blocks=BLOCKS, is_vu=False):
    return {"metadata": {"is_vu": is_vu, "filename": "synthetic.ddd"},
            "driver": {"surname": "Test"}, "activities": make_days(blocks)}


def _walk(app, parent=""):
    for child in app.tree.get_children(parent):
        yield child
        yield from _walk(app, child)


def _nodes(app):
    return [iid for iid in _walk(app)
            if app._payloads.get(iid, ("",))[0] == "__working_time__"]


def _open(app, data, child=False):
    app.current_file = "synthetic.ddd"
    app._populate_tree(data)
    (node,) = _nodes(app)
    if child:
        (node,) = app.tree.get_children(node)
    app.tree.selection_set(node)
    app.update()
    return node


def _panel(app):
    return app._working_time_text.get("1.0", "end")


def test_the_reasons_are_those_of_the_analysis():
    for code, text in wt.REASONS.items():
        assert view.reason_text(code) == text


def test_the_result_table_has_one_row_per_result():
    report = view.analyse(_data())
    columns, rows = view.result_table(report)
    assert len(rows) == len(report["findings"]) > 1
    assert all(len(row) == len(columns) for row in rows)
    first = dict(zip(columns, rows[0], strict=True))
    assert first["Result"] == "Infringement"
    assert first["From"] == "02/01/2024 05:00 UTC" and first["To"] == "02/01/2024 12:00 UTC"
    assert first["Rule"] == "Dir. 2002/15 art. 5(1) · Work without a break (at most 6 hours)"
    assert first["Explanation"] == "7h 00m of work with no break of at least 15 minutes."
    assert columns.copy_note == (
        "Working time (Dir. 2002/15/EC): Indicative only; not a legal determination.")


def test_nothing_to_show_for_a_vehicle_unit_or_no_activity():
    assert view.analyse(_data(is_vu=True)) is None
    assert view.analyse({"metadata": {"is_vu": False}, "activities": []}) is None


def test_the_text_gives_the_national_reservation_and_the_reading_of_the_four_months():
    text = "\n".join(view.about(view.analyse(_data())))
    assert "unless national law or a collective agreement says otherwise" in text
    assert "The 4-month period is the program's reading" in text
    assert "the times here are in UTC and differ from local time by up to 3 hours" in text


def test_every_catalog_translates_the_section():
    report = view.analyse(_data())
    across = view.analyse(_data(ACROSS))
    rules = list(wt.RULES)

    def texts():
        return [view.night_title(across), view.night_note(across), view.about(across)[0],
                view.section_title(), view.weeks_title(), view.section_note(report),
                view.nothing_found(), *view.about(report),
                *(view.rule_name(rule) for rule in rules),
                *(view.reason_text(code) for code in wt.REASONS),
                *(view.explanation(finding) for finding in report["findings"])]

    english = texts()
    try:
        for code in i18n.LANGUAGES:
            if code == i18n.DEFAULT_LANGUAGE:
                continue
            i18n.install(code)
            for text, base in zip(texts(), english, strict=True):
                assert text != base and "{" not in text, (code, base)
    finally:
        i18n.install("en")


def test_a_card_has_the_section_and_the_panel_follows_the_selection(explorer):  # noqa: F811
    app = explorer
    _open(app, _data())
    rows = app.table.tv.get_children("")
    report = view.analyse(_data())
    assert len(rows) == len(report["findings"])
    assert view.explanation(report["findings"][0]) in _panel(app)
    assert "Work for other employers is not on the card" in _panel(app)
    assert notice.note_shown(notice.WORKING_TIME) and app._judgment_note.winfo_exists()
    last = report["findings"][-1]
    app.table.tv.selection_set(rows[-1])
    app.update()
    assert view.explanation(last) in _panel(app)
    assert app.table.note_lbl.cget("text") == view.section_note(report)
    app.table._copy_selection()
    assert app.clipboard_get().endswith("\n" + view.copy_note())


def test_the_weeks_are_a_table_of_their_own_and_the_panel_goes(explorer):  # noqa: F811
    app = explorer
    node = _open(app, _data())
    frame = app._working_time_frame
    app.tree.selection_set(app.tree.get_children(node)[0])
    app.update()
    assert not frame.winfo_exists() and app._working_time_text is None
    values = app.table.tv.item(app.table.tv.get_children("")[0], "values")
    assert values[0] == "01/01/2024" and values[-1] == "—"


def test_periods_across_two_days_are_noted_once_and_can_be_seen(explorer):  # noqa: F811
    app = explorer
    node = _open(app, _data(ACROSS))
    report = view.analyse(_data(ACROSS))
    assert app.table.tv.get_children("") == () and report["findings"] == []
    assert _panel(app).count(view.night_note(report)) == 1
    weeks, night = app.tree.get_children(node)
    assert app.tree.item(night, "text") == "Over 10 h across 2 days (1)"
    assert app.tree.item(node, "open")
    app.tree.selection_set(night)
    app.update()
    (row,) = app.table.tv.get_children("")
    assert list(app.table.tv.item(row, "values")) == [
        "02/01/2024 06:00 UTC", "03/01/2024 06:00 UTC", "14h 00m"]
    assert app.table.note_lbl.cget("text") == view.night_note(report)


def test_a_vehicle_unit_has_no_section(explorer):  # noqa: F811
    explorer.current_file = "synthetic.ddd"
    explorer._populate_tree(_data(is_vu=True))
    assert _nodes(explorer) == []


def test_a_card_with_no_result_says_what_that_does_not_show(explorer):  # noqa: F811
    _open(explorer, _data([("REST", 1740), ("DRIVE", 120), ("REST", 1440)]))
    assert explorer.table.tv.get_children("") == ()
    assert view.nothing_found() in _panel(explorer)


def test_table_and_panel_are_both_shown_in_the_smallest_window(explorer):  # noqa: F811
    app = explorer
    app.geometry("900x560")
    _open(app, _data())
    app.update()
    text = app._working_time_text
    assert text.winfo_viewable() and int(text.cget("height")) >= 3
    assert app.table.tv.winfo_height() > app.table.tv.winfo_reqheight() // 4
    # The keyboard reaches the panel, and it does not keep Tab for itself.
    assert int(text.cget("takefocus")) == 1 and str(text.cget("state")) == "disabled"
