"""E04: never two exports at once.

The Export menu stayed enabled while an export was writing, and every export
posted its result to one shared queue. A second export could start on top of
the first; the first poll then took whichever result arrived first, reported
it under its own name and stopped the busy bar of the export still running.

Now a running export disables the menu, a second request is refused (silently,
like every other busy refusal), and each export reads its own result queue.
"""
import threading
import time

import pytest

pytest.importorskip("tkinter")

import app.gui as gui  # noqa: E402


class _Dialogs:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *args, **kwargs: self.calls.append((name, args))


@pytest.fixture
def explorer(monkeypatch, tmp_path):
    dialogs = _Dialogs()
    monkeypatch.setattr(gui, "messagebox", dialogs)
    try:
        app = gui.TachoExplorer()
    except gui.tk.TclError:
        pytest.skip("no display available")
    app._test_dialogs = dialogs
    app.current_data = {"metadata": {}}
    app.current_file = str(tmp_path / "card.ddd")
    app.btn_export.config(state=gui.tk.NORMAL)
    try:
        yield app
    finally:
        try:
            for after_id in app.tk.call("after", "info"):
                app.tk.call("after", "cancel", after_id)
        except gui.tk.TclError:
            pass
        try:
            app.destroy()
        except gui.tk.TclError:
            pass


def _wait_for(app, predicate, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not predicate():
        app.update()
        time.sleep(0.01)
    assert predicate()


def _menu_state(app):
    return str(app.btn_export.cget("state"))


def test_second_export_is_refused_while_the_first_runs(explorer, monkeypatch, tmp_path):
    release = threading.Event()
    started = []
    targets = iter([str(tmp_path / "a.xlsx"), str(tmp_path / "b.csv")])
    asked = []

    def pick(**_kwargs):
        asked.append(1)
        return next(targets)

    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", pick)

    def slow(_data, path):
        started.append(path)
        release.wait(5)

    explorer._run_export("Excel", ".xlsx", [], slow)
    assert explorer._exporting
    assert _menu_state(explorer) == "disabled"

    # The menu is disabled, but a keyboard path or a stale menu post must
    # still be refused: no second picker, no second worker.
    explorer._run_export("CSV", ".csv", [], slow)
    explorer._export_json()
    assert len(asked) == 1

    release.set()
    _wait_for(explorer, lambda: not explorer._exporting)
    assert started == [str(tmp_path / "a.xlsx")]
    assert _menu_state(explorer) == "normal"
    name, (title, message) = explorer._test_dialogs.calls[-1]
    assert (name, title) == ("showinfo", "Export Complete")
    assert "a.xlsx" in message


def test_each_export_reads_its_own_result(explorer, monkeypatch, tmp_path):
    """Two exports in a row report their own file, never the other's."""
    targets = iter([str(tmp_path / "first.pdf"), str(tmp_path / "second.csv")])
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename",
                        lambda **_k: next(targets))

    explorer._run_export("PDF", ".pdf", [], lambda _d, _p: None)
    _wait_for(explorer, lambda: not explorer._exporting)
    explorer._run_export("CSV", ".csv", [], lambda _d, _p: None)
    _wait_for(explorer, lambda: not explorer._exporting)

    done = [args[1] for name, args in explorer._test_dialogs.calls
            if name == "showinfo"]
    assert len(done) == 2
    assert "first.pdf" in done[0] and "PDF" in done[0]
    assert "second.csv" in done[1] and "CSV" in done[1]


def test_a_parse_ending_during_an_export_keeps_the_menu_disabled(
        explorer, monkeypatch, tmp_path):
    release = threading.Event()
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename",
                        lambda **_k: str(tmp_path / "x.json"))
    monkeypatch.setattr(gui, "BytesEncoder", None, raising=False)

    explorer._run_export("CSV", ".csv", [], lambda _d, _p: release.wait(5))
    explorer._parsing = True
    explorer._finish_parse()          # what a parse that ends now does
    assert _menu_state(explorer) == "disabled"

    release.set()
    _wait_for(explorer, lambda: not explorer._exporting)
    assert _menu_state(explorer) == "normal"


def test_failed_export_also_releases_the_menu(explorer, monkeypatch, tmp_path):
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename",
                        lambda **_k: str(tmp_path / "x.csv"))

    def broken(_data, _path):
        raise OSError(28, "No space left on device")

    explorer._run_export("CSV", ".csv", [], broken)
    _wait_for(explorer, lambda: not explorer._exporting)
    assert _menu_state(explorer) == "normal"
    assert explorer._test_dialogs.calls[-1][0] == "showerror"
