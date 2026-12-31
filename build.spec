# -*- mode: python ; coding: utf-8 -*-
import os
import sys

base_path = os.path.abspath(".")
sys.path.insert(0, base_path)
from core.utils.version import __version__  # noqa: E402 — single version source

# ERCA certificates (needed for signature validation)
certs_path = os.path.join(base_path, "certs")
added_files = []
if os.path.exists(certs_path):
    added_files.append((certs_path, "certs"))

# UI translation catalogs. app/i18n.py looks for <bundle>/locale/<lang>/
# LC_MESSAGES/tacho.mo, so the compiled .mo files (not the .po sources) must be
# bundled: without them the frozen application would silently fall back to
# English for every language. The .mo files are not committed (a binary file
# cannot be merged): every .po is compiled here, into a fresh folder so no
# leftover catalog is bundled, with the repository's own compiler (standard
# library only, the same on the three runners). An invalid catalog, or a
# language of the menu without one, stops the build.
import importlib.util  # noqa: E402
import shutil  # noqa: E402

# Loaded by path: scripts/ is not a package, and an installed distribution
# that ships a top-level "scripts" package must not shadow it.
_compiler_spec = importlib.util.spec_from_file_location(
    "compile_translations", os.path.join(base_path, "scripts", "compile_translations.py"))
_compiler = importlib.util.module_from_spec(_compiler_spec)
_compiler_spec.loader.exec_module(_compiler)

compiled_locale = os.path.join(base_path, "build", "locale")
shutil.rmtree(compiled_locale, ignore_errors=True)
try:
    for mo_file in _compiler.compile_into(compiled_locale, os.path.join(base_path, "locale")):
        lang = os.path.basename(os.path.dirname(os.path.dirname(mo_file)))
        added_files.append((mo_file, os.path.join("locale", lang, "LC_MESSAGES")))
except (_compiler.CatalogError, OSError, UnicodeDecodeError) as exc:
    raise SystemExit(f"build.spec: translation catalogs: {exc}") from exc

# App icons: .ico/.icns for the executables, one PNG for the Tk window icon.
icons_path = os.path.join(base_path, "AppIcons")
win_icon = os.path.join(icons_path, "icon.ico")
mac_icon = os.path.join(icons_path, "icon.icns")
window_png = os.path.join(icons_path, "Assets.xcassets", "AppIcon.appiconset", "256.png")
if os.path.exists(window_png):
    added_files.append((window_png, "AppIcons"))

# Interface icon set (app/icons.py). Only the PNG tree is bundled: the SVG
# masters in assets/icons/svg are the editable source, and Tk cannot read them.
# The set keeps its png/<size>/<name> layout inside the bundle, because that is
# the layout app/icons.py resolves (_MEIPASS/assets/icons/png/<size>/<name>.png).
ui_icons_png = os.path.join(base_path, "assets", "icons", "png")
if os.path.isdir(ui_icons_png):
    added_files.append((ui_icons_png, os.path.join("assets", "icons", "png")))

# PDF fallback font (app/export.py). The report is set in Helvetica and the PDF
# export writes straight text into the paragraph markup, so a character outside
# the standard font's WinAnsi encoding would be drawn as a black square. The one
# character the official manufacturer registry needs and Helvetica lacks (the
# Lithuanian "Ė", U+0116) is drawn with this bundled face instead — never with a
# font the reader's machine happens to have. app/export.py resolves it as
# <bundle>/assets/fonts/DejaVuSans.ttf, so the directory keeps its layout; the
# font's upstream licence ships beside it, as the Bitstream Vera licence requires.
ui_fonts = os.path.join(base_path, "assets", "fonts")
if os.path.isdir(ui_fonts):
    added_files.append((ui_fonts, os.path.join("assets", "fonts")))

# Time zone database (the weeks of the 561 analysis may be counted in a zone of
# the IANA database, zoneinfo): Windows has no system copy and the bundle cannot
# rely on the build machine's. tzdata is in requirements.txt.
try:
    from PyInstaller.utils.hooks import collect_data_files  # noqa: E402
    added_files += collect_data_files("tzdata")
except ImportError:  # pragma: no cover - a build without PyInstaller's helpers or tzdata
    pass

# NOTE: core/ must NOT go in datas — PyInstaller collects it automatically
# from hiddenimports; listing it in datas duplicates every module in the
# dist build. reportlab is needed for the PDF export (lazy import in
# export_manager).

# PyInstaller configuration
block_cipher = None

# TACHO_CONSOLE=1 builds a console variant (used by CI to diagnose
# windowed-bundle startup failures, which have no stdout/stderr).
console_build = os.environ.get("TACHO_CONSOLE") == "1"

