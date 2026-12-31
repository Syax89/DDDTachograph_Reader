# Testing Guide

## Running Tests

All tests are run with:

```bash
python -m pytest tests/ -v
```

The synthetic fixtures in `tests/mock_data/` (six mock downloads, no personal
data, git-ignored) are generated automatically before collection by
`tests/conftest.py` when missing, so a plain `pytest tests/` runs the same
mock-based tests as CI. To regenerate them by hand, or to keep the old
skip-when-missing behaviour:

```bash
python tests/integration/generate_mock_ddd.py          # rewrite all six
TACHO_NO_MOCK_GENERATION=1 python -m pytest tests/ -v  # do not generate
```

Run a specific test file:

```bash
python -m pytest tests/unit/test_coverage.py -v
```

Run tests matching a pattern:

```bash
python -m pytest tests/ -v -k "test_parse"
```

Run with coverage:

```bash
pip install pytest-cov
python -m pytest tests/ -v --cov=app --cov=core
```

## CI, Builds and Releases

The workflows are the source of truth; this section summarises what they do.
Read the files themselves for step-level detail:

- [`build.yml`](../../.github/workflows/build.yml) — PR, `master` and manual builds for Windows, macOS and Linux
- [`test.yml`](../../.github/workflows/test.yml) — lint, tests and the coverage gate
- [`release.yml`](../../.github/workflows/release.yml) — tagged release publication
- [`build-flatpak` action](../../.github/actions/build-flatpak/action.yml) — Linux packaging shared by `build.yml` and `release.yml`

### When CI runs

| Event | What runs |
|---|---|
| Local commit (`git commit`) | Nothing — no remote CI runs on a local commit |
| Push to `master` (a merge included) | `build.yml`, which calls `test.yml` as its `tests` job |
| Pull request (any base branch) | `build.yml`, which calls `test.yml` as its `tests` job; a newer commit on the same pull request cancels the older run |
| Push to another branch | Nothing, unless a pull request is open for it; use *Run workflow* to build it |
| Manual run (*Run workflow*) | `build.yml` and/or `test.yml` |
| Push of a `v*` tag | `release.yml` only |

Tag pushes do not run the branch workflow: its `push` trigger lists branches
only, so `release.yml` owns tests, builds and publication for a release tag.
Merging a pull request is a push to `master`, so it re-runs the checks there.
A pull-request branch is built once per commit, by its `pull_request` run: a
second run on push asked for two macOS runners per commit, and GitHub often
cancelled one for lack of capacity, which failed the required check.

### Branch builds (`build.yml`)

Each platform build freezes the app with `build.spec` and smoke-tests the result with
`--version` and `--smoke tests/mock_data/mock_g2_card.ddd`:

| Job | Runner | Verification |
|---|---|---|
| `build` (matrix) | `windows-latest`, `macos-latest` | frozen bundle starts natively (`TachoReader.exe` / `TachoReader.app`) and answers the version and parser smoke commands |
| `build-linux-flatpak` | `ubuntu-24.04` | frozen bundle packaged as a Flatpak, the exported `.flatpak` installed, version + parser smoke inside the sandbox, then a GUI smoke under Xvfb (real X11 window mapped, app terminates cleanly) |
| `all-platforms-verified` | `ubuntu-latest` | aggregate gate over `tests` and the two platform jobs above |

The Windows/macOS matrix uses `fail-fast: false`, so one platform failing never
cancels the other. `all-platforms-verified` runs with `if: always()` and
`needs: [tests, build, build-linux-flatpak]`, and fails unless all three results
are exactly `success` — a failed, cancelled or skipped job never passes the gate.

The `tests` job is `test.yml` called as a reusable workflow, so a green
**All platforms verified** now also means lint, the three-version test matrix,
the full Xvfb suite, the translation check and the semantic-coverage audit
passed.

### Automated checks (`test.yml`)

| Job | What it checks |
|---|---|
| `lint` | `ruff check .` and `mypy .` on Python 3.12 |
| `test` (Python 3.10, 3.12, 3.13) | compiles and validates the translation catalogs (`compile_translations.py`; the `.mo` files are not committed), then the suite |
| `coverage` | semantic coverage audit against the committed mock baseline, failing on regression |

