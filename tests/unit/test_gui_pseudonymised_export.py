"""The "Pseudonymise personal data" option of the Export menu (F03).

* It is the menu's first entry, off when the window opens; while it is on,
  GPX and KML are greyed out and do nothing (a route identifies a person).
* PDF, Excel, CSV and JSON then write the pseudonymised copy: the file holds
  no personal value, the save dialog proposes ``export_pseudonymised_<date>``
  instead of the .ddd's own name, and the closing dialog says the file is
  pseudonymised, not anonymised.
* A value that cannot be replaced leaves no file and says so.

Synthetic data only.
"""
import datetime
import json
import os
import time

import pytest

pytest.importorskip("tkinter")

import app.gui as gui  # noqa: E402
import app.gui_explorer_export as export_mixin  # noqa: E402
from app import i18n  # noqa: E402
from core.utils.pseudonymise import PseudonymisationError  # noqa: E402
from tests.unit.test_pseudonymise import SECRETS, SOURCE, _hit, _vu  # noqa: E402

PSEUDONYMISED_DIALOG = (
    "The file is pseudonymised, not anonymised: names, card numbers, plates, VIN and "
    "serial numbers are replaced by placeholders, but dates and activities can still "
    "identify a person.")


class _Dialogs:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *args, **kwargs: self.calls.append((name, args))


@pytest.fixture
def explorer(monkeypatch):
    if not os.environ.get("DISPLAY"):
        pytest.skip("needs a display")
    dialogs = _Dialogs()
    monkeypatch.setattr(gui, "messagebox", dialogs)
    try:
        app = gui.TachoExplorer()
    except gui.tk.TclError:
        pytest.skip("no display available")
    app._test_dialogs = dialogs
    app.current_data = _vu()
    app.current_file = SOURCE
    try:
        yield app
    finally:
        i18n.install("en")
        for after_id in app.tk.call("after", "info"):
            app.tk.call("after", "cancel", after_id)
        app.destroy()


def _wait_for(app, predicate, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not predicate():
        app.update()
        time.sleep(0.01)
    assert predicate()


def _menu(app):
    return app.nametowidget(app.btn_export["menu"])


def _labelled(menu, label):
    return next(index for index in range(menu.index("end") + 1)
                if menu.type(index) != "separator" and menu.entrycget(index, "label") == label)


def _tick(app, on=True):
    menu = _menu(app)
    if app._pseudonymise_var.get() != on:
        menu.invoke(0)
    assert app._pseudonymise_var.get() is on


def _save_to(monkeypatch, target):
    proposed = []
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename",
                        lambda **kwargs: proposed.append(kwargs["initialfile"]) or str(target))
    return proposed


def test_the_option_comes_first_and_starts_off(explorer):
    menu = _menu(explorer)
    assert menu.type(0) == "checkbutton"
    assert menu.entrycget(0, "label") == i18n._("Pseudonymise personal data")
    assert explorer._pseudonymise_var.get() is False


def test_the_map_formats_are_greyed_out_while_it_is_on(explorer, monkeypatch):
    menu = _menu(explorer)
    entries = [_labelled(menu, i18n._(label)) for label in ("GPX (.gpx)", "KML (.kml)")]
    assert [menu.entrycget(i, "state") for i in entries] == ["normal", "normal"]
    _tick(explorer)
    assert [menu.entrycget(i, "state") for i in entries] == ["disabled", "disabled"]
    asked = _save_to(monkeypatch, "/nowhere.gpx")
    explorer._export_gpx()
    explorer._export_kml()
    assert asked == [] and not explorer._exporting
    _tick(explorer, False)
    assert [menu.entrycget(i, "state") for i in entries] == ["normal", "normal"]


@pytest.mark.parametrize(("export", "extension"), [
    ("_export_csv", ".csv"), ("_export_json", ".json"), ("_export_excel", ".xlsx"),
    ("_export_pdf", ".pdf")])
