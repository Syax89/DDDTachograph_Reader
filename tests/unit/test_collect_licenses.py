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

On Linux the collector also copies the Debian/Ubuntu copyright file of every
system package a bundled shared library comes from (best effort: without dpkg
it warns and goes on), and build.spec excludes readline, whose libreadline is
GPL.
"""
from __future__ import annotations

import ast
import importlib.util
import shutil
import subprocess
import sys
import types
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


def test_icons_carry_the_project_licence(collected):
    _, index = collected
    block = _entries(index)["Interface icons and application icon"]
    assert "Licence: MIT, the same licence as the application (see TachoReader/LICENSE)" in block
    assert "to be confirmed" not in index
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


def _spec_list(keyword: str) -> list[str]:
    """A list literal passed as ``keyword=`` in build.spec."""
    for node in ast.walk(ast.parse(SPEC.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == keyword and isinstance(kw.value, ast.List):
                    return [str(e.value) for e in kw.value.elts if isinstance(e, ast.Constant)]
    raise AssertionError(f"build.spec has no {keyword}= list")


def test_build_spec_excludes_readline():
    """readline links the GPL libreadline/libhistory: an MIT bundle must not carry it."""
    assert "readline" in _spec_list("excludes")


def _libc_path() -> str | None:
    """The C library this process really loaded (Linux), from /proc/self/maps."""
    try:
        maps = Path("/proc/self/maps").read_text(encoding="utf-8")
    except OSError:
        return None
    for line in maps.splitlines():
        path = line.split()[-1]
        if Path(path).name.startswith("libc.so"):
            return path
    return None


def test_system_libraries_warn_without_dpkg(tmp_path, monkeypatch):
    """Windows and macOS have no dpkg: a warning, never a failure."""
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    warnings: list[str] = []
    components = collect_licenses.system_libraries(["/usr/lib/libexample.so.1"], tmp_path, warnings.append)
    assert components == []
    assert len(warnings) == 1 and warnings[0].startswith("dpkg not found")


@pytest.mark.skipif(not (sys.platform.startswith("linux") and _libc_path()
                         and shutil.which("dpkg")),
                    reason="needs Linux with dpkg (Debian/Ubuntu)")
def test_system_libraries_copy_the_owning_package_copyright(tmp_path):
    libc = _libc_path()
    assert libc
    owners = collect_licenses.dpkg_owners([libc], shutil.which("dpkg"))
    if libc not in owners:
        pytest.skip("the C library is not owned by a dpkg package here")
    package = owners[libc]
    site_binary = next(p for p in sys.path if "site-packages" in p) + "/example/_ext.so"
    warnings: list[str] = []
    components = collect_licenses.system_libraries([libc, site_binary], tmp_path, warnings.append)
    names = [c.name for c in components]
    assert names == [f"{package} (system package)"]
    assert components[0].files == [f"system/{package}.copyright"]
    copied = tmp_path / "system" / f"{package}.copyright"
    assert copied.read_bytes() == (Path("/usr/share/doc") / package / "copyright").read_bytes()
    assert Path(libc).name in components[0].note
    assert warnings == [], "a binary inside site-packages is covered by its distribution"


def _spec_tree(tmp_path: Path) -> Path:
    """What build.spec reads from its folder, copied into a scratch build folder."""
    shutil.copytree(ROOT / "locale", tmp_path / "locale", ignore=shutil.ignore_patterns("*.mo"))
    shutil.copytree(ROOT / "scripts" / "licenses", tmp_path / "scripts" / "licenses")
    for name in ("compile_translations.py", "collect_licenses.py"):
        shutil.copy(ROOT / "scripts" / name, tmp_path / "scripts" / name)
    shutil.copy(ROOT / "LICENSE", tmp_path / "LICENSE")
    (tmp_path / "core" / "utils").mkdir(parents=True)
    shutil.copy(ROOT / "core" / "utils" / "version.py", tmp_path / "core" / "utils")
    return tmp_path


def test_build_spec_bundles_the_licence_folder(tmp_path, monkeypatch):
    """Run build.spec with PyInstaller stubbed: the collector gets a.binaries and
    every file it writes reaches COLLECT under licenses/."""
    base = _spec_tree(tmp_path)
    libc = _libc_path() or sys.executable
    recorded: dict[str, tuple] = {}

    def analysis(*_args, **_kwargs):
        # The other datas are not under test; a real Analysis would expand them.
        return types.SimpleNamespace(pure=[], zipped_data=[], scripts=[], zipfiles=[],
                                     binaries=[("libc.so.6", libc, "BINARY")], datas=[])

    def stub(name):
        def _record(*args, **_kwargs):
            recorded[name] = args
            return object()
        return _record

    namespace = {name: stub(name) for name in ("PYZ", "EXE", "COLLECT", "BUNDLE")}
    namespace["Analysis"] = analysis
    monkeypatch.chdir(base)
    monkeypatch.syspath_prepend(str(ROOT))
    exec(compile(SPEC.read_text(encoding="utf-8"), "build.spec", "exec"), namespace)

    assert (base / "build" / "bundled-binaries.txt").read_text(encoding="utf-8").split() == [libc]
    collected = recorded["COLLECT"][3]
    targets = {dest.replace("\\", "/"): src for dest, src, kind in collected if kind == "DATA"}
    assert "licenses/THIRD_PARTY_NOTICES.txt" in targets
    assert "licenses/TachoReader/LICENSE" in targets
    licences = base / "build" / "licenses"
    on_disk = {"licenses/" + p.relative_to(licences).as_posix()
               for p in licences.rglob("*") if p.is_file()}
    assert on_disk <= set(targets), "a collected licence file is missing from COLLECT"
