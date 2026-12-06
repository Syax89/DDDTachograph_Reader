#!/usr/bin/env python3
"""Collect the licence texts the frozen bundle must ship.

``build.spec`` runs this at spec time and bundles the output folder as
``licenses/`` at the bundle root (the Flatpak copies ``dist/TachoReader``
verbatim, the macOS ``.app`` gets it through COLLECT/BUNDLE). The folder holds:

* the project's own ``LICENSE`` (MIT);
* the licence files of every bundled runtime Python distribution, taken from
  its installed ``*.dist-info`` (``LICEN[CS]E*``, ``COPYING*``, ``NOTICE*``,
  ``AUTHORS*`` and everything under ``licenses/``). The set is the dependency
  closure of :data:`RUNTIME_PACKAGES`; extras are never followed and
  requirements whose environment marker does not apply are skipped, so
  development tools (pytest, PyInstaller, Ruff, Mypy) are not included;
* the CPython licence (``LICENSE.txt`` in the stdlib directory or
  ``sys.base_prefix``);
* the Tcl and Tk licences, found through tkinter (see :func:`_tcl_tk_licence`);
* the licence of the bundled PDF font (``assets/fonts``);
* best effort, Linux only: for the shared libraries PyInstaller bundles
  (``--binaries``, the source paths of ``a.binaries``), the Debian/Ubuntu
  package that owns each one (``dpkg -S``) and its
  ``/usr/share/doc/<package>/copyright``, as ``system/<package>.copyright``.
  Without dpkg (Windows, macOS) this step only prints a warning;
* ``THIRD_PARTY_NOTICES.txt``, an index of every component, its version, its
  licence and the files copied for it.

A component without a licence file is an error: the script names it and exits
with status 1, so a build cannot silently ship without it. Nothing is written
then. Standard library only; the output never contains an absolute path of the
build machine.

Usage::

    python scripts/collect_licenses.py [--out build/licenses] [--binaries LIST]

``LIST`` is a text file with one bundled binary path per line; build.spec
writes it from ``a.binaries`` after the PyInstaller analysis.
"""
from __future__ import annotations

import argparse
import fnmatch
import importlib.metadata as metadata
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import sysconfig
import tempfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "build" / "licenses"
INDEX_NAME = "THIRD_PARTY_NOTICES.txt"

# Top-level runtime packages: requirements.txt minus the development tools.
# build.spec bundles these (hiddenimports) and whatever they import.
RUNTIME_PACKAGES = ("cryptography", "openpyxl", "reportlab", "tkinterdnd2")

LICENCE_PATTERNS = ("LICEN[CS]E*", "COPYING*", "NOTICE*", "AUTHORS*")

# Tcl 8.6 does not install its license.terms with its library (neither the
# Unix nor the Windows makefile copies it), and the python.org macOS framework
# ships none for Tcl. This is the file from the tcl8.6.16 source distribution,
# copied verbatim; it is used only for a Tcl 8.6 that left no licence anywhere
# else, and the index says so.
VENDORED_TCL = ROOT / "scripts" / "licenses" / "tcl8.6-license.terms"

# The opening words of the Tcl and Tk licence texts. Tk's list of copyright
# holders adds "Apple Inc.", which tells the two apart inside a combined file.
_TCLTK_START = "This software is copyrighted by the Regents of the University of California"
_TCLTK_END = "terms specified in this license."


class LicenceError(Exception):
    """One or more components have no licence file."""

    def __init__(self, problems: list[str]):
        super().__init__("\n".join(problems))
        self.problems = problems


@dataclass
class Component:
    name: str
    version: str
    licence: str
    files: list[str] = field(default_factory=list)  # paths inside the output folder
    note: str = ""


# ── environment markers (PEP 508), standard library only ─────────────────────

def _marker_environment() -> dict[str, str]:
    impl = sys.implementation
    iv = impl.version
    impl_version = f"{iv.major}.{iv.minor}.{iv.micro}"
    if iv.releaselevel != "final":
        impl_version += iv.releaselevel[0] + str(iv.serial)
    return {
        "os_name": os.name,
        "sys_platform": sys.platform,
        "platform_machine": platform.machine(),
        "platform_python_implementation": platform.python_implementation(),
        "platform_release": platform.release(),
        "platform_system": platform.system(),
        "platform_version": platform.version(),
        "python_version": ".".join(platform.python_version_tuple()[:2]),
        "python_full_version": platform.python_version(),
        "implementation_name": impl.name,
        "implementation_version": impl_version,
        "extra": "",  # extras are never requested
    }