def test_a_report_holds_no_personal_value(explorer, monkeypatch, tmp_path, export, extension):
    if extension == ".pdf":
        pytest.importorskip("reportlab")
    target = tmp_path / f"report{extension}"
    proposed = _save_to(monkeypatch, target)
    _tick(explorer)
    getattr(explorer, export)()
    _wait_for(explorer, lambda: explorer._test_dialogs.calls)

    today = datetime.date.today().strftime("%Y-%m-%d")
    assert proposed == [f"export_pseudonymised_{today}{extension}"]
    name, (title, message) = explorer._test_dialogs.calls[-1]
    assert (name, title) == ("showinfo", i18n._("Export Complete"))
    assert PSEUDONYMISED_DIALOG in message
    if extension == ".csv":
        text = target.read_text(encoding="utf-8-sig")
    elif extension == ".json":
        text = target.read_text(encoding="utf-8")
        assert json.loads(text)["metadata"]["pseudonymised"] is True
    else:
        from tests.unit.test_pseudonymise import _excel_text, _pdf_text
        text = (_excel_text(target) if extension == ".xlsx"
                else _pdf_text(target.read_bytes()))
    left = [secret for secret in SECRETS if _hit(secret, text)]
    assert not left, left
    assert "PLATE-0001" in text
    # The window keeps the real data: only the file is pseudonymised.
    assert explorer.current_data["vehicle"]["plate"] == _vu()["vehicle"]["plate"]


def test_without_the_option_the_export_is_as_before(explorer, monkeypatch, tmp_path):
    target = tmp_path / "plain.json"
    proposed = _save_to(monkeypatch, target)
    explorer._export_json()
    _wait_for(explorer, lambda: explorer._test_dialogs.calls)
    assert proposed == ["ROSSI_MARIO_I999100000000000_export.json"]
    assert "ROSSI" in target.read_text(encoding="utf-8")
    assert PSEUDONYMISED_DIALOG not in explorer._test_dialogs.calls[-1][1][1]


def test_a_value_that_cannot_be_replaced_leaves_no_file(explorer, monkeypatch, tmp_path):
    def refuse(_data, _source):
        raise PseudonymisationError("1 personal value(s) could not be replaced")

    monkeypatch.setattr(export_mixin, "pseudonymise", refuse)
    target = tmp_path / "refused.csv"
    _save_to(monkeypatch, target)
    _tick(explorer)
    explorer._export_csv()
    _wait_for(explorer, lambda: explorer._test_dialogs.calls)
    name, (title, message) = explorer._test_dialogs.calls[-1]
    assert (name, title) == ("showerror", i18n._("Export Error"))
    assert message == i18n._("The pseudonymised export was not written: a personal value "
                             "could not be replaced. No file was saved.")
    assert not target.exists()
    assert not explorer._exporting


def test_the_dialog_text_is_translated(explorer, monkeypatch, tmp_path):
    i18n.install("it")
    message = export_mixin.export_done_message("CSV", "/tmp/x.csv", None, True)
    assert i18n._(PSEUDONYMISED_DIALOG) in message
    assert i18n._(PSEUDONYMISED_DIALOG) != PSEUDONYMISED_DIALOG


def test_the_window_answers_while_the_copy_is_made(explorer, monkeypatch, tmp_path):
    """The copy is made on the export's worker thread, with the busy bar (QA, bbee6af)."""
    import threading
    gate, threads = threading.Event(), []
    real = export_mixin.pseudonymise

    def held(data, source):
        threads.append(threading.current_thread())
        assert gate.wait(10), "the test never opened the gate"
        return real(data, source)

    monkeypatch.setattr(export_mixin, "pseudonymise", held)
    _save_to(monkeypatch, tmp_path / "slow.csv")
    _tick(explorer)
    explorer._export_csv()
    _wait_for(explorer, lambda: threads)
    ticks = []
    explorer.after(10, lambda: ticks.append(1))
    _wait_for(explorer, lambda: ticks)
    assert threading.main_thread() not in threads
    assert explorer.progress.winfo_ismapped() and explorer._exporting
    gate.set()
    _wait_for(explorer, lambda: explorer._test_dialogs.calls)
    assert explorer._test_dialogs.calls[-1][1][0] == i18n._("Export Complete")
