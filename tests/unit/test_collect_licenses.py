"""LICENCES: the frozen bundle ships the licence of everything it contains.

``scripts/collect_licenses.py`` writes the folder ``build.spec`` bundles as
``licenses/``: the project LICENSE, the licence files of every runtime Python
distribution (the dependency closure of cryptography, openpyxl, reportlab and
tkinterdnd2, development tools excluded), CPython, Tcl and Tk, the PDF font and
a THIRD_PARTY_NOTICES.txt index. A component without a licence file must stop
the build, naming the component.

The collector is run for real against this environment. The failure is
simulated with a real ``*.dist-info`` on the search path that shadows an
installed distribution and has no licence file; importlib.metadata itself is
not mocked.
"""
from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "collect_licenses.py"
SPEC = ROOT / "build.spec"

# What the runtime closure is made of in every supported environment
# (typing_extensions joins it on Python 3.10 only, through cryptography).
EXPECTED_DISTRIBUTIONS = {"cryptography", "cffi", "pycparser", "openpyxl", "et-xmlfile",
                          "reportlab", "pillow", "charset-normalizer", "tkinterdnd2"}
DEV_TOOLS = {"pytest", "pyinstaller", "pyinstaller-hooks-contrib", "altgraph", "ruff",
             "mypy", "pluggy", "iniconfig", "pygments", "setuptools"}