_TOKEN = re.compile(r"""\s*(?:
    (?P<paren>[()])
  | (?P<str>'[^']*'|"[^"]*")
  | (?P<op>===|==|!=|<=|>=|~=|<|>|not\s+in\b|in\b)
  | (?P<bool>and\b|or\b)
  | (?P<var>[A-Za-z_][A-Za-z0-9_.]*)
)""", re.VERBOSE)


def _release(text: str) -> tuple[int, ...] | None:
    match = re.fullmatch(r"\s*v?(\d+(?:\.\d+)*)(?:[-_.]?[A-Za-z].*)?\s*", text)
    return tuple(int(p) for p in match.group(1).split(".")) if match else None


def _compare(left: str, op: str, right: str) -> bool:
    op = " ".join(op.split())
    if op == "in":
        return left in right
    if op == "not in":
        return left not in right
    if op == "===":
        return left == right
    lv, rv = _release(left), _release(right)
    if lv is None or rv is None:
        if op == "==":
            return left == right
        if op == "!=":
            return left != right
        raise ValueError(f"cannot compare {left!r} {op} {right!r}")
    width = max(len(lv), len(rv))
    lp, rp = lv + (0,) * (width - len(lv)), rv + (0,) * (width - len(rv))
    if op == "~=":
        return lp >= rp and lv[:len(rv) - 1] == rv[:len(rv) - 1]
    return {"==": lp == rp, "!=": lp != rp, "<": lp < rp, "<=": lp <= rp,
            ">": lp > rp, ">=": lp >= rp}[op]


def marker_applies(marker: str, env: dict[str, str] | None = None) -> bool:
    """Evaluate a PEP 508 environment marker for this interpreter, no extras."""
    env = _marker_environment() if env is None else env
    tokens: list[tuple[str, str]] = []
    pos = 0
    text = marker.strip()
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if not match or match.end() == pos:
            raise ValueError(f"cannot parse marker {marker!r}")
        kind = match.lastgroup or ""
        tokens.append((kind, match.group(kind)))
        pos = match.end()
        while pos < len(text) and text[pos].isspace():
            pos += 1

    def value(i: int) -> tuple[str, int]:
        kind, tok = tokens[i]
        if kind == "str":
            return tok[1:-1], i + 1
        if kind == "var" and tok in env:
            return env[tok], i + 1
        raise ValueError(f"unknown marker value {tok!r} in {marker!r}")

    def atom(i: int) -> tuple[bool, int]:
        if tokens[i] == ("paren", "("):
            result, i = disjunction(i + 1)
            if i >= len(tokens) or tokens[i] != ("paren", ")"):
                raise ValueError(f"unbalanced parentheses in {marker!r}")
            return result, i + 1
        left, i = value(i)
        if i >= len(tokens) or tokens[i][0] != "op":
            raise ValueError(f"missing operator in {marker!r}")
        op = tokens[i][1]
        right, i = value(i + 1)
        return _compare(left, op, right), i

    def conjunction(i: int) -> tuple[bool, int]:
        result, i = atom(i)
        while i < len(tokens) and tokens[i] == ("bool", "and"):
            other, i = atom(i + 1)
            result = result and other
        return result, i

    def disjunction(i: int) -> tuple[bool, int]:
        result, i = conjunction(i)
        while i < len(tokens) and tokens[i] == ("bool", "or"):
            other, i = conjunction(i + 1)
            result = result or other
        return result, i

    try:
        result, end = disjunction(0)
    except IndexError:
        raise ValueError(f"incomplete marker {marker!r}") from None
    if end != len(tokens):
        raise ValueError(f"trailing text in marker {marker!r}")
    return result


# ── Python distributions ──────────────────────────────────────────────────────

def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirement_name(requirement: str) -> tuple[str, str]:
    """``(name, marker)`` of a Requires-Dist line; extras are dropped."""
    spec, _, marker = requirement.partition(";")
    match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", spec)
    if not match:
        raise ValueError(f"cannot parse requirement {requirement!r}")
    return match.group(1), marker.strip()