Python 3.10 and 3.13 run the suite headless; Python 3.12 installs the
`fonts-dejavu-core` family and runs **the whole suite** under `xvfb-run`, so
every GUI test — not a hand-maintained list — is exercised with a real display.
The font step is `continue-on-error`: a missing family is reported by the
summary-fit sweep itself rather than by an unrelated apt failure.

### Build artifacts vs release assets

A branch, PR or manual run uploads ordinary GitHub Actions artifacts:

| Artifact | Contents |
|---|---|
| `TachoReader-windows-latest` | frozen `dist/TachoReader` folder with `TachoReader.exe` |
| `TachoReader-macos-latest` | the frozen `.app` bundle and build directory |
| `TachoReader-linux-x86_64` | the exported `TachoReader-linux-x86_64.flatpak` |

The Windows/macOS artifacts are raw build output, **not** the packaged zip/dmg
installers — that packaging only happens in `release.yml`. Find them under the
workflow run → **Artifacts** in the Actions tab. Extract the downloaded artifact
ZIP before using its contents; downloading may require a
GitHub login, and artifacts expire, so they are not a permanent download
channel. For installers use the Releases page.

### Releases (`release.yml`)

A `v*` tag runs, in order:

1. `check-version` — the tag without its leading `v` must equal `__version__` in
   [`core/utils/version.py`](../../core/utils/version.py), and the tagged commit
   must be an ancestor of `master`.
2. `tests` — `test.yml` called as a reusable workflow, so the tag runs exactly
   the branch checks: Ruff, Mypy, the 3.10/3.13 headless runs, the full 3.12
   suite under Xvfb, the translation-catalog check and the semantic-coverage
   audit.
3. `build-windows`, `build-macos`, `build-linux-flatpak` — each builds, smoke
   tests and packages its own artifact; none of them publishes.
4. `Publish release` — the only job with `contents: write`. It starts only after
   all three platform jobs succeeded, downloads the three artifacts as a set,
   verifies each exact file exists and is non-empty, writes and re-checks
   `SHA256SUMS`, attests the provenance of the three packages (`id-token` and
   `attestations` permissions), and only then creates the GitHub release.

The four release assets are `TachoReader-<tag>-windows-x64.zip`,
`TachoReader-<tag>-macos.dmg`, `TachoReader-<tag>-linux-x86_64.flatpak` and
`SHA256SUMS` (the three hashes, one per line), with release notes extracted from
a matching `## [version]` section in `CHANGELOG.md`, or a generic `Release <tag>`
note when no matching section is found. The build-provenance attestation of each
package is stored by GitHub beside the release, not as a fourth file: `gh
attestation verify <package> --repo Syax89/DDDTachograph_Reader` checks it. The gate runs
before any upload, but the upload itself is a normal non-transactional API call:
these workflows do not make it atomic. They also do not configure branch
protection or required checks.

## Test Categories

| File | Purpose |
|---|---|
| `tests/unit/test_coverage.py` | Byte coverage verification against mock and private DDD files |
| `tests/unit/test_deterministic_padding.py` | Padding classification in the deterministic parser |
| `tests/unit/test_export.py` | Export format correctness (Excel, CSV, PDF) |
| `tests/unit/test_export_excel_layout.py` | Workbook sheets, typed cells, protected identifiers, row-limit disclosure |
| `tests/unit/test_export_pdf_layout.py` | PDF cover, appendix, wide-record cards and the row cap |
| `tests/unit/test_i18n.py` | Translator, settings, PO/MO tooling and the language menu |
| `tests/unit/test_ui_text.py` | The display-text layer (`label()` / `data_text()`) and the translate-data preference |
| `tests/unit/test_gui_layout.py` | Pane widths, autohiding scrollbars, summary block order |
| `tests/unit/test_gui_summary_default.py` | The summary panel a file opens on, measured in DejaVu Sans |
| `tests/unit/test_gui_icons.py`, `test_gui_icon_scale.py` | Icon set lookups, the display-scale mapping and the no-emoji rule |
| `tests/unit/test_gui_accessibility.py` | Keyboard paths, contrast, monospace day log, elided verdict |
| `tests/integration/test_fuzz.py` | Fuzzing with random/malformed byte sequences |
| `tests/unit/test_gen22.py` | G2.2 specific tag decoders (GNSS, load/unload, border crossings) |
| `tests/test_golden_snapshot.py` | Golden-file snapshot comparison for real DDD samples |
| `tests/unit/test_validation.py` | Certificate chain validation (ERCA/MSCA) |
| `tests/integration/test_semantic_coverage.py` | Semantic field coverage (do decoders populate all expected fields) |
| `tests/integration/test_real_semantic_coverage.py` | Real-file semantic coverage against DDD/ samples |
| `tests/unit/test_g22_auth_and_triage.py` | G2.2 authentication data and unparsed pattern triage |
| `tests/integration/test_vu_dispatcher.py` | VU RecordArray stream dispatcher |
| `tests/integration/test_vu_signature.py` | VU download ECDSA/CVC signature verification |

