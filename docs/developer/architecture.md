# Architecture

## Architecture Overview

The DDD Tachograph Reader follows a layered pipeline architecture with four main layers:

1. **Parser layer** — reads raw `.ddd` bytes, detects tachograph generation, walks STAP/BER-TLV structures and VU download streams deterministically, and dispatches field-level decoders
2. **Analysis layer** — validates certificate chains (ERCA/MSCA → Card/VU) and VU download signatures
3. **Export layer** — produces output in JSON, Excel (multi-sheet), CSV, and PDF formats
4. **GUI/CLI layer** — provides a tkinter GUI (`app/gui.py`) and `app/cli.py` command-line interface

### Key Design Patterns

**Registry Pattern** — `DecoderRegistry` (`core/registry/registry.py:49`) is the single source of truth mapping tag IDs to decoder functions. Each entry carries metadata: container flag, signature block, minimum length, record size, Annex reference, and generation. This enables lookup-by-tag without hardcoded switch statements.

**Strategy Pattern** — `DeterministicParser` (`core/parser/deterministic.py`) selects a walk per file kind:
- Card files: sequential STAP (G1, T2L2 headers) or BER-TLV (G2/G2.2) walk with container recursion
- G2/G2.2 VU downloads: RecordArray stream walk via `core/parser/vu_dispatcher.py` (Annex 1C Appendix 7)
- G1 VU downloads: SID/TREP message walk via `core/parser/g1_walker.py` (Annex 1B §2.2.6)

**Pipeline Pattern** — `parse → analyze → export`. `TachoParser.parse()` (`app/engine.py`) is a thin orchestrator over named phase methods: `_open_file → _run_structural_parse → _decode_vu_semantics → _dedup_and_sort_activities → _validate_certificate_chain → _verify_ef_signatures → build_generations_tree`.

### Flow Diagram

```mermaid
flowchart TD
    A[".ddd File"] --> B[TachoParser.parse]
    B --> C{Generation + VU/card detection}
    C -->|"Card"| D["DeterministicParser\nSTAP / BER-TLV walk"]
    C -->|"G2/G2.2 VU"| E["RecordArray stream walk\n(vu_dispatcher.walk_vu_record_arrays)"]
    D --> G["DecoderRegistry.get_decoder"]
    E --> G
    F --> G
    G --> H["Field-level decoders\n(decoders.py facade → themed modules)"]
    H --> I[TachoResult]
    I --> J["SignatureValidator\n(ERCA→MSCA→Card/VU)"]
    J --> K["EF / TREP signature verification"]
    K --> L["build_generations_tree()\n→ JSON via TachoResult.to_dict()"]
```

## Pipeline Flow (Detailed)

```mermaid
flowchart TD
    subgraph "1. File Loading"
        A["Open .ddd file\n(mmap for large files)"]
        A --> A1["Read first byte\n(0x76 → VU, else card)"]
        A --> A2["Read first 2 bytes\n(0x7631 → G2.2\n0x762x → G2\nelse → G1)"]
    end

    subgraph "2. Structural Parsing (DeterministicParser)"
        A2 --> B1{"VU or card?"}
        B1 -->|"G2/G2.2 VU"| B2["_parse_vu_stream()\nRecordArray sections"]
        B1 -->|"G1 VU"| B3["_parse_g1_vu_stream()\nSID/TREP messages"]
        B1 -->|"Card"| B4["STAP / BER-TLV walk\n_try_read_stap / _try_read_ber_tlv"]
        B4 --> B5["_parse_container()\nrecursive, depth-bounded"]
        B2 --> B6["CoverageTracker\nevery byte classified"]
        B3 --> B6
        B5 --> B6
        B6 --> B7["_classify_gaps()\nPadding / DownloadTrailer / Unknown"]
    end

    subgraph "3. Tag Dispatch"
        B4 --> C1["DecoderRegistry.get_decoder(tag)"]
        C1 --> C2["decoder_fn(payload, results[, tag])\ncard/VU scope filter\nsignature dtypes skipped"]
    end

    subgraph "4. VU Semantic Pass (TachoParser)"
        B2 --> D1["walk_vu_record_arrays()\n+ ECDSA download verification"]
        B3 --> D2["walk_g1_vu()\nheuristic fallback if invalid"]
    end

    subgraph "5. Post-processing"
        C2 --> E1["Activity dedup + sort"]
        D1 --> E1
        D2 --> E1
        E1 --> E2["Certificate chain validation\n+ EF signature verification"]
        E2 --> E3["build_generations_tree()"]
    end
```

