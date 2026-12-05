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


# ── review of #69: the flag is held from the picker on, and always released ──

def test_a_request_delivered_inside_the_picker_is_refused(explorer, monkeypatch, tmp_path):
    """The picker and update_idletasks() run the event loop: re-entry there."""
    asked = []

    def pick(**_kwargs):
        asked.append(1)
        explorer._run_export("CSV", ".csv", [], lambda _d, _p: None)
        explorer._export_json()
        return str(tmp_path / "a.pdf") if len(asked) == 1 else ""

    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", pick)
    explorer._run_export("PDF", ".pdf", [], lambda _d, _p: None)
    _wait_for(explorer, lambda: not explorer._exporting)
    assert len(asked) == 1


def test_a_request_delivered_by_update_idletasks_is_refused(
        explorer, monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename",
                        lambda **_k: str(tmp_path / "a.pdf"))
    real = explorer.update_idletasks

    def pump():
        explorer._export_json()
        explorer._run_export("CSV", ".csv", [], lambda _d, p: started.append(p))
        real()

    monkeypatch.setattr(explorer, "update_idletasks", pump)
    explorer._run_export("PDF", ".pdf", [], lambda _d, p: started.append(p))
    _wait_for(explorer, lambda: not explorer._exporting)
    assert started == [str(tmp_path / "a.pdf")]


@pytest.mark.parametrize("which", ["run", "json"])
def test_cancelled_picker_releases_the_flag(explorer, monkeypatch, which):
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **_k: "")
    if which == "run":
        explorer._run_export("PDF", ".pdf", [], lambda _d, _p: None)
    else:
        explorer._export_json()
    assert not explorer._exporting
    assert _menu_state(explorer) == "normal"


@pytest.mark.parametrize("which", ["run", "json"])
def test_failure_before_the_worker_releases_the_flag(explorer, monkeypatch,
                                                     tmp_path, which):
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename",
                        lambda **_k: str(tmp_path / "x.out"))

    def no_thread(_self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", no_thread)
    with pytest.raises(RuntimeError):
        if which == "run":
            explorer._run_export("PDF", ".pdf", [], lambda _d, _p: None)
        else:
            explorer._export_json()
    assert not explorer._exporting
    assert _menu_state(explorer) == "normal"


def test_picker_error_releases_the_flag(explorer, monkeypatch):
    def broken(**_kwargs):
        raise gui.tk.TclError("dialog failed")

    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", broken)
    with pytest.raises(gui.tk.TclError):
        explorer._run_export("PDF", ".pdf", [], lambda _d, _p: None)
    assert not explorer._exporting
    assert _menu_state(explorer) == "normal"


def test_json_export_still_writes_the_file(explorer, monkeypatch, tmp_path):
    target = tmp_path / "out.json"
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename", lambda **_k: str(target))
    explorer._export_json()
    _wait_for(explorer, lambda: not explorer._exporting)
    assert target.read_text(encoding="utf-8").startswith("{")
    name, (title, message) = explorer._test_dialogs.calls[-1]
    assert (name, title) == ("showinfo", "Export Complete") and "JSON" in message



def test_failed_poll_registration_starts_no_worker(explorer, monkeypatch, tmp_path):
    """Second review of #69: the timer is armed before the worker starts, so a
    failing ``after()`` releases the flag with nothing writing in the background."""
    started = []
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename",
                        lambda **_k: str(tmp_path / "a.pdf"))
    real_after = explorer.after

    def failing_after(ms, func=None, *args):
        if getattr(func, "__name__", "") == "_poll":
            raise gui.tk.TclError("cannot schedule")
        return real_after(ms, func, *args)

    monkeypatch.setattr(explorer, "after", failing_after)
    with pytest.raises(gui.tk.TclError):
        explorer._run_export("PDF", ".pdf", [], lambda _d, p: started.append(p))
    time.sleep(0.1)
    assert started == [], "no worker may run once the flag is released"
    assert not explorer._exporting


def test_failed_thread_start_cancels_the_poll(explorer, monkeypatch, tmp_path):
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename",
                        lambda **_k: str(tmp_path / "a.pdf"))
    cancelled = []
    real_cancel = explorer.after_cancel
    monkeypatch.setattr(explorer, "after_cancel",
                        lambda ident: cancelled.append(ident) or real_cancel(ident))

    def no_thread(_self):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", no_thread)
    with pytest.raises(RuntimeError):
        explorer._run_export("PDF", ".pdf", [], lambda _d, _p: None)
    assert len(cancelled) == 1
    assert not explorer._exporting



def test_failed_thread_construction_leaves_no_timer(explorer, monkeypatch, tmp_path):
    """Third review of #69: a failing Thread constructor must not leave a poll
    timer re-arming itself with no worker behind it."""
    monkeypatch.setattr(gui.filedialog, "asksaveasfilename",
                        lambda **_k: str(tmp_path / "a.pdf"))
    before = set(explorer.tk.call("after", "info"))

    class NoThread:
        def __init__(self, *_args, **_kwargs):
            raise RuntimeError("cannot create thread")

    import app.gui_explorer_export as export_mixin
    monkeypatch.setattr(export_mixin.threading, "Thread", NoThread)
    with pytest.raises(RuntimeError):
        explorer._run_export("PDF", ".pdf", [], lambda _d, _p: None)
    assert set(explorer.tk.call("after", "info")) <= before
    assert not explorer._exporting
    assert _menu_state(explorer) == "normal"
