"""GUI-NOT-A-TACHO: a file that is not a tachograph is refused, not shown as a card.

The structural walk files every byte it cannot bind under a generic tag, so a
PDF, a photo or a text file renamed ``.ddd`` parsed without a parse error and
the window announced it as "G1 (Digital)", origin "Driver Card", with an empty
tree. The CLI already refuses such input (``test_cli_not_a_tachograph.py``);
the window now uses the same test and says, in plain words, that no
tachograph data was found.

The guard must never reject a real download: every mock card and VU of the
generated corpus is checked too.
"""
import os
from pathlib import Path

import pytest

import app.i18n as i18n
from app.engine import TachoParser
from app.gui_explorer_load import _not_a_tachograph

ROOT = Path(__file__).resolve().parents[2]
MOCK_DIR = ROOT / "tests" / "mock_data"
MOCKS = sorted(MOCK_DIR.glob("mock_*.ddd")) if MOCK_DIR.is_dir() else []

#: Inputs a fleet manager can plausibly pick by mistake (none is a tachograph).
JUNK = {
    "text": b"hello world, this is not a tachograph download at all\n" * 20,
    "pdf": b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj << /Type /Catalog >> endobj\n"
           + bytes(range(256)) * 8,
    "jpeg": b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + bytes(range(256)) * 8,
    "zeros": bytes(4096),
    "noise": bytes(range(256)) * 4,
}


def _parse(path):
    return TachoParser(str(path)).parse()


@pytest.mark.parametrize("kind", sorted(JUNK))
def test_arbitrary_bytes_are_not_a_tachograph(tmp_path, kind):
    path = tmp_path / f"{kind}.ddd"
    path.write_bytes(JUNK[kind])
    assert _not_a_tachograph(_parse(path))


@pytest.mark.skipif(not MOCKS, reason="mock corpus not generated")
@pytest.mark.parametrize("path", MOCKS, ids=lambda p: p.name)
def test_every_mock_download_is_accepted(path):
    assert not _not_a_tachograph(_parse(path))


@pytest.mark.parametrize("data", [
    {"metadata": {}},
    {"metadata": {}, "raw_tags": {}, "generations": {}},
    None,
])
def test_a_result_without_decoded_tags_is_left_to_the_empty_check(data):
    """Nothing decoded at all is the existing "no structural data" path."""
    assert not _not_a_tachograph(data)


# ── the window ────────────────────────────────────────────────────────────

class _Dialogs:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *args, **kwargs: self.calls.append((name, args))


@pytest.fixture
def explorer(monkeypatch):
    tkinter = pytest.importorskip("tkinter")
    import app.gui as gui
    dialogs = _Dialogs()
    monkeypatch.setattr(gui, "messagebox", dialogs)
    try:
        app = gui.TachoExplorer()
    except tkinter.TclError:
        pytest.skip("no display available")
    app._test_dialogs = dialogs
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


def _deliver(app, path):
    """Hand a real parse result to the window the way the worker thread does."""
    app._parsing = True
    app._parse_queue.put((str(path), _parse(path), None))
    app._poll_parse_queue()


def test_window_refuses_a_pdf_renamed_ddd(explorer, tmp_path):
    path = tmp_path / "invoice.ddd"
    path.write_bytes(JUNK["pdf"])

    _deliver(explorer, path)

    errors = [args for name, args in explorer._test_dialogs.calls
              if name == "showerror"]
    assert len(errors) == 1
    title, message = errors[0]
    assert title == "File not recognised"
    assert "invoice.ddd" in message
    assert "No tachograph data was found" in message
    # Nothing about the bytes is presented as a card or a generation.
    assert explorer.current_data is None
    assert explorer.lbl_gen.cget("text") == ""
    assert "Driver Card" not in message
    # A refused file is never remembered under Recent files.
    assert i18n.saved_recent_files() == []
    assert not explorer._parsing and not explorer._rendering


def test_refusal_keeps_the_previous_file(explorer, tmp_path):
    """A wrong pick after a good file must not lose the good one."""
    if not MOCKS:
        pytest.skip("mock corpus not generated")
    good = MOCKS[0]
    _deliver(explorer, good)
    explorer.update()
    assert explorer.current_data

    junk = tmp_path / "photo.ddd"
    junk.write_bytes(JUNK["jpeg"])
    _deliver(explorer, junk)

    assert explorer.current_file == str(good)
    assert os.path.basename(str(good)) in explorer.status.cget("text")
    assert i18n.saved_recent_files() == [str(good)]


def test_a_real_download_still_renders(explorer):
    if not MOCKS:
        pytest.skip("mock corpus not generated")
    good = MOCKS[-1]
    _deliver(explorer, good)
    assert explorer.current_file == str(good)
    assert not [name for name, _args in explorer._test_dialogs.calls
                if name == "showerror"]
