# Contributing to DDD Tachograph Reader

## Development Setup

```bash
pip install -r requirements.txt
python3 -m pytest tests/ -v
```

## Project Structure
- `core/` — Parser engine (deterministic parser, decoders, registry, models, crypto, utils)
- `app/engine.py` — Main `TachoParser` entry point
- `app/gui.py` — Desktop application (tkinter: section tree + table, charts, exports)
- `app/export.py` — PDF / Excel / CSV report writers
- `app/i18n.py`, `app/ui_text.py` — gettext setup, settings file and the single display-text layer
- `app/theme.py`, `app/icons.py` — palette/font source and the shipped icon set
- `locale/<code>/LC_MESSAGES/` — translation catalogs (`.po`; the compiled `.mo` is build output, not committed)
- `tests/` — Test suite
- `scripts/` — Tag specifications, audits and catalog tooling
- `docs/` — User, developer and API documentation

Run everything from the repository root: `python -m app.gui`, `python -m app.cli`.
Invoking `app/gui.py` or `app/cli.py` by path fails, because the package root is
then not on the import path.

## How to Add a New Decoder
1. Add the decoder function in the matching `core/decoders/` module (`card_ef.py`, `card_g22.py`, `cert.py`, `vu_g1.py`, `vu_g2.py`, or `common.py`) and re-export it from `core/decoders/__init__.py`
2. Register it in `core/registry/registry.py` with tag number, name, and metadata
3. Add dispatch in the relevant walker (`core/parser/deterministic.py`, `g1_walker.py`, or `vu_dispatcher.py`)
4. Add tests in `tests/`
5. Update spec documentation in `scripts/`

## UI Translations (gettext)

The GUI is translated with `gettext`. English is the source language: every
user-visible string is wrapped in `_("...")` in `app/gui.py`, and the English
text **is** the msgid, so a missing translation falls back to English instead of
leaving the UI empty.

Scope: English plus 24 EU languages, Norwegian, Icelandic, Russian, Ukrainian,
Belarusian, Turkish, Serbian, Bosnian, Albanian and Macedonian (34 in total).

### Adding or updating a language

1. Register the language in `app/i18n.py` (`LANGUAGES`, native name — the menu
   shows each language in its own script).
2. Add `locale/<code>/LC_MESSAGES/tacho.po`. It must translate every msgid the
   UI uses (singular messages only: no `msgctxt`, no `msgid_plural`), keep the
   `{placeholders}` and their format specs unchanged (`{percent:.2f}` stays
   `{percent:.2f}`), and leave no empty `msgstr`.
3. Validate the catalog. Commit only the `.po`: the binary `.mo` files are
   build output and ignored by git (a binary file cannot be merged, so every
   pull request that touched a string used to conflict on all of them).

   ```bash
   python3 scripts/compile_translations.py --check  # validates, writes nothing
   python3 scripts/compile_translations.py          # writes tacho.mo next to each .po
   ```

   `--check` fails when a language is missing a catalog or an entry is
   invalid. `build.spec` compiles every catalog into the PyInstaller bundle
   and stops the build on the same errors; the test suite compiles them at
   start; and `python -m app.gui` compiles a `.po` in memory when its `.mo` is
   missing or older, so a source checkout needs no step.

### Translation rules

- Write plain strings, never f-strings: `_("Parsing {filename}…").format(...)`.
- UI chrome — menus, messages, section names, table headers, record field names —
  is translated. Section names and record keys go through `app/ui_text.label()`,
  which humanises the raw key and then translates it.
- Values *decoded from the file* (activity names, country names) go through
  `app/ui_text.data_text()`: they stay exactly as the decoder names them unless
  the user ticks **Translate file contents** in the Language menu.
- Never translate free text carried by the file (driver names, plates,
  addresses, company and workshop names), certificate/key data, file formats or
  parser diagnostics; exported reports stay English.
- Machine-assisted translations are welcome as a starting point, but a native
  speaker must review them before they are committed: a mistranslated activity
  label or warning is worse than English.

## Code Conventions
- Google-style docstrings on all public functions/classes
- Specific exception handling (no bare `except: pass`)
- Every byte of every test `.ddd` file is accounted for (tracked coverage 100%: decoded, padding or tracked unknown). How much is decoded into fields is checked by `scripts/semantic_coverage_audit.py` against `scripts/mock_semantic_baseline.json` and must not fall below that baseline
- Python 3.10+ compatibility

## CI and Releases
A local commit runs no remote CI — nothing happens until you push. Opening or
updating a pull request, or pushing to `master`, runs the Windows, macOS and
Linux Flatpak builds plus lint, tests and the coverage gate (a branch without a
pull request is built only with *Run workflow*). Manual **Build TachoReader** and
**Tests** runs are independent; a pushed `v*` tag runs the release workflow
instead. Keep the build clean locally before pushing:

```bash
ruff check . && mypy . && python -m pytest tests/ -q
```

Trigger table, job breakdown and the release publication gate are documented in
the [testing guide](docs/developer/testing.md#ci-builds-and-releases).

## Running Tests
```bash
python -m pytest tests/ -v
```

## Coverage Audit
```bash
python3 scripts/coverage_audit.py
```