def runtime_distributions(packages=RUNTIME_PACKAGES, path: list[str] | None = None,
                          ) -> tuple[list[metadata.Distribution], list[str]]:
    """The installed distributions in the runtime dependency closure.

    Returns the distributions (sorted by name) and the problems met: a package
    that is required here but not installed, or a requirement that cannot be
    read. ``path`` is the search path (``sys.path`` when None).
    """
    installed: dict[str, metadata.Distribution] = {}
    search = sys.path if path is None else path
    for candidate in metadata.distributions(path=list(search)):
        candidate_name = _field(candidate, "Name")
        if candidate_name:
            installed.setdefault(normalize(candidate_name), candidate)  # first on the path wins

    env = _marker_environment()
    problems: list[str] = []
    found: dict[str, metadata.Distribution] = {}
    queue = [(name, "runtime package") for name in packages]
    while queue:
        name, wanted_by = queue.pop(0)
        key = normalize(name)
        if key in found:
            continue
        dist = installed.get(key)
        if dist is None:
            problems.append(f"{name}: not installed (required by {wanted_by})")
            continue
        found[key] = dist
        for requirement in dist.requires or []:
            try:
                dep, marker = _requirement_name(requirement)
                if marker and not marker_applies(marker, env):
                    continue
            except ValueError as exc:
                problems.append(f"{_field(dist, 'Name')}: {exc}")
                continue
            queue.append((dep, _field(dist, "Name")))
    return [found[k] for k in sorted(found)], problems


def _field(dist: metadata.Distribution, key: str) -> str:
    """A metadata field, or "" when absent (``[]`` may raise on newer Pythons)."""
    values = dist.metadata.get_all(key) or []
    return str(values[0]).strip() if values else ""


def _licence_name(dist: metadata.Distribution) -> str:
    expression = _field(dist, "License-Expression")
    if expression:
        return expression
    classifiers = [c.split("::")[-1].strip() for c in dist.metadata.get_all("Classifier") or []
                   if c.startswith("License ::")]
    if classifiers:
        return "; ".join(classifiers)
    text = _field(dist, "License")
    if text and "\n" not in text and len(text) <= 80:
        return text
    return "see the licence files"


def _is_licence_file(parts: tuple[str, ...]) -> bool:
    if len(parts) < 2 or not parts[0].endswith(".dist-info"):
        return False
    if parts[1] == "licenses" and len(parts) > 2:
        return True
    name = parts[-1].upper()
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in LICENCE_PATTERNS)


def _collect_distribution(dist: metadata.Distribution, out: Path) -> tuple[Component, str | None]:
    name = _field(dist, "Name")
    component = Component(name, dist.version, _licence_name(dist), note="Python package")
    folder = PurePosixPath("python") / f"{name}-{dist.version}"
    for entry in sorted(dist.files or [], key=str):
        parts = PurePosixPath(str(entry)).parts
        if not _is_licence_file(parts):
            continue
        source = Path(str(entry.locate()))
        if not source.is_file():
            continue
        dest = folder.joinpath(*parts[1:])
        _copy(source, out, dest)
        component.files.append(str(dest))
    if not component.files:
        return component, (f"{name} {dist.version}: no licence file in its dist-info "
                           f"(looked for {', '.join(LICENCE_PATTERNS)} and licenses/)")
    return component, None


# ── CPython, Tcl/Tk, project files ────────────────────────────────────────────

def _copy(source: Path, out: Path, dest: PurePosixPath) -> None:
    target = out.joinpath(*dest.parts)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def _write(out: Path, dest: PurePosixPath, text: str) -> None:
    target = out.joinpath(*dest.parts)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")


def cpython_licence_file() -> Path | None:
    for folder in (sysconfig.get_paths()["stdlib"], sys.base_prefix):
        candidate = Path(folder) / "LICENSE.txt"
        if candidate.is_file():
            return candidate
    return None