## Component Descriptions

### TachoParser (`app/engine.py`)

Entry point class. Constructor accepts the file path, records metadata, initializes `SignatureValidator`. `parse()` orchestrates named phases:
1. `_open_file()` — mmap + VU/card detection (first byte `0x76` = VU)
2. `_run_structural_parse()` — `DeterministicParser` walk with full byte coverage
3. `_decode_vu_semantics()` — VU only: RecordArray dispatch + ECDSA verification (G2/G2.2) or TREP walk (G1)
4. `_dedup_and_sort_activities()` — drop duplicate daily blocks, newest-first
5. `_validate_certificate_chain()` — ERCA → MSCA → Card/VU chain
6. `_verify_ef_signatures()` — per-EF data integrity against the card key
7. `build_generations_tree()` — hierarchical per-generation view

### DecoderRegistry (`core/registry/registry.py:49`)

Centralized tag → decoder mapping. Holds a `Dict[int, TagDecoder]` with entries for all known tags. Each `TagDecoder` dataclass contains:

| Field | Description |
|---|---|
| `tag` | Tag ID (integer) |
| `name` | Human-readable name |
| `decoder_fn` | Callable decoder function, or None for container-only |
| `container` | Whether inner data should be parsed recursively |
| `min_length` | Minimum payload length |
| `max_length` | Maximum payload length |
| `record_size` | Fixed record size for RecordArray decoding |
| `annex_ref` | Specification reference (e.g., "Annex 1B §2.15") |
| `generation` | "G1", "G2", "G2.2", or "all" |
| `card_only` / `vu_only` | Card/VU-specific |
| `signature_block` | Marked for signature validation |
| `priority` | Dispatch priority (higher = sooner) |

Key methods: `get_decoder(tag)`, `is_container(tag)`, `is_signature(tag)`, `get_by_generation(gen)`, `get_unhandled_tags(seen_tags)`.

### DeterministicParser (`core/parser/deterministic.py:198`)

Schema-driven two-pass parser (migration target). Architecture:
1. **Structural pass**: Sequentially parses the file using `_try_read_stap()` or `_try_read_ber_tlv()`, dispatching through `DecoderRegistry.get_decoder()` and recursing into containers
2. **Semantic pass**: (reserved for future) Validates record sizes, checksums, and field ranges

Uses `CoverageTracker` (`core/parser/deterministic.py:46`) to track exact byte ranges covered, with classifications (Tag, Padding, Unknown). Guarantees 100% coverage by construction.

### Decoders (`core/decoders/__init__.py` facade + themed modules)

Field-level byte decoders, split by scope. `core/decoders/__init__.py` is a facade that re-exports every decoder, so the registry and other modules import from a single place:

| Module | Contents |
|---|---|
| `core/decoders/common.py` | Shared helpers: nations, code-page strings, dates, activity values, cyclic activity buffers |
| `core/decoders/card_ef.py` | Card EFs (multi-generation): ICC/IC, identification, licence, events/faults, places, vehicles used, calibrations, control activities, company data |
| `core/decoders/card_g22.py` | G2.2 card tags: GNSS accumulated driving, load/unload, trailers, enhanced places, load sensor, border crossings |
| `core/decoders/cert.py` | Certificates: G1 RSA profiles, signatures, public keys, G2.2 CVC profiles and auth sub-tags |
| `core/decoders/vu_g1.py` | G1 VU download messages: overview + TREP 02–06 stream walkers |
| `core/decoders/vu_g2.py` | Compatibility adapter for isolated G2/G2.2 VU RecordArray tag payloads (`parse_g2_vu_record`) |

