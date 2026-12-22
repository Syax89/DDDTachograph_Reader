# AGENTS.md — DDD Tachograph Reader

## Project overview
Cross-platform (Windows/macOS/Linux) application for parsing, analyzing and visualizing data from digital tachograph files (`.ddd` format). Linux ships as an x86_64 Flatpak bundle (`flatpak/`, app ID `io.github.Syax89.TachoReader`). EU digital tachographs record driver activity, vehicle data, GNSS positions, and security certificate chains.

## Key architecture
- **Entry point**: `app/main.py` (CLI compatibility entry point) → `app/cli.py` / `app/engine.py` (TachoParser) → `core/parser/deterministic.py` (STAP/BER-TLV + VU stream walks, full byte coverage)
- **Decoders**: `core/decoders/` — type-split field decoders: `common.py` (shared helpers), `card_ef.py` (card EFs, multi-gen), `card_g22.py` (G2.2 card tags), `cert.py` (certificates), `vu_g1.py` (G1 VU stream), `vu_g2.py` (G2/G2.2 VU RecordArray dispatch); re-exported via the `__init__.py` facade
- **Parser engine**: `core/parser/` — deterministic.py, record_array.py, vu_dispatcher.py (RecordArray walker), g1_walker.py
- **Crypto**: `core/crypto/` — signature.py (root validator), vu_signature.py (ECDSA TREP + CVC chain), ef_signature.py (card data integrity)
- **File layout**: `core/structure/layout.py` — `build_layout(raw, results)`: the file's units in file order (TREP sections → RecordArrays, G1 messages → signatures, card EFs → signatures, gaps), each with a lazy decoder over its own bytes; the GUI's *File Structure* tree (`app/gui_explorer_structure.py`) replaces the generation groups when the file's bytes are at hand
- **Utils**: `core/utils/` — ber_tlv, coverage, encoding, constants, logger, version, report_format, event_codes, tag_defs
- **GUI**: `app/gui.py` — the main window `TachoExplorer` (regedit-style tree + table/chart viewer, summary-first load, PDF/Excel/CSV/JSON/GPX/KML export) composed from the `app/gui_explorer_*.py` mixins (shell, load, export, status, tree, structure, dashboard, summary), plus the entry points; `app/gui_base.py` is the shared foundation (DPI/event pump, icons, `DataTable`, activity timeline, help window, helpers); `gui_speed_chart.py`, `gui_day_detail.py`, `gui_data.py`, `gui_text.py` hold the speed chart, day-detail window, data preparation and panel text; `gui_daily_summary.py` computes the Daily Activities figures without Tk, on a worker thread; `gui_working_time.py` (texts, no Tk) and `gui_explorer_working_time.py` show the working time under Directive 2002/15/EC (`core/analysis/working_time.py`), a section apart from the 561 results and their counts; `gui_notice.py` holds the small note under every computed judgment (the Reg. 561/2006 results, the working time, Detailed Speed, the calibration status; where is decided by `gui_notice.note_shown` alone), the "What is not assessed" window its link opens and the Legal notice window of Help (texts agreed with the regulation reviewer: change them only with their agreement). `app.gui` re-exports every name. Tests patch names on `app.gui` (`messagebox`, `TachoParser`, `_PUMP_USES_EVENTS`, …); code outside gui.py reads those through `gui_base._live` so the patch applies
- **Localization**: `app/i18n.py` (34 languages, per-user `settings.json`, `scripts/compile_translations.py`) and `app/ui_text.py` (the single display-text layer: `label()` for chrome, `data_text()` for values decoded from the file, gated by the *Translate file contents* preference). Exports stay English; `locale/<code>/LC_MESSAGES/tacho.po` holds one catalog per language; the `.mo` files are build output, not committed (`build.spec` compiles them into the bundle, `app/i18n.py` compiles a `.po` in memory in a source checkout).
- **Presentation**: `app/theme.py` is the only palette/font source the GUI paints with — `app/gui.py` carries no colour literal.
- **Icons**: `app/icons.py` — the only way the UI asks for an image: `icon(name, size, master)` decodes `assets/icons/png/<size>/<name>.png` (16 px tree rows and inline markers, 20 px toolbar), caches it per Tk interpreter so Tkinter cannot garbage-collect it into a blank row, and returns `None` for a missing file. The emoji the UI used before were drawn by whatever font the OS picked; nothing in `app/gui.py`/`app/cli.py` may carry one again (`tests/unit/test_gui_icons.py`). `assets/icons/README.md` is the designer's note, `assets/icons/svg/` the editable masters (Tk cannot read them; only `png/` is bundled by `build.spec`).
- **CLI**: `app/cli.py` — full-featured CLI; `app/main.py` — compatibility entry point
- **Export**: `app/export.py` — multi-sheet Excel (typed cells, Summary index, Daily/Monthly split, 50 000-row report cap) + CSV (semicolon, UTF-8 BOM, section blocks) + PDF (cover, Technical Appendix, 1 500-row cap per section); JSON is the complete parsed structure written by the callers