_TCL_PROBE = r"""
import json, tkinter, _tkinter
info = {"tk_version": _tkinter.TK_VERSION}
tcl = tkinter.Tcl()
info["tcl_library"] = str(tcl.eval("info library"))
info["tcl_version"] = str(tcl.eval("info patchlevel"))
try:
    info["tk_version"] = str(tcl.eval("package require Tk"))
    info["tk_library"] = str(tcl.getvar("tk_library"))
    tcl.eval("destroy .")
except tkinter.TclError as exc:
    info["tk_error"] = str(exc)
print(json.dumps(info))
"""


def tcl_tk_info() -> dict[str, str]:
    """Library directories and versions of the Tcl/Tk that tkinter loads.

    Asked in a child interpreter so that loading Tk never touches the caller
    (pytest, PyInstaller). Without a display Tk cannot load; its library is
    then the ``tk<version>`` folder beside the Tcl library, where every
    standard layout (Debian/Ubuntu, python.org Windows and macOS) puts it.
    """
    result = subprocess.run([sys.executable, "-I", "-c", _TCL_PROBE],
                            capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise RuntimeError(f"tkinter is not usable: {result.stderr.strip()}")
    info = json.loads(result.stdout)
    if not info.get("tk_library"):
        sibling = Path(info["tcl_library"]).parent / f"tk{info['tk_version']}"
        if (sibling / "tk.tcl").is_file():
            info["tk_library"] = str(sibling)
            text = (sibling / "tk.tcl").read_text(encoding="utf-8", errors="replace")
            exact = re.search(r"package require -exact Tk\s+(\S+)", text)
            if exact:
                info["tk_version"] = exact.group(1)
    return info


def _extract_tcltk_terms(text: str, which: str) -> str | None:
    """The Tcl or Tk licence text inside a combined file (CPython on Windows)."""
    flat = " ".join(text.split())
    for start in [m.start() for m in re.finditer(re.escape(_TCLTK_START), flat)]:
        end = flat.find(_TCLTK_END, start)
        if end < 0:
            continue
        holders = flat[start:flat.find("and other parties", start)]
        if ("Apple Inc" in holders) == (which == "Tk"):
            # Locate the same span in the original text to keep its layout.
            words = flat[start:end + len(_TCLTK_END)].split()
            pattern = r"\s+".join(re.escape(w) for w in words)
            match = re.search(pattern, text)
            if match:
                return match.group(0).replace("\r\n", "\n") + "\n"
    return None


def _tcl_tk_licence(which: str, library: str | None, version: str, out: Path) -> tuple[Component, str | None]:
    """Find the Tcl or Tk licence, in this order:

    1. ``license.terms`` in the library directory found through tkinter (or,
       for Tk, in its ``demos`` folder, where the python.org macOS build has it);
    2. the section of the CPython ``LICENSE.txt`` that carries it (python.org
       Windows builds append the Tcl and Tk terms there);
    3. the Debian/Ubuntu package copyright file of the system library
       (``/usr/share/doc/lib<tcl|tk><x.y>/copyright``), which carries the terms;
    4. Tcl 8.6 only: the copy of Tcl's license.terms kept in this repository.
    """
    key = which.lower()
    component = Component(which, version, "TCL (Tcl/Tk License)")
    dest = PurePosixPath(which) / "license.terms"
    candidates: list[tuple[Path, str]] = []
    if library:
        candidates.append((Path(library) / "license.terms", f"license.terms of the {which} library directory"))
        if which == "Tk":
            candidates.append((Path(library) / "demos" / "license.terms", "license.terms of the Tk demos folder"))
    for candidate, origin in candidates:
        if candidate.is_file():
            _copy(candidate, out, dest)
            component.files.append(str(dest))
            component.note = f"from the {origin}"
            return component, None
    cpython = cpython_licence_file()
    if cpython:
        section = _extract_tcltk_terms(cpython.read_text(encoding="utf-8", errors="replace"), which)
        if section:
            _write(out, dest, section)
            component.files.append(str(dest))
            component.note = "extracted from the CPython LICENSE.txt, which carries it"
            return component, None
    major_minor = ".".join(version.split(".")[:2])
    debian = Path("/usr/share/doc") / f"lib{key}{major_minor}" / "copyright"
    if debian.is_file() and _TCLTK_START in " ".join(debian.read_text(encoding="utf-8", errors="replace").split()):
        dest = PurePosixPath(which) / "copyright"
        _copy(debian, out, dest)
        component.files.append(str(dest))
        component.note = f"from the system package's copyright file (lib{key}{major_minor})"
        return component, None
    if which == "Tcl" and major_minor == "8.6" and VENDORED_TCL.is_file():
        _copy(VENDORED_TCL, out, dest)
        component.files.append(str(dest))
        component.note = ("the installed Tcl ships no licence file; this is Tcl 8.6's "
                          "license.terms, kept in the project repository")
        return component, None
    where = f"in {library}" if library else "(library directory not found)"
    return component, f"{which} {version}: no license.terms {where} nor any fallback"


def project_version() -> str:
    text = (ROOT / "core" / "utils" / "version.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
    return match.group(1) if match else "unknown"


def font_version(path: Path) -> str:
    """The version string (name ID 5) of a TrueType font, or ``unknown``."""
    try:
        data = path.read_bytes()
        (num_tables,) = struct.unpack_from(">H", data, 4)
        for i in range(num_tables):
            tag, _, offset, _ = struct.unpack_from(">4sIII", data, 12 + 16 * i)
            if tag != b"name":
                continue
            _, count, strings = struct.unpack_from(">HHH", data, offset)
            for j in range(count):
                pid, eid, _, nid, length, off = struct.unpack_from(">HHHHHH", data, offset + 6 + 12 * j)
                if nid != 5:
                    continue
                raw = data[offset + strings + off: offset + strings + off + length]
                text = raw.decode("utf-16-be") if pid in (0, 3) else raw.decode("latin-1")
                return text.replace("Version", "").strip() or "unknown"
    except (OSError, struct.error, UnicodeDecodeError):
        pass
    return "unknown"


# ── system shared libraries (Linux, best effort) ─────────────────────────────

def _warn(message: str) -> None:
    print(f"collect_licenses: warning: {message}", file=sys.stderr)


def _path_variants(path: str) -> list[str]:
    """The path, its real path, and their /lib <-> /usr/lib twins.

    On a merged-/usr system dpkg may have recorded either spelling.
    """
    variants: list[str] = []
    for candidate in (path, os.path.realpath(path)):
        twins = [candidate]
        for short, long in (("/lib/", "/usr/lib/"), ("/lib64/", "/usr/lib64/")):
            if candidate.startswith(long):
                twins.append(short + candidate[len(long):])
            elif candidate.startswith(short):
                twins.append(long + candidate[len(short):])
        variants.extend(t for t in twins if t not in variants)
    return variants


def dpkg_owners(paths: list[str], dpkg: str) -> dict[str, str]:
    """Map each path ``dpkg -S`` knows to its package (architecture dropped)."""
    candidates = sorted({v for p in paths for v in _path_variants(p)})
    if not candidates:
        return {}
    result = subprocess.run([dpkg, "-S", *candidates], capture_output=True, text=True,
                            timeout=120, env={**os.environ, "LC_ALL": "C"})
    found: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if line.startswith("diversion "):
            continue
        packages, sep, owned = line.partition(": ")
        if sep and owned.startswith("/"):
            found[owned.strip()] = packages.split(",")[0].strip().split(":")[0]
    owners: dict[str, str] = {}
    for path in paths:
        for variant in _path_variants(path):
            if variant in found:
                owners[path] = found[variant]
                break
    return owners


def _package_versions(packages: list[str], dpkg: str) -> dict[str, str]:
    query = shutil.which("dpkg-query") or dpkg  # dpkg -W forwards to dpkg-query
    result = subprocess.run([query, "-W", "-f=${Package}\t${Version}\n", *packages],
                            capture_output=True, text=True, timeout=120)
    versions: dict[str, str] = {}
    for line in result.stdout.splitlines():
        name, _, version = line.partition("\t")
        versions[name.split(":")[0]] = version.strip()
    return versions


def _copyright_licences(text: str) -> str:
    """The ``License:`` short names of a machine-readable (DEP-5) copyright file.

    They cover the whole source package, build tools included, so they are
    reported as what the file lists, not as the licence of the library alone.
    """
    if not re.match(r"\s*Format:", text):
        return "see the copyright file"
    names: list[str] = []
    for match in re.finditer(r"^License:[ \t]*(\S[^\n]*)$", text, re.MULTILINE):
        name = match.group(1).strip()
        if name not in names:
            names.append(name)
    if not names:
        return "see the copyright file"
    shown = "; ".join(names[:6])
    if len(names) > 6:
        shown += f"; ... ({len(names)} in total)"
    return f"copyright file lists: {shown}"


def _is_python_package_file(path: str) -> bool:
    parts = Path(path).parts
    return "site-packages" in parts or "dist-packages" in parts


def _under(path: str, prefix: str) -> bool:
    try:
        Path(os.path.realpath(path)).relative_to(os.path.realpath(prefix))
    except ValueError:
        return False
    return True


def system_libraries(binaries: list[str], out: Path, warn=_warn) -> list[Component]:
    """Copy the Debian/Ubuntu copyright file of every package owning a bundled binary.

    Best effort: never raises for a missing dpkg or copyright file, warns instead.
    Binaries inside a Python distribution are covered by that distribution's
    licence files, and binaries of a Python that no package owns (python.org,
    actions/setup-python) by the CPython licence.
    """
    if not binaries:
        return []
    dpkg = shutil.which("dpkg")
    if dpkg is None:
        warn("dpkg not found: the licences of the bundled system shared libraries "
             "were not collected (expected on Windows and macOS)")
        return []
    try:
        owners = dpkg_owners(binaries, dpkg)
    except (OSError, subprocess.SubprocessError) as exc:
        warn(f"dpkg -S failed ({exc}); system library licences not collected")
        return []

    by_package: dict[str, list[str]] = {}
    untraced: list[str] = []
    for path in binaries:
        if path in owners:
            by_package.setdefault(owners[path], []).append(os.path.basename(path))
        elif not (_is_python_package_file(path) or _under(path, sys.base_prefix)):
            untraced.append(os.path.basename(path))
    if untraced:
        warn("no package owns these bundled libraries, so no licence was collected "
             f"for them: {', '.join(sorted(set(untraced)))}")

    versions = _package_versions(sorted(by_package), dpkg) if by_package else {}
    components: list[Component] = []
    for package in sorted(by_package):
        names = sorted(set(by_package[package]))
        shown = ", ".join(names) if len(names) <= 4 else f"{len(names)} files, e.g. {', '.join(names[:3])}"
        component = Component(f"{package} (system package)", versions.get(package, "unknown"),
                              "see the copyright file",
                              note=f"Debian/Ubuntu package of the build machine; bundled: {shown}")
        source = Path("/usr/share/doc") / package / "copyright"
        if source.is_file():
            dest = PurePosixPath("system") / f"{package}.copyright"
            _copy(source, out, dest)
            component.files.append(str(dest))
            component.licence = _copyright_licences(source.read_text(encoding="utf-8", errors="replace"))
        else:
            warn(f"{package}: no /usr/share/doc/{package}/copyright on this machine")
        components.append(component)
    return components


# ── main entry points ─────────────────────────────────────────────────────────

def _collect_into(out: Path, packages, path, binaries: list[str] | None = None,
                  warn=_warn) -> list[Component]:
    components: list[Component] = []
    problems: list[str] = []
    version = project_version()

    project = Component("DDD Tachograph Reader (TachoReader)", version, "MIT", note="this application")
    licence = ROOT / "LICENSE"
    if licence.is_file():
        _copy(licence, out, PurePosixPath("TachoReader") / "LICENSE")
        project.files.append("TachoReader/LICENSE")
    else:
        problems.append("DDD Tachograph Reader: the project LICENSE file is missing")
    components.append(project)

    dists, dist_problems = runtime_distributions(packages, path)
    problems.extend(dist_problems)
    for dist in dists:
        component, problem = _collect_distribution(dist, out)
        components.append(component)
        if problem:
            problems.append(problem)

    python = Component("CPython", platform.python_version(), "PSF-2.0 (Python Software Foundation License)",
                       note="the Python interpreter and standard library")
    cpython = cpython_licence_file()
    if cpython:
        _copy(cpython, out, PurePosixPath("CPython") / "LICENSE.txt")
        python.files.append("CPython/LICENSE.txt")
    else:
        problems.append(f"CPython {python.version}: no LICENSE.txt in the stdlib directory nor in sys.base_prefix")
    components.append(python)

    try:
        info = tcl_tk_info()
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as exc:
        problems.append(f"Tcl/Tk: {exc}")
    else:
        for which in ("Tcl", "Tk"):
            component, problem = _tcl_tk_licence(
                which, info.get(f"{which.lower()}_library"), info[f"{which.lower()}_version"], out)
            components.append(component)
            if problem:
                problems.append(problem)

    font = ROOT / "assets" / "fonts" / "DejaVuSans.ttf"
    if font.is_file():
        dejavu = Component("DejaVu Sans font", font_version(font),
                           "Bitstream Vera Fonts licence and Arev Fonts licence; DejaVu changes public domain",
                           note="assets/fonts/DejaVuSans.ttf, used by the PDF export")
        font_licence = font.with_name("DejaVuSans.LICENSE")
        if font_licence.is_file():
            _copy(font_licence, out, PurePosixPath("DejaVuSans") / "DejaVuSans.LICENSE")
            dejavu.files.append("DejaVuSans/DejaVuSans.LICENSE")
        else:
            problems.append("DejaVu Sans font: assets/fonts/DejaVuSans.LICENSE is missing")
        components.append(dejavu)

    components.extend(system_libraries(binaries or [], out, warn))

    # assets/icons/README.md is the designer's note for a set commissioned for
    # this project; no author or licence is written anywhere, so none is
    # claimed here until the maintainer states it.
    components.append(Component(
        "Interface icons and application icon", version,
        "not yet stated; to be confirmed by the maintainer",
        note=("made for this project (assets/icons/png, AppIcons); their author "
              "and licence are not written down yet")))

    if problems:
        raise LicenceError(problems)
    _write(out, PurePosixPath(INDEX_NAME), render_index(components, version))
    return components


def render_index(components: list[Component], version: str) -> str:
    title = f"DDD Tachograph Reader {version} - third-party notices"
    lines = [title, "=" * len(title), "",
             "This folder holds the licence texts of the software shipped in this",
             "package. Each entry names a component, its version, its licence and",
             "the files of this folder that carry the licence text.", ""]
    for c in components:
        lines.append(c.name)
        lines.append(f"  Version: {c.version}")
        lines.append(f"  Licence: {c.licence}")
        if c.note:
            lines.append(f"  Note:    {c.note}")
        files = c.files or ["(none)"]
        lines.append(f"  Files:   {files[0]}")
        lines.extend(f"           {f}" for f in files[1:])
        lines.append("")
    return "\n".join(lines)


def collect(out: Path, packages=RUNTIME_PACKAGES, path: list[str] | None = None,
            binaries: list[str] | None = None, warn=_warn) -> list[Component]:
    """Write the licence folder to ``out``; raise :class:`LicenceError` if incomplete.

    Everything is assembled in a temporary folder beside ``out`` and moved in
    place only when complete, so a failed run never leaves a partial folder.
    ``out`` is replaced only if it is empty or was written by this script.
    ``binaries`` are the bundled shared libraries (see :func:`system_libraries`).
    """
    out = Path(out).resolve()
    if out.exists() and any(out.iterdir()) and not (out / INDEX_NAME).is_file():
        raise LicenceError([f"{out} exists and was not written by collect_licenses.py; refusing to replace it"])
    out.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".licenses-", dir=out.parent))
    try:
        components = _collect_into(staging, packages, path, binaries, warn)
        if out.exists():
            shutil.rmtree(out)
        staging.rename(out)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return components


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT,
                        help="output folder (default: build/licenses)")
    parser.add_argument("--binaries", type=Path,
                        help="file listing the bundled shared libraries, one path per line")
    args = parser.parse_args(argv)
    binaries = None
    if args.binaries:
        lines = args.binaries.read_text(encoding="utf-8").splitlines()
        binaries = [line.strip() for line in lines if line.strip()]
    try:
        components = collect(args.out, binaries=binaries)
    except LicenceError as exc:
        for problem in exc.problems:
            print(f"collect_licenses: error: {problem}", file=sys.stderr)
        print("collect_licenses: no licence folder written", file=sys.stderr)
        return 1
    print(f"collect_licenses: {len(components)} components written to {args.out}")
    for c in components:
        print(f"  {c.name} {c.version}: {c.licence} ({len(c.files)} file(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