`core/parser/vu_dispatcher.py` owns G2/G2.2 VU RecordArray semantics and
canonical result keys. `core/decoders/vu_g2.py` preserves the public
tag-keyed adapter for isolated BER-TLV payloads; it does not send them through
the full TREP stream walker:
- `walk_vu_record_arrays()`: canonical complete TREP-stream walk
- `decode_vu_record()`: canonical decoder for one isolated record
- `parse_g2_vu_record()`: public compatibility adapter that unwraps a tag payload and calls the canonical decoder

### Models (`core/registry/models.py`)

`TachoResult` dataclass hierarchy:

```
TachoResult
├── metadata: filename, generation, parsed_at, integrity_check, file_size_bytes, coverage_pct
├── driver: card_number, surname, firstname, birth_date, expiry_date, issuing_nation, ...
├── vehicle: vin, plate, registration_nation
├── activities: List[Dict] — daily driver activities
├── vehicle_sessions: List[Dict] — vehicles used over time
├── events: List[Dict] — recorded events
├── faults: List[Dict] — recorded faults
├── locations: List[Dict] — GNSS positions
├── places: List[Dict] — recorded places
├── calibrations: List[Dict] — calibration records
├── raw_tags: Dict[str, List[Dict]] — raw tag occurrences
├── signatures: List[Dict]
├── gnss_ad_records: List[Dict] — G2.2 GNSS accumulated driving
├── load_unload_records: List[Dict]
├── trailer_registrations: List[Dict]
├── gnss_places: List[Dict]
├── load_sensor_data: List[Dict]
├── border_crossings: List[Dict]
└── signed_daily_records: List[Dict]
```

`build_generations_tree()` (line 552) organizes results into a hierarchical view: `{Generation 1: {...}, Generation 2: {...}, Generation 2.2: {...}}`. The GUI uses it for the daily-activity and detailed-speed views, and as the tree only when the file's bytes are not at hand.

### File layout (`core/structure/layout.py`)

`build_layout(raw, results)` describes the file as it is stored: a list of `Unit`s in file order (TREP sections and their RecordArrays for a G2/G2.2 VU, TREP messages and their RSA signatures for a G1 VU, EF data and signature elements grouped by application for a card), with the gaps between them as `Padding` / `Unrecognised bytes` units, so the top-level units tile the file. Each unit carries its offset, length, tag and the signature verdict the parser reached, and a lazy decoder that runs the parser's own decoders on that unit's bytes alone (`decode_vu_record`, `g1_walker.decode_g1_message`, `DeterministicParser._dispatch_decoder` on a fresh result). It never changes the parse result. The GUI's *File Structure* node (`app/gui_explorer_structure.py`) is built from it.

### SignatureValidator (`core/crypto/signature.py:27`)

Validates digital certificate chains. Supports RSA (G1/G2) and ECDSA (G2). Hierarchy:
- **ERCA** (European Root Certificate Authority) — root certificates in `certs/`
- **MSCA** (Member State Certificate Authority) — intermediate certificates
- **Card/VU** — leaf certificates signed by MSCA

### Export Layer

`app/export.py` (`ExportManager`, `app/export.py:489`) writes the report formats from one shared report layer (`core/utils/report_format.py`), and every method takes the parsed result dict and an output path:

| Method | Format | Shape |
|---|---|---|
| `export_to_excel(data, filepath)` | `.xlsx` (openpyxl) | Multi-sheet workbook: `Summary` (facts, warnings and a sheet index), `TREP Signatures`, `VU Certificates`, `Daily Activities`, `Monthly Activities`, one sheet per data section, key/value sheets. Types the columns whose semantics are known (day dates, UTC timestamps, numbers, durations) and leaves identifiers as protected text. |
| `export_to_pdf(data, filepath)` | `.pdf` (reportlab) | A4 landscape: cover, operational sections, Technical Appendix. Wide records become field/value cards. |
| `export_to_csv(data, filepath)` | `.csv` | Semicolon-separated, UTF-8 with BOM, one block per section. |

