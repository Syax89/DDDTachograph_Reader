"""P-0: the ``.mo`` files are build output, not committed.

* A source checkout needs no compile step: ``app.i18n`` compiles a ``.po`` in
  memory when its ``.mo`` is missing or older than the ``.po``.
* A frozen bundle never does: it reads the ``.mo`` that ``build.spec`` compiled.
* The bundle's smoke test (run by CI on Windows, macOS and the Flatpak) fails
  when a catalog is missing or Italian does not translate.
"""
import os
import shutil
import sys
from pathlib import Path

import pytest

import app.i18n as i18n

REPO_ROOT = Path(__file__).resolve().parents[2]
CATALOG_DIR = REPO_ROOT / "locale"
CODES = [code for code in i18n.LANGUAGES if code != i18n.DEFAULT_LANGUAGE]


@pytest.fixture(autouse=True)
def english_afterwards():
    yield
    i18n.install(i18n.DEFAULT_LANGUAGE)


@pytest.fixture
def source_tree(tmp_path, monkeypatch):
    """``locale/it`` with the real Italian .po and no .mo; i18n points at it."""
    folder = tmp_path / "locale" / "it" / "LC_MESSAGES"
    folder.mkdir(parents=True)
    shutil.copy(CATALOG_DIR / "it" / "LC_MESSAGES" / "tacho.po", folder / "tacho.po")
    monkeypatch.setattr(i18n, "locale_dir", lambda: str(tmp_path / "locale"))
    monkeypatch.setattr(i18n, "_SOURCE_CATALOGS", {})
    return folder


def test_a_fresh_clone_is_translated_without_a_compile_step(source_tree):
    assert not (source_tree / "tacho.mo").exists()
    assert i18n.install("it") == "it"
    assert i18n._("Language") == "Lingua"


def test_a_po_newer_than_its_mo_wins(source_tree):
    """A .po edited without recompiling: the window shows the edit."""
    stale = source_tree / "tacho.mo"
    stale.write_bytes(b"\x00" * 64)                    # unreadable on purpose
    old = os.path.getmtime(source_tree / "tacho.po") - 60
    os.utime(stale, (old, old))
    i18n.install("it")
    assert i18n._("Language") == "Lingua"


def test_an_up_to_date_mo_is_read_as_it_is(source_tree):
    """No compile when the .mo is newer: the .mo on disk is what is read."""
    mo = source_tree / "tacho.mo"
    mo.write_bytes(b"\x00" * 64)                       # newer, and corrupt
    new = os.path.getmtime(source_tree / "tacho.po") + 60
    os.utime(mo, (new, new))
    i18n.install("it")
    assert i18n._("Language") == "Language"            # corrupt .mo: English


def test_an_invalid_po_means_english_not_a_crash(source_tree):
    po = source_tree / "tacho.po"
    po.write_text('msgid "Language"\nmsgstr "Lingua {x}"\n', encoding="utf-8")
    assert i18n.install("it") == "it"
    assert i18n._("Language") == "Language"


def test_a_frozen_bundle_never_compiles(source_tree, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    i18n.install("it")
    assert i18n._("Language") == "Language"            # no .mo in the bundle


def test_the_compiled_catalog_is_cached(source_tree, monkeypatch):
    calls = []
    real = i18n._compiler

    def counting():
        calls.append(1)
        return real()

    monkeypatch.setattr(i18n, "_compiler", counting)
    for _ in range(3):
        i18n.install("it")
    assert len(calls) == 1


# ── the bundle's smoke test ───────────────────────────────────────────────

@pytest.fixture
def gui():
    pytest.importorskip("tkinter")
    import app.gui as gui
    return gui


def test_the_smoke_test_counts_the_catalogs(gui):
    assert gui._smoke_catalogs() == len(CODES)
    assert i18n._("Language") == "Language"            # English again


def test_the_smoke_test_fails_without_a_catalog(gui, tmp_path, monkeypatch):
    for code in CODES:
        if code == "mt":
            continue
        folder = tmp_path / code / "LC_MESSAGES"
        folder.mkdir(parents=True)
        shutil.copy(CATALOG_DIR / code / "LC_MESSAGES" / "tacho.mo", folder)
    monkeypatch.setattr(i18n, "locale_dir", lambda: str(tmp_path))
    assert gui._smoke_catalogs() == "no translation catalog for mt"


def test_the_smoke_test_fails_when_italian_does_not_translate(gui, tmp_path, monkeypatch):
    for code in CODES:
        folder = tmp_path / code / "LC_MESSAGES"
        folder.mkdir(parents=True)
        (folder / "tacho.mo").write_bytes(b"\x00" * 64)
    monkeypatch.setattr(i18n, "locale_dir", lambda: str(tmp_path))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert gui._smoke_catalogs() == "the Italian catalog does not translate"


def test_a_smoke_run_without_catalogs_fails(gui, tmp_path, monkeypatch):
    from types import SimpleNamespace

    class Parser:
        def __init__(self, _path):
            self.validator = SimpleNamespace(root_certificates={"root": b"x"})

        def parse(self):
            return {"metadata": {"generation": "G2"}, "raw_tags": {"t": [1]}}

    messages = []
    monkeypatch.setattr(gui, "_emit", messages.append)
    monkeypatch.setattr("app.engine.TachoParser", Parser)
    monkeypatch.setattr(i18n, "locale_dir", lambda: str(tmp_path))
    assert gui._smoke_check("synthetic.ddd") == 1
    assert messages[-1].startswith("SMOKE FAIL: no translation catalog for ")