a = Analysis(
    ['app/frozen.py'],
    pathex=[base_path, os.path.join(base_path, 'core')],
    binaries=[],
    datas=added_files,
    hiddenimports=[
        'tkinter',
        # Optional drag & drop (imported lazily in app/gui.py). The
        # pyinstaller-hooks-contrib hook bundles the tkdnd shared library and
        # its .tcl files for the target platform.
        'tkinterdnd2',
        # GPX/KML export (imported lazily by the Export menu and the CLI).
        'app.geo_export',
        'cryptography',
        'core.crypto.chain_rules',
        'core.crypto.revocation',
        'core.crypto.signature',
        'core.crypto.vu_signature',
        'core.crypto.ef_signature',
        'core',
        'core.analysis.regulation_561',
        'core.analysis.period_report',
        'core.decoders',
        # The decoders were split per generation; the old names
        # (primitives/card/g22_card/vu_trep/g2_dispatch) had not existed for a
        # while, so PyInstaller only emitted "hidden import not found" warnings
        # and the bundle relied on the static imports alone
        # (tests/unit/test_build_spec_hiddenimports.py pins this list).
        'core.decoders.card_ef',
        'core.decoders.card_g22',
        'core.decoders.cert',
        'core.decoders.common',
        'core.decoders.validators',
        'core.decoders.vu_g1',
        'core.decoders.vu_g2',
        'core.parser.card_envelope',
        'core.parser.deterministic',
        'core.parser.fallback_reasons',
        'core.parser.g1_walker',
        'core.parser.heuristic_zone',
        'core.parser.origin_detector',
        'core.parser.record_array',
        'core.parser.salvage',
        'core.parser.trep_inventory',
        'core.parser.truncation',
        'core.parser.vu_dispatcher',
        'core.registry.registry',
        'core.structure.layout',
        'core.registry.models',
        'core.utils.activity_stats',
        'core.utils.ber_tlv',
        'core.utils.constants',
        'core.utils.coverage',
        'core.utils.decode_budget',
        'core.utils.encoding',
        'core.utils.event_codes',
        'core.utils.legal_notice',
        'core.utils.load_trace',
        'core.utils.logger',
        'core.utils.manufacturer_codes',
        'core.utils.pseudonymise',
        'core.utils.report_format',
        'core.utils.safe_output',
        'core.utils.tag_defs',
        'core.utils.version',
        'openpyxl',
        'reportlab',
        'reportlab.lib',
        'reportlab.platypus',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Only heavy third-party libraries the app does NOT use.
        # NB: never exclude stdlib modules (email, html, urllib3, http, ...):
        # cryptography imports them and their absence crashes the frozen
        # executable at startup.
        'scipy', 'sklearn', 'matplotlib', 'cv2',
        'numpy.testing', 'numpy.distutils',
        # The one stdlib exception: readline links the GPL libreadline (and
        # libhistory), which an MIT application must not ship. Nothing here
        # needs line editing; every stdlib import of it (cmd, pdb, code, site,
        # rlcompleter, ...) is guarded by try/except ImportError.
        'readline',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# Licence texts, bundled as licenses/ at the bundle root (PyInstaller 6 puts
# datas in the contents directory, _internal/ or Contents/Resources): the
# project LICENSE, every runtime Python distribution's licence files, CPython,
# Tcl/Tk, the PDF font, on Linux the Debian/Ubuntu copyright file of every
# system package a bundled shared library comes from, and a
# THIRD_PARTY_NOTICES.txt index. The collector runs after the analysis, with
# the interpreter that freezes the app, so it sees exactly the installed
# versions and the final list of bundled binaries (a.binaries). It exits
# nonzero, naming the component, when one has no licence file, and the build
# stops instead of shipping without it; the system-library step only warns.
# The Flatpak copies dist/TachoReader verbatim and the macOS .app is made from
# COLLECT, so both carry the folder too.
import subprocess  # noqa: E402

licenses_dir = os.path.join(base_path, "build", "licenses")
bundled_binaries = os.path.join(base_path, "build", "bundled-binaries.txt")
os.makedirs(os.path.dirname(bundled_binaries), exist_ok=True)
with open(bundled_binaries, "w", encoding="utf-8") as listing:
    for _dest, _source, _kind in a.binaries or []:
        listing.write(_source + "\n")
_collector = subprocess.run(
    [sys.executable, os.path.join(base_path, "scripts", "collect_licenses.py"),
     "--out", licenses_dir, "--binaries", bundled_binaries])
if _collector.returncode != 0:
    raise SystemExit("build.spec: licence collection failed (see the errors above)")
licence_datas = []
for _folder, _dirs, _files in os.walk(licenses_dir):
    for _name in sorted(_files):
        _path = os.path.join(_folder, _name)
        licence_datas.append(
            (os.path.join("licenses", os.path.relpath(_path, licenses_dir)), _path, "DATA"))

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='TachoReader',
    debug=False,
    bootloader_ignore_signals=False,
    # Never strip on Windows: binutils strip (present on CI runners via the
    # Git/MinGW toolchain) corrupts PE DLLs — python311.dll became unloadable
    # and the windowed bootloader hung on a modal error dialog.
    strip=(sys.platform != "win32"),
    upx=True,
    # GUI app: no console window on Windows (unless TACHO_CONSOLE=1).
    console=console_build,
    # Never show the modal traceback dialog: on headless CI it blocks the
    # smoke test forever; errors must surface as a nonzero exit code.
    disable_windowed_traceback=True,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=win_icon if sys.platform == "win32" and os.path.exists(win_icon) else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas + licence_datas,
    # Never strip on Windows: binutils strip (present on CI runners via the
    # Git/MinGW toolchain) corrupts PE DLLs — python311.dll became unloadable
    # and the windowed bootloader hung on a modal error dialog.
    strip=(sys.platform != "win32"),
    upx=True,
    upx_exclude=[],
    name='TachoReader',
)

# Mac specific configuration
app = BUNDLE(
    coll,
    name='TachoReader.app',
    icon=mac_icon if os.path.exists(mac_icon) else None,
    bundle_identifier='com.ddd.tachoreader',
    version=__version__,
)
