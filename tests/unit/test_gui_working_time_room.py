"""The working-time views in the smallest window, at 96, 144 and 192 dpi.

The table keeps whole rows in view whatever the display scale and the fonts: the
note and the panel give way to a button that opens a window, and a tree label the
pane cuts is shown in full. Synthetic data only.
"""
import pytest

pytest.importorskip("tkinter")

import tkinter.font as tkfont  # noqa: E402

from app import gui_working_time as view  # noqa: E402
from app import i18n  # noqa: E402
from tests.unit.test_gui_icon_scale import _explorer_at, isolate_display_scale  # noqa: E402,F401
from tests.unit.test_gui_working_time import ACROSS, BLOCKS, _data, _open  # noqa: E402

CASES = [(lang, scale) for lang in ("ru", "de") for scale in (1.0, 1.5, 2.0)]
#: Two cards' worth of the same two days: more results than the window can list.
MANY = BLOCKS[:-1] + [("REST", 735)] + BLOCKS[1:]


@pytest.fixture(params=CASES, ids=[f"{lang}-{int(96 * scale)}dpi" for lang, scale in CASES])
def small(request, monkeypatch, tmp_path):
    lang, scale = request.param
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    # The window takes its language from the saved preference.
    assert i18n.save_language(lang)
    i18n.install(lang)
    app = _explorer_at(monkeypatch, scale)
    try:
        assert app._language == lang
        app.geometry("900x560")
        app.update()
        yield app
    finally:
        i18n.install("en")
        for after_id in app.tk.call("after", "info"):
            app.tk.call("after", "cancel", after_id)
        app.destroy()


def _settle(app):
    for _ in range(5):
        app.update()


def _whole_rows(app):
    tv = app.table.tv
    boxes = [tv.bbox(iid) for iid in tv.get_children("")]
    return sum(1 for box in boxes if box and box[1] + box[3] <= tv.winfo_height())


def _inside(widget, outer):
    """*widget* is drawn whole, within *outer*."""
    return (widget.winfo_ismapped()
            and widget.winfo_height() >= widget.winfo_reqheight()
            and widget.winfo_rooty() + widget.winfo_height()
            <= outer.winfo_rooty() + outer.winfo_height())


def _window():
    from app.gui_explorer_working_time import WorkingTimeWindow
    return WorkingTimeWindow._open_window


def _explanation(app):
    """The text of the panel, or of the window the button opens from the keyboard."""
    frame = app._working_time_frame
    if frame is not None and frame.winfo_ismapped():
        return app._working_time_text.get("1.0", "end")
    button = app._working_time_button
    assert _inside(button, app.table) and button.winfo_width() >= button.winfo_reqwidth()
    assert str(button.cget("takefocus")) != "0"
    button.focus_force()
    app.update()
    button.event_generate("<Return>")
    _settle(app)
    window = _window()
    assert window.winfo_width() <= app.winfo_width()
    assert window.winfo_height() <= app.winfo_height()
    assert int(window.text.cget("takefocus")) == 1
    said = window.text.get("1.0", "end")
    window._on_close()
    return said


def test_the_results_keep_two_rows_and_the_explanation_stays_at_hand(small):
    app = small
    _open(app, _data(MANY))
    _settle(app)
    report = view.analyse(_data(MANY))
    assert len(report["findings"]) >= 6
    assert _whole_rows(app) >= 2
    note = app._judgment_note
    assert _inside(note.text, app.table.master) and _inside(note.link, app.table.master)
    title = app.table.title_lbl
    assert title.winfo_width() >= title.winfo_reqwidth()
    said = _explanation(app)
    assert view.explanation(report["findings"][0]) in said
    for line in view.about(report):
        assert line in said
    shown = app.table.note_lbl.cget("text")
    assert view.section_note() in shown + said


def test_the_other_two_tables_keep_their_rows_too(small):
    app = small
    node = _open(app, _data(ACROSS))
    _settle(app)
    report = view.analyse(_data(ACROSS))
    # No result: the caveat that goes with "nothing found" is in sight or one key away.
    assert view.nothing_found() in app.table.note_lbl.cget("text") + _explanation(app)
    weeks, night = app.tree.get_children(node)
    for iid, note in ((weeks, view.section_note()), (night, view.night_note(report))):
        app.tree.selection_set(iid)
        _settle(app)
        assert _whole_rows(app) >= 1
        if app.table.note_lbl.cget("text") != note:
            assert note in _explanation(app)
        else:
            assert _inside(app.table.note_lbl, app.table)


def test_a_cut_tree_label_is_shown_whole_to_the_keyboard(small):
    app = small
    node = _open(app, _data(ACROSS))
    # A pane this narrow cuts every label of the section, whatever the font.
    app.tree.master.master.sashpos(0, 90)
    _settle(app)
    app.tree.focus_force()
    for iid in (node, *app.tree.get_children(node)):
        app.tree.selection_set(iid)
        app.tree.focus(iid)
        _settle(app)
        tip = app._working_time_tip
        assert tip.winfo_ismapped() and tip.cget("text") == app.tree.item(iid, "text")
        assert tip.winfo_rootx() + tip.winfo_width() <= app.winfo_rootx() + app.winfo_width()
        font = tkfont.Font(font=tip.cget("font"))
        assert tip.winfo_height() >= font.metrics("linespace")
    app.tree.event_generate("<Escape>")
    app.update()
    assert not tip.winfo_ismapped()


def test_a_larger_window_gets_the_panel_and_the_whole_note_back(small):
    app = small
    _open(app, _data(MANY))
    _settle(app)
    app.geometry("2400x1600")
    _settle(app)
    assert app._working_time_frame.winfo_ismapped()
    assert not app._working_time_button.winfo_ismapped()
    assert not app._judgment_note.stacked
    assert app.table.note_lbl.cget("text") == view.section_note(view.analyse(_data(MANY)))
    assert app.table.title_lbl.cget("text") == view.section_title()
    app.geometry("900x560")
    _settle(app)
    assert _whole_rows(app) >= 2
    # Leaving the section takes its button and its window along.
    button = app._working_time_button
    app.tree.selection_set(app.tree.get_children("")[0])
    _settle(app)
    assert not button.winfo_exists() and _window() is None