def _load():
    spec = importlib.util.spec_from_file_location("collect_licenses", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("collect_licenses", module)
    spec.loader.exec_module(module)
    return module


collect_licenses = _load()


@pytest.fixture(scope="module")
def collected(tmp_path_factory):
    """Run the collector as build.spec does: a child process, exit status checked."""
    out = tmp_path_factory.mktemp("bundle") / "licenses"
    result = subprocess.run([sys.executable, str(SCRIPT), "--out", str(out)],
                            capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    return out, (out / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8")


def _entries(index: str) -> dict[str, list[str]]:
    """Component name -> its block of lines in THIRD_PARTY_NOTICES.txt."""
    entries: dict[str, list[str]] = {}
    current = None
    for line in index.splitlines()[6:]:
        if line and not line.startswith(" "):
            current = line
            entries[current] = []
        elif line and current:
            entries[current].append(line.strip())
    return entries


def _files(block: list[str]) -> list[str]:
    files = []
    for line in block:
        if line.startswith("Files:"):
            line = line[len("Files:"):].strip()
        elif ":" in line.split()[0]:
            continue
        files.append(line)
    return files


def test_project_licence_is_shipped(collected):
    out, index = collected
    assert (out / "TachoReader" / "LICENSE").read_bytes() == (ROOT / "LICENSE").read_bytes()
    assert "Licence: MIT" in _entries(index)["DDD Tachograph Reader (TachoReader)"]


def test_every_runtime_distribution_has_its_licence(collected):
    out, index = collected
    entries = _entries(index)
    dists, problems = collect_licenses.runtime_distributions()
    assert problems == []
    names = {collect_licenses.normalize(d.metadata["Name"]) for d in dists}
    assert EXPECTED_DISTRIBUTIONS <= names
    assert not names & DEV_TOOLS, "a development tool leaked into the runtime set"
    for dist in dists:
        block = entries[dist.metadata["Name"]]
        assert f"Version: {dist.version}" in block
        files = _files(block)
        assert files and files != ["(none)"], dist.metadata["Name"]
        for name in files:
            assert (out / name).is_file() and (out / name).stat().st_size > 0, name


def test_cpython_tcl_and_tk_licences_are_shipped(collected):
    out, index = collected
    entries = _entries(index)
    cpython = out / "CPython" / "LICENSE.txt"
    assert "PYTHON SOFTWARE FOUNDATION LICENSE" in cpython.read_text(encoding="utf-8", errors="replace")
    for which in ("Tcl", "Tk"):
        files = _files(entries[which])
        assert len(files) == 1 and files[0].startswith(f"{which}/"), files
        text = " ".join((out / files[0]).read_text(encoding="utf-8", errors="replace").split())
        assert collect_licenses._TCLTK_START in text, which


def test_icons_are_listed_without_an_invented_licence(collected):
    _, index = collected
    block = _entries(index)["Interface icons and application icon"]
    assert "Licence: not yet stated; to be confirmed by the maintainer" in block
    assert "Files:   (none)" in block


def test_index_has_no_build_machine_path(collected):
    _, index = collected
    assert str(Path.home()) not in index
    assert sys.prefix not in index and sys.base_prefix not in index


def _shadow(site: Path, name: str, version: str) -> None:
    """A real, installed-looking dist-info with no licence file."""
    info = site / f"{name}-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8")
    (info / "RECORD").write_text(
        f"{info.name}/METADATA,,\n{info.name}/RECORD,,\n", encoding="utf-8")


@pytest.mark.parametrize("name", ["tkinterdnd2", "et_xmlfile"])
def test_distribution_without_licence_fails_naming_it(tmp_path, name):
    """A top-level package and a dependency reached only through openpyxl."""
    site = tmp_path / "site"
    _shadow(site, name, "9.9.9")
    out = tmp_path / "licenses"
    with pytest.raises(collect_licenses.LicenceError) as failure:
        collect_licenses.collect(out, path=[str(site), *sys.path])
    assert any(p.startswith(f"{name} 9.9.9: no licence file") for p in failure.value.problems)
    assert not out.exists(), "a failed run must not leave a licence folder behind"


def test_command_line_exits_nonzero_naming_the_component(tmp_path):
    """The exit status build.spec checks, with the shadowing dist on sys.path."""
    site = tmp_path / "site"
    _shadow(site, "tkinterdnd2", "9.9.9")
    out = tmp_path / "licenses"
    code = ("import runpy, sys; site = sys.argv.pop(1); sys.argv[0] = sys.argv.pop(1); "
            "sys.path.insert(0, site); runpy.run_path(sys.argv[0], run_name='__main__')")
    result = subprocess.run([sys.executable, "-I", "-c", code, str(site), str(SCRIPT), "--out", str(out)],
                            capture_output=True, text=True, timeout=300)
    assert result.returncode != 0
    assert "tkinterdnd2 9.9.9: no licence file" in result.stderr
    assert not out.exists()


def test_missing_runtime_package_fails(tmp_path):
    dists, problems = collect_licenses.runtime_distributions(("no-such-package-xyz",))
    assert dists == []
    assert problems == ["no-such-package-xyz: not installed (required by runtime package)"]


@pytest.mark.parametrize("marker, expected", [
    ('platform_python_implementation != "PyPy"', True),
    ('python_full_version < "3.0"', False),
    ('extra == "ssh"', False),
    ('(sys_platform == "linux" or sys_platform == "darwin") and extra == "tests"', False),
    ('python_version >= "3.10" and implementation_name == "cpython"', True),
    ("python_version ~= '3.0'", True),
])
def test_marker_evaluation(marker, expected):
    assert collect_licenses.marker_applies(marker) is expected


def test_tcl_and_tk_terms_are_told_apart_in_a_combined_licence():
    """python.org Windows builds append both texts to CPython's LICENSE.txt."""
    tcl = (ROOT / "scripts" / "licenses" / "tcl8.6-license.terms").read_text(encoding="utf-8")
    tk = tcl.replace("ActiveState\nCorporation and other parties.",
                     "ActiveState\nCorporation, Apple Inc. and other parties.")
    assert tk != tcl
    combined = "PSF LICENSE\r\n\r\n" + tk.replace("\n", "\r\n") + "\r\n" + tcl.replace("\n", "\r\n")
    assert collect_licenses._extract_tcltk_terms(combined, "Tcl") == tcl
    assert collect_licenses._extract_tcltk_terms(combined, "Tk") == tk


def test_build_spec_bundles_the_licence_folder():
    text = SPEC.read_text(encoding="utf-8")
    assert '"collect_licenses.py"' in text
    destinations = [
        node.args[0].elts[1].value
        for node in ast.walk(ast.parse(text))
        if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "append"
        and node.args and isinstance(node.args[0], ast.Tuple)
        and isinstance(node.args[0].elts[1], ast.Constant)
    ]
    assert "licenses" in destinations
