"""No tracked text file ends with a blank line.

``git am`` and ``git diff --check`` report "new blank line at EOF"; a patch
that carries one fails the review's whitespace check, so the tree keeps none.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TEXT_SUFFIXES = {".py", ".md", ".po", ".txt", ".yml", ".yaml", ".toml", ".cfg",
                 ".ini", ".json", ".spec", ".sh", ".xml", ".desktop", ".in"}


def _tracked_text_files():
    if shutil.which("git") is None or not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    names = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True,
                           capture_output=True).stdout.decode().split("\0")
    return [ROOT / name for name in names if Path(name).suffix in TEXT_SUFFIXES]


def test_no_tracked_text_file_ends_with_a_blank_line():
    offenders = [str(path.relative_to(ROOT)) for path in _tracked_text_files()
                 if path.is_file() and path.read_bytes().endswith(b"\n\n")]
    assert offenders == []
