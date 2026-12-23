"""``scripts/coverage_audit.py`` runs in a clone without the private ``DDD/``."""
import os

import pytest

from scripts import coverage_audit


@pytest.fixture
def no_corpus(monkeypatch, tmp_path):
    monkeypatch.setattr(coverage_audit, "DDD_DIR", str(tmp_path / "DDD"))


def test_without_the_private_folder_the_samples_are_read(no_corpus, capsys):
    before = os.path.exists(os.path.join("scripts", "coverage_report.json"))
    assert coverage_audit.main([]) == 0
    out = capsys.readouterr().out
    assert "C01-G1-C1.ddd" in out and "C01-G22-V2.ddd" in out
    assert "ERROR parsing" not in out
    assert "Detailed report written" not in out
    assert os.path.exists(os.path.join("scripts", "coverage_report.json")) == before


def test_a_folder_without_files_is_an_error_not_a_traceback(no_corpus, tmp_path, capsys):
    assert coverage_audit.main(["--ddd-dir", str(tmp_path / "missing")]) == 1
    assert "No DDD files found" in capsys.readouterr().out