Tests that need real `.ddd` samples use the private `DDD/` folder when it is
present. Without it they run on the committed C01 samples (see below). A test
that needs a property no C01 sample has still skips, and its reason names that
property.

### Private Semantic Baseline

`tests/integration/test_real_semantic_coverage.py` also requires the local
`scripts/semantic_coverage_report.json` baseline for the same private corpus.
It is intentionally git-ignored because it contains private fixture filenames.
Regenerate it locally after intentionally accepting a semantic-coverage change:

```bash
python scripts/semantic_coverage_audit.py --output scripts/semantic_coverage_report.json
```

Without a versioned, non-private corpus, this regression baseline cannot run in
public CI and the real-file test skips when either prerequisite is unavailable.

## Writing New Tests

### Conventions

- Use `pytest` fixtures and assertions
- Test files are prefixed `test_` and function names start with `test_`
- Import decoders from `core.decoders` (the facade re-exporting every decoder module)
- For full pipeline tests, instantiate `TachoParser` with a test file or mock byte data
- Use `tests/mock_data/` for static test fixtures
- Use `tests/integration/generate_mock_ddd.py` to programmatically build DDD byte sequences

### Test Pattern: Direct Decoder Test

```python
import struct
from core.decoders import parse_g1_vehicles_used

def test_vehicles_used_parsing():
    # Build a minimal G1 VehiclesUsed record
    # Structure: odoStart(3B), odoEnd(3B), firstUse(4B timeReal),
    #            lastUse(4B timeReal), nation(1B), plate(14B string)
    import struct
    from datetime import datetime, timezone

    ts = int(datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp())
    record = struct.pack(">3B3BIIB14s",
        0, 0, 100,   # odoStart (3 bytes)
        0, 50, 0,    # odoEnd (3 bytes)
        ts,          # firstUse
        ts + 86400,  # lastUse
        0x1A,        # nation: Italy
        b"AB123CD       "  # plate (14 bytes)
    )

    results = {"vehicle_sessions": []}
    parse_g1_vehicles_used(record, results)

    assert len(results["vehicle_sessions"]) > 0
    ses = results["vehicle_sessions"][0]
    assert ses["registration_nation"] == "I"
```

### Test Pattern: Full Pipeline Test

```python
from app.engine import TachoParser
import tempfile, os

def test_full_parse_g1():
    from tests.integration.generate_mock_ddd import generate_g1_card

    with tempfile.NamedTemporaryFile(suffix='.ddd', delete=False) as f:
        generate_g1_card(f.name)
        path = f.name

    try:
        parser = TachoParser(path)
        results = parser.parse()
        assert results["metadata"]["integrity_check"] != "Error"
        assert results["metadata"]["coverage_pct"] >= 99.0
    finally:
        os.unlink(path)
```

## Mock DDD File Generation (`tests/integration/generate_mock_ddd.py`)

The `generate_mock_ddd.py` script builds synthetic DDD files for all three generations:

```python
# Key helper functions
def stap(tag, dtype, data):
    """Encode STAP: 2B tag(BE) + 1B dtype + 2B len(BE) + data."""
    return struct.pack(">HBH", tag, dtype, len(data)) + data

def act_val(activity, minute):
    """2-byte activityChangeInfo: activity(2b) + minute(11b)."""
    return struct.pack(">H", (activity & 3) << 11 | (minute & 0x7FF))

def ts(y, m, d, h=0, mi=0):
    """Unix timestamp."""
    return int(datetime(y, m, d, h, mi, tzinfo=timezone.utc).timestamp())

def datef(y, m, d):
    """4-byte BCD date."""
    return bytes([((y//100)//10<<4)|((y//100)%10), ...])
```

Building blocks include: `build_ef_icc()`, `build_ef_ic()`, `build_g1_id()`,
`build_g1_vehicles()`, `make_cyclic()`, and generation-specific container builders.

