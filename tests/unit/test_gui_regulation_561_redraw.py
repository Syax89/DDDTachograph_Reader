"""P-5: a dashboard drawn again before the last draw finished keeps one set of 561 widgets.

The dashboard pumps the event loop while it renders, so a ``<<TreeviewSelect>>``
still queued (a second click, a key held down on the tree) draws the view
again from inside the first draw. Each draw attached its own transport menu
and explanation panel; the second set replaced the first in the window's
references, so the first was never destroyed and both stayed on screen. The
view now drops any previous 561 widgets before it attaches its own.
Synthetic data only.
"""
from types import SimpleNamespace

import pytest

pytest.importorskip("tkinter")

import tkinter as tk  # noqa: E402

import app.gui as gui  # noqa: E402
from app.i18n import _  # noqa: E402
from tests.unit import regulation_561_samples as samples  # noqa: E402
from tests.unit.gui_wait import wait_for_daily_summary  # noqa: E402
from tests.unit.test_gui_regulation_561 import (  # noqa: E402
    _card,
    _Dialogs,
    _node_by_title,
    _open_file,
)


@pytest.fixture
def explorer(monkeypatch):
    monkeypatch.setattr(gui, "messagebox", _Dialogs())
    try:
        app = gui.TachoExplorer()
    except tk.TclError:
        pytest.skip("no display available")
    try:
        yield app
    finally:
        try:
            for after_id in app.tk.call("after", "info"):
                app.tk.call("after", "cancel", after_id)
            app.destroy()
        except tk.TclError:
            pass


def _regulation_widgets(app):
    """The transport menus and the explanation panels packed in the view."""
    menus, panels = [], []
    for slave in app.table.pack_slaves():
        classes = {child.winfo_class() for child in slave.winfo_children()}
        if "TCombobox" in classes:
            menus.append(slave)
        if "Text" in classes:
            panels.append(slave)
    return menus, panels


@pytest.mark.parametrize("draws", [2, 3])
def test_a_draw_inside_a_draw_leaves_one_menu_and_one_panel(explorer, draws):
    _open_file(explorer, _card(samples.FLEET_WEEK), "/tmp/esempio_carta.ddd")
    daily = _node_by_title(explorer, _("Daily Activities"))
    # The selection queues a <<TreeviewSelect>>; the explicit calls draw the
    # view while it is still pending, so the render's pump draws it again.
    explorer.tree.selection_set(daily)
    for _i in range(draws - 1):
        explorer._on_tree_select(SimpleNamespace())
    explorer.update()
    wait_for_daily_summary(explorer)
    menus, panels = _regulation_widgets(explorer)
    assert menus == [explorer._transport_frame]
    assert panels == [explorer._regulation_frame]
    # Leaving the view takes them all away.
    explorer.tree.selection_set(_node_by_title(explorer, _("Summary")))
    explorer.update()
    assert _regulation_widgets(explorer) == ([], [])