JSON is not produced here: the CLI and the GUI serialise the parser result directly with `core.utils.encoding.BytesEncoder`, so JSON carries the full parsed structure rather than the report sections. Excel and PDF are previews with explicit caps (`50000` and `1500` report rows per section); CSV is uncapped.

### GUI Layer

- **app/gui.py** (+ `app/gui_base.py`, the `app/gui_explorer_*.py` mixins, `gui_speed_chart.py`, `gui_day_detail.py`, `gui_data.py`, `gui_daily_summary.py`, `gui_text.py`): Desktop application (tkinter/ttk); `app.gui` re-exports every name of those modules. Regedit-style section tree on the left, Excel-style data table or an interactive chart on the right. Data-driven: sections are derived from the parser output. A loaded file opens on the summary panel, and with no file loaded the right pane shows the empty state (open action + recently opened files). Every label the GUI draws comes from `app/ui_text.py`. The figures of the Daily Activities dashboard come from `gui_daily_summary.build`, which needs no display and runs on a worker thread together with the 561 analysis when that is missing; the window's thread only draws the result and shows *Loading…* meanwhile.
- **app/gui_regulation.py**, **app/gui_explorer_regulation.py**, **app/gui_notice.py**: the Regulation (EC) No 561/2006 results of a driver card in the Daily Activities dashboard (a column, two cards, an explanation panel and the transport-type menu) and the notes around computed judgments. The same results include the art. 34(7) country check of Regulation (EU) No 165/2014, which `regulation_561` takes from `core/analysis/daily_places.py`, and, as information only, the art. 34(3) card-out gaps (`core/analysis/card_gaps.py`, in `report["card_gaps"]`: not a rule, not counted among the results, shown as one line at the right end of the status bar (packed first, so the status text and then the integrity link give way to it), which opens a window with the list of the periods). `gui_regulation` holds the data and the texts and needs no display: it runs `core.analysis.regulation_561.analyse_result`, the analysis of the CLI (`--rules`) and the period report, and puts each result on a table row. `gui_notice.note_shown` is the single rule for where the small note ("Indicative only; not a legal determination." and the link *What is not assessed ›*) goes — the 561 results, the Detailed Speed views, the calibration status — and the module also builds the "What this analysis does not assess" window and the Legal notice window of Help. There is no banner across the window. The texts are agreed with the regulatory review: change them only with its agreement.
- **app/gui_working_time.py**, **app/gui_explorer_working_time.py**: the working-time section (Directive 2002/15/EC) of a driver card: a table of results, the weeks and an explanation panel, which gives way to a button and a window when the table would keep fewer than two rows. `gui_working_time` holds the data and the texts and needs no display; it runs `core.analysis.working_time.analyse_result`, the analysis of `--rules` and the period report. It shares no count with the Regulation (EC) No 561/2006 views; `core/analysis/working_time.py` uses only the timeline of `regulation_561`, with break and day rules of its own. Night periods over 10 h only across two working days are not findings: they are in `night_across_days` of the report.
- **app/theme.py**: the single source of the palette (`SURFACE`, `TEXT_*`, `ACCENT`, `ACTIVITY_*`, `DANGER*`, ...) and of the font specs (`FONT_*`) the GUI paints. `app/gui.py` holds no colour literal of its own, so a palette change is a one-file edit.
- **app/icons.py**: decodes `assets/icons/png/<size>/<name>.png` and caches the image per Tk interpreter; the size is chosen for the display scale (`nearest_size`), never resampled.
- **app/i18n.py**: installs gettext from `locale/<lang>/LC_MESSAGES/tacho.mo` (compiled by `build.spec`; in a source checkout a missing or older `.mo` is compiled from the `.po` in memory), owns `LANGUAGES` (34 entries), and persists the language and the *Translate file contents* preference in the per-user `settings.json`.
- **app/ui_text.py**: the one display-text layer — `label()` humanises and translates section names and record keys, `data_text()` translates values decoded from the file and only when the preference is on.
- **app/cli.py** (`app/cli.py:18`): CLI with `--json`, `--pdf`, `--excel`, `--csv`, `--all`, `--summary` flags; its output is always English.