## Signed synthetic downloads and test roots

The mocks above carry no valid signature. For the tests that need one:

- `tests/unit/card_crypto.py` builds signed cards (G1 RSA, G2 CVC/ECDSA).
- `tests/unit/vu_crypto.py` signs or re-signs a whole vehicle-unit download
  with a test chain: generation 1 (RSA-1024 ERCA → MSCA → VU, 194-byte
  certificates, an RSASSA-PKCS1-v1_5 SHA-1 signature per TREP message) and
  generation 2/2.2 (CVC ERCA → MSCA → VU on the six curves the verifier
  accepts, one SignatureRecordArray per section). From the command line:
  `python -m tests.unit.vu_crypto IN.ddd OUT.ddd ROOTS_DIR [--curve P-256]`
  writes the signed file and the folder holding its test root.

The test root is given to the parser as `TachoParser(path, trust_dir=ROOTS_DIR)`
(or `TachoParser.from_bytes(data, trust_dir=...)`); an embedded card is checked
against the same roots. The GUI and the command line never pass it
(`tests/unit/test_vu_signer.py` checks their sources), so a shipped program
always uses `certs/`. A parse with injected roots carries
`metadata.trust_roots = "injected"`, and every output says so in a
"Trusted roots" row: the report and the CSV/XLSX/PDF exports, the CLI summary
and the window (File Info and the Summary's INTEGRITY block). With `certs/` the
row is absent and the output is unchanged.

Expected verdicts of a signed synthetic VU download:

| Generation | With its test root | With `certs/` |
|---|---|---|
| G1 | Verified (G1 VU chain and TREP signatures) | Invalid Certificate Chain (the real G1 ERCA key cannot open the test MSCA certificate) |
| G2 / G2.2 | Verified (VU Chain) | Unverified (VU — TREP ok, no ERCA anchor) |

A re-signed download is never a real verified file: use the test root only in
tests and CI, and declare both verdicts in the sample's manifest.

## C01 samples (`tests/c01/`)

Six anonymised derivatives of real downloads: G1 card, G1 VU, G2 card, G2 VU
and two G2.2 VUs. DDD QA anonymised them: names, card numbers, plates, VINs,
addresses, serial numbers and GNSS positions are rewritten. Dates are shifted
and odometers offset, by amounts that are not published. Certificates are
zeroed. The reviewer approved them, and they were then re-signed with test
chains:

- vehicle units with `tests.unit.vu_crypto.resign`;
- cards with `tests.unit.card_crypto.resign_card`, which replaces every
  certificate record (G1 C100/C108, G2 C100/C101/C108/C109) and recomputes
  every EF signature record. A `76 06` envelope around the card is kept.

The generation-2 test certificates follow the certificate profile of Annex 1C
Appendix 11 (Table 4, CSM_136): the body starts with the Certificate Profile
Identifier `5F 29 01 00` (CSM_137) and the other elements follow in the order of
Table 4 (CPI, CAR, CHA, PK, CHR, CEfD, CExD), as in the real ERCA root. A reader that
checks the profile accepts them; `tests/unit/test_synthetic_cvc_profile.py`
guards the builders, the samples and their roots.

Only certificate and signature records differ from the approved anonymised
copies (their SHA-256 is `anonymised_sha256` in the manifest).
`tests/c01/manifest.json` records, for each sample:
- the file and its SHA-256;
- its test roots (`tests/c01/roots/<code>/`);
- the expected verdict with those roots (always Verified) and with `certs/`
  (never Verified).

`tests/unit/test_c01_samples.py` checks all of them.

These are the only `.ddd` files the repository tracks:
- `.gitignore` admits only `tests/c01/samples/C01-*.ddd` and their roots;
- the privacy guard (`scripts/check_personal_data.py`) accepts a `.ddd` only
  when the manifest lists it with `"anonymised": true` and its exact SHA-256.

Changing a sample, adding one or editing the manifest needs the same
anonymisation review again.

### Corpus tests on the C01 samples

Without `DDD/`, the real-file tests run on the six samples, so CI exercises
those paths too. The helpers are in `tests/unit/real_data.py`:

- `c01_files()`: the sample paths, read from the manifest;
- `corpus_files()`: the files of `DDD/` when present, otherwise the samples;
- `corpus_file(glob, code)`: a private fixture by hash glob, otherwise the
  C01 sample `code` that has the same property;
- `private_file(glob, missing)`: a private fixture whose property no sample
  has; without `DDD/` the test skips and names that property;
- `c01_trust_dir(path)`, `c01_merged_trust_dir(dir, *paths)`: the test roots
  of a sample, or one trust folder for several. Pass it as `trust_dir` only
  where a test needs the "Verified" verdict. With `certs/` a sample never
  verifies.

Two baselines exist for the samples only. The private ones are never touched:

- `tests/c01/golden.json`: SHA-256 digests of each sample's semantic
  snapshot, one for the whole snapshot and one per top-level key. The full
  snapshots weigh about 38 MB. Regenerate with
  `UPDATE_GOLDEN=1 python -m pytest tests/test_golden_snapshot.py`.
- `tests/c01/semantic_coverage.json`: the byte-coverage baseline. Regenerate
  with `python scripts/semantic_coverage_audit.py --ddd-dir tests/c01/samples
  --output tests/c01/semantic_coverage.json`.

Facts that belong to the private corpus stay with it: the author-corpus counts
(`is_author_corpus()`), the exact cut points of a private file, and the EU
range check of real GNSS positions (the C01 track is synthetic).

## Fuzzing (`tests/integration/test_fuzz.py`)

The fuzzing test generates random byte sequences to verify parser robustness:

- Tests with completely random bytes
- Tests with structurally valid headers but invalid/malformed payloads
- Tests with boundary conditions (empty files, truncated records, oversized lengths)
- Verifies the parser never crashes or raises unhandled exceptions

## Coverage Targets

- **Byte coverage**: 100% on the reference DDD files in `DDD/` (verified by `scripts/coverage_audit.py`)
- **Semantic coverage**: Decoder functions should populate the expected TachoResult fields
- **Error path coverage**: Graceful handling of malformed input, truncated files, empty files

Run the coverage audit:

```bash
python3 scripts/coverage_audit.py
```

This produces a per-file breakdown of:
- Total bytes, covered bytes, coverage percentage
- Unparsed blocks with hex snippets
- Pattern grouping of unparsed bytes

## Test Data

- **`DDD/`**: Real-world DDD files from various tachograph models (G1, G2, G2.2). **Not committed** — contains personal data; without it the tests that need it run on the C01 samples, or skip when no sample has the property they need.
- **`tests/c01/`**: the six anonymised, test-signed C01 samples, their manifest, test roots and baselines.
- **`tests/mock_data/`**: Generated synthetic fixtures (run `python tests/integration/generate_mock_ddd.py`)
- **`tests/integration/generate_mock_data.py`**: Programmatic test data generation; mock certificates for signature validation are written to a temporary directory at test time


## Running every gate locally (mock data first)

`tests/mock_data/` is generated from `tests/integration/generate_mock_ddd.py` and is
git-ignored: a gate run without it silently *skips* every mock-dependent test (about 65
tests), which is how a GUI regression once reached CI while the local run looked green.
`scripts/run_gates.sh` therefore generates the mocks first and then runs, printing every
real exit: headless pytest, `xvfb-run` pytest, ruff, mypy, the translation-catalog
check, the corpus semantic-coverage audit, the **mock** semantic-coverage audit in the
CI form (`--ddd-dir tests/mock_data --baseline scripts/mock_semantic_baseline.json`),
and `git diff --check`.

Expected skip counts with the mocks and the C01 samples present: 638 headless, with
`DISPLAY` unset (631 Tk tests need a display and run under xvfb), and 7 under xvfb
(the git-ignored corpus semantic baseline, the missing golden snapshots for the
private fixtures, two card twin cases and three properties no C01 sample has). A
skipped *mock* test is a defect.

### The tree column fit is O(distinct characters), not O(nodes)

`_fit_tree_column` (in `app/gui.py`) must equal the old per-node algorithm exactly while
measuring a handful of labels: `tests/unit/test_gui_tree_fit_perf.py` keeps the old
implementation verbatim as the reference and compares pixel widths on the mocks, five
scripts, a 5000-day tree and the real files; a 5000-node tree must need ≤ 200 `measure`
calls. If you change how the tree is populated, update
`tests/unit/tree_snapshot_mocks.json` (mocks only — never commit a real file's labels).

### Stall report (always on, no env var)

An in-memory ring (`load_trace._ring`, `maxlen` 400) records every trace event whether or not
`DDD_TRACE_LOAD` is set, and a watchdog thread (`load_trace._watch`, started by the first
event — `header()` at window construction —, one sample every 0.5 s via
`sys._current_frames()`) watches the main thread in every session. A main-thread stack that
stays identical for 7 samples (6 intervals = 3 s) writes, **once per process**:

* `~/ddd-reader-stall-report.txt` — UTF-8, mode `0o600`, overwritten: a `# platform=` /
  `# python=` / `# frozen=` / `# tk=` header, the `stall` line (frozen seconds, and the
  `module.function:line` stack), then the ring oldest-first. The path is printed to stderr.
* the same `stall` line continues to go to `~/ddd-reader-load-trace.txt` when
  `DDD_TRACE_LOAD=1`.

Two waits are **not** stalls, because a user experiences them as normal use:
tkinter's own loop (innermost frame `mainloop` in a file ending `tkinter/__init__.py`) and
the native file picker (`commondialog.show` anywhere up the stack). A normal session writes
no report file at all.

Privacy: the report never carries a file name, a directory, a card number, a plate, a VIN, a
driver name or dialog text. The ring lines are the same `key=value` fields the load trace
already restricts to extension/size/generation/counts, and `load_trace.dialog()` writes a
dialog title only when it is one of three fixed msgids (`title=other` otherwise).

A sampler belongs to the module generation that started it (`load_trace._GEN`): a reload —
tests only — retires the previous samplers, so two samplers never report side by side.
`load_trace.STALL_REPORT` switches the *file* off; `tests/conftest.py` does that for the
whole suite (a slow test is not a user-facing stall, and no test may write to the real home
directory), and `tests/unit/test_stall_report.py` turns it back on against a temporary
`HOME`. `tests/test_load_trace_watchdog.py` covers the live file.

#### The sampler does not run under pytest (`load_trace.WATCHDOG`)

An earlier revision kept the sampler running in the test suite too. A full
`xvfb-run -a .venv/bin/python -X faulthandler -m pytest tests -q` then aborted after eleven
tests with `Fatal Python error: Aborted` (exit 134). Faulthandler named the thread:

```
Current thread 0x00007f8786eff6c0 (most recent call first):
  Garbage-collecting
  File ".../core/utils/load_trace.py", line 195 in _watch
  File "/usr/lib/python3.13/threading.py", line 994 in run
```

— the sampler, **inside a garbage-collection pass**, i.e. exactly the
`Tcl_AsyncDelete: async handler deleted by the wrong thread` abort: a pass runs on whichever
thread trips the threshold, the suite creates and drops Tk roots in a loop, and a Tk object
(`PhotoImage`/`Variable`/interpreter `__del__`) finalized on the sampler's thread calls Tcl
from a thread that does not own the interpreter. The crash above happened **with** a
`gc.disable()`-while-allocating guard in place, because the allocation that *enters* the
guard is itself enough to trip the collection: the guard was racy by construction, so it was
removed (`app/gui.py:_gc_pause` is untouched again), rather than kept on a hypothesis.

The remedy is the one that matches the cause: `load_trace.WATCHDOG` is
`"pytest" not in sys.modules`, so the app (and a frozen build) always samples while a test
session never does. A test that needs a sampler asks for it — `load_trace.WATCHDOG = True`
(what `tests/test_load_trace_watchdog.py` does after its `importlib.reload`) or by starting
`load_trace._watch` in a thread (what `tests/unit/test_stall_report.py` does). Support can
force either way with `DDD_STALL_WATCHDOG=0|1` (`load_trace.sampler_allowed()`). The ring
buffer keeps recording under pytest, so a test can still assert what was traced.

The sampled read itself is defensive: `sys._current_frames()` is fetched inside a
`try/except` and a missing frame simply counts as idle, so a failing sample can never take
the app down. Residue worth knowing: any thread can still be the one that collects (the
parse worker allocates megabytes), which is pre-existing and not something the sampler
introduced.

### Event pumping on macOS

Symptom: on Aqua (Tk 8.6.13, frozen) one `self.update()` in `_pump_render` — reached from
`_parse_done` — blocked 17–20 s inside Tk, always after the native file picker had closed
(a third open), with no frame of ours on the stack. Hypothesis (unproven): `update()` enters
a native event-tracking wait and returns only on the next event. The fix therefore does not
depend on *why* Tk waits: on macOS a file open processes **no events at all**.

* `_PUMP_USES_EVENTS` (`app/gui.py:156`, `sys.platform != "darwin"`, monkeypatchable;
  `DDD_PUMP_MODE=events|idle` overrides it for support) picks the mode.
* In the idle mode `_pump_render` calls `update_idletasks()` instead of `update()`, and
  steps the indeterminate busy bar by hand, because Tk timers need events: one step per
  12 ms of wall time since the previous pump (`ttk::progressbar::start 12` = `step 1`
  every 12 ms), capped at 8 steps per pump. `progress.start(12)`, the adaptive throttle,
  `force=True`, `_RenderAbandoned` and the swallowed widget-less-double failure are
  unchanged. Linux and Windows keep the old `update()` path.
* `_open_file` (`app/gui.py:4296`) no longer starts the parse inside the picker's call
  stack: it schedules `_start_parse(path)` with `self.after(150, ...)`, so the *real*
  mainloop handles the panel's teardown first. `_open_pending` is set across the picker and
  the 150 ms, so a second click on Open starts neither a second picker nor a second parse
  (`_start_parse` refuses again while `_parsing`/`_rendering`). The `askopenfilename`
  arguments are untouched. Drop and recent-files clicks do not come out of a native panel
  and still start directly.

Audit — every event-pumping call in `app/` (`grep -n "\.update()\|wait_window\|
wait_visibility\|mainloop(" app/*.py`; there is no `wait_window`, no `wait_visibility` and
no nested `mainloop`, in `app/`, `core/` or `app/export.py`):

| Where | What for | Can it run during/after an open? |
| --- | --- | --- |
| `app/gui.py:4440` `_pump_render` `self.update()` | keeps the window and the busy bar alive while a render holds the main thread | **yes — this was the 17–20 s stall.** Idle mode calls `update_idletasks()` (`:4447`) and steps the bar by hand |
| `app/gui.py:1046` `DataTable.show` `_flush(self.tv)` (was `self.tv.update()`) | settle the geometry before `_sync_xscroll` | yes: it runs from `<<TreeviewSelect>>`, i.e. right after a render. Layout needs idle tasks only, so `_flush` (`:164`) = `update_idletasks()` on macOS |
| `app/gui.py:6075` `_show_dashboard` `_flush(self.table.tv)` (was `tv.update()`) | same, for the dashboard table | yes, same path (the auto-selected node can be a dashboard) |
| `app/gui.py:3476` `__init__` (Windows title bar), `:4535` / `:4612` (busy bar before an export worker), `:5253` / `:7128` (tooltips), `:1044`, `:6073`, `:7074` (`tv.update_idletasks()`) | `update_idletasks()` only | no events are processed, so they cannot enter a native wait: left as they are |
| `app/gui.py:7763` `app.mainloop()` in `main` | the one real loop | not nested: the language switch returns from it and builds a new window |
| `app/gui.py:4317` `after(150, …)`, `:4719` `after_idle(selection_set)`, `:4350` `after(50, _poll_parse_queue)` | deferred callbacks | run by the real loop, never by a pump |

Rules for new code: nothing reachable from `_open_file`, `_parse_done`, `_on_tree_select`
or `_show_dashboard` may call `update()` — use `_flush()`/`update_idletasks()` — and no
parse may be started from inside a native panel's call stack (use `after`).

Note on the comment in `_parse_done` ("Rendering's table sizing update() pumps the loop"):
the call it means is the `_flush` row above, which is idle-only on macOS now.

### Load trace for a slow open (`DDD_TRACE_LOAD=1`)

Live file is opt-in (the in-memory ring and the stall report above are always on): `DDD_TRACE_LOAD=1` appends per-stage timings to `~/ddd-reader-load-trace.txt` (extension, size, generation and counts only — never contents, names or the file's directory). On macOS run `DDD_TRACE_LOAD=1 /Applications/<app>/Contents/MacOS/<binary>` from Terminal (or `open --env DDD_TRACE_LOAD=1 /Applications/<app>.app`), open two files in a row and send back `~/ddd-reader-load-trace.txt`; the lines say `open number=N`, the tree delete of the previous file and the render-pump totals. Code: `core/utils/load_trace.py`, test: `tests/unit/test_load_trace.py`.
