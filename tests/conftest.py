"""Suite-wide fixtures.

The load trace keeps an in-memory ring and a stall watchdog in *every* session (that is
what makes the ``~/ddd-reader-stall-report.txt`` report work on a user's machine without
an env var). A slow test — or a debugger breakpoint — is not a user-facing stall, so the
report file is switched off for the whole suite: nothing may ever be written to the real
home directory by a test run. ``tests/unit/test_stall_report.py`` turns it back on for the
tests that check the report itself, always against a temporary ``HOME``.
"""
import pytest


def pytest_configure(config):
    """Generate the synthetic mock downloads before collection, as CI does.

    About a hundred tests read ``tests/mock_data/*.ddd`` and skip at collection
    time when it is missing; CI runs ``generate_mock_ddd.py`` first, a plain
    ``pytest tests/`` did not, so the two ran different suites. The mocks are
    synthetic (no personal data), git-ignored and only written when absent.
    Set ``TACHO_NO_MOCK_GENERATION=1`` to keep the old skip behaviour.
    """
    import os
    if os.environ.get("TACHO_NO_MOCK_GENERATION") == "1":
        return
    from tests.integration.generate_mock_ddd import generate_all
    generate_all(only_missing=True, verbose=False)


def pytest_sessionstart(session):
    """Compile the translation catalogs before the tests, as CI does.

    The ``.mo`` files are build output and not committed; tests that read them
    from ``locale/`` would otherwise skip on a fresh clone. Only a catalog whose
    ``.mo`` is missing or older than its ``.po`` is written; an invalid ``.po``
    is left for tests/unit/test_i18n.py to report.
    """
    import glob
    import importlib.util
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location(
        "_tacho_compile_translations", os.path.join(root, "scripts", "compile_translations.py"))
    if spec is None or spec.loader is None:
        return
    compiler = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(compiler)
    for po_path in glob.glob(os.path.join(root, "locale", "*", "LC_MESSAGES", "*.po")):
        mo_path = po_path[:-3] + ".mo"
        try:
            if os.path.getmtime(mo_path) >= os.path.getmtime(po_path):
                continue
        except OSError:
            pass
        try:
            data, _count = compiler.build_catalog(po_path)
        except (compiler.CatalogError, OSError, UnicodeDecodeError):
            continue
        with open(mo_path, "wb") as fh:
            fh.write(data)


@pytest.fixture(autouse=True)
def no_stall_report(monkeypatch):
    """Never let a slow test write ~/ddd-reader-stall-report.txt."""
    from core.utils import load_trace
    monkeypatch.setattr(load_trace, "STALL_REPORT", False)