## Running tests
```bash
python3 -m pytest tests/ -v
```
Requires: `pip install -r requirements.txt` (pytest, pyinstaller, cryptography, openpyxl, reportlab, tkinterdnd2 — the last one optional, it only adds drag & drop).

Run the app as a module from the repository root (`python -m app.gui`, `python -m app.cli`): invoking `app/gui.py` or `app/cli.py` by path fails, because the package root is then not on the import path.

Tests use `tests/unit/conftest.py`, which resets the DecoderRegistry singleton between tests.

## CI and releases
`.github/workflows/build.yml` builds Windows, macOS and Linux Flatpak on every pull request, push to `master` and manual run (plus `--version`/`--smoke` smoke tests and, on Linux, an installed-Flatpak + Xvfb GUI smoke); it calls `.github/workflows/test.yml` as its `tests` job, so the `All platforms verified` gate fails unless lint, the 3.10/3.12/3.13 suite (3.12 under Xvfb), the translation check, the privacy guard and the semantic-coverage audit also passed. `.github/workflows/release.yml` runs on `v*` tags only: the tag must match `core/utils/version.py` and point to a commit on `master`; it reuses `test.yml`, then a single publisher publishes after all three platform packages exist. Details: `docs/developer/testing.md`.

## Spec documentation
All tag specifications are in `scripts/`:
- `g1_complete_structures.md` — G1 tags, record sizes, field offsets, verification status
- `g2_g22_complete_structures.md` — G2/G2.2 tags with Annex 1C references
- `g22_verification_status.md` — G2.2 tag verification status (HIGH/MEDIUM/LOW confidence)
- `tachograph.asn` — Formal ASN.1 schema
- `coverage_audit.py` — Run with `python3 scripts/coverage_audit.py` for file-by-file coverage report
- `semantic_coverage_audit.py` — Semantic coverage audit (unparsed bytes per file)

## Key regulations
Cite EUR-Lex (CELEX number) and mark anything not checked against the text as an inference.
- Reg. (EU) No 165/2014 — the tachograph regulation (repealed Reg. (EEC) No 3821/85); art. 36 records to be carried (current day + preceding 56 days from 31.12.2024, as amended by Reg. (EU) 2020/1054)
- Reg. (EEC) No 3821/85 Annex IB — G1 (first-generation) specification; kept applicable on a transitional basis by Reg. 165/2014 art. 46
- Implementing Reg. (EU) 2016/799 Annex IC — G2 smart tachograph specification (version 1)
- Implementing Reg. (EU) 2021/1228 — amends Annex IC: smart tachograph **version 2** ("G2.2": border crossings, load/unload, OSNMA, new records)
- Implementing Reg. (EU) 2023/980 — amends Annex IC and 2021/1228: the *transitional* version 2 tachograph and its use of Galileo OSNMA; not the V2 specification itself
- Reg. (EC) No 561/2006 (as amended by 2020/1054 and 2024/1258) — driving times, breaks, rest (`core/analysis/regulation_561.py`)
- Dir. 2002/15/EC (Italy: D.Lgs. 234/2007) — working time of mobile workers, indicative and apart from 561 (`core/analysis/working_time.py`)
- Reg. (EU) No 581/2010 — maximum download periods: 28 days driver card, 90 days vehicle unit, counting only days with a recorded activity (recital 3)

## Coverage guarantee
Every `.ddd` sample is parsed with full byte coverage: the private `DDD/` folder (never committed) when it is there, otherwise the six anonymised samples of `tests/c01/samples/`. `DeterministicParser._classify_gaps()` sweeps any bytes missed by the structural walk, classifying them as padding or tracked unknown ranges. Shared interval merging via `core/utils/coverage.merge_intervals()`. Coverage audit: `python3 scripts/coverage_audit.py`.
