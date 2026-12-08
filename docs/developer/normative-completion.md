# Normative completion — what is spec-verified, what is inferred

This document records one batch of work: completing the two standard structures
that the parser was cutting short, and making every remaining *guessed* field say
out loud that it is a guess. It is deliberately specific about the line between
the two, because "the bytes were all accounted for" is not the same claim as
"the bytes all have a regulatory meaning".

Read it together with [`specs.md`](./specs.md) (where tag specifications and
their verification status live) and [`parsing_pipeline.md`](./parsing_pipeline.md)
(how the walks work).

## 1. The rule this batch implements

1. **A layout that the regulation specifies is decoded from the regulation**, by
   exact offsets, and is never reached through a recovery heuristic.
2. **A layout that only *fits* the samples is not normative.** If no Annex 1B /
   Annex 1C structure describes it, the bytes are preserved and the field kinds
   are labelled as an empirical reading — not presented as a decoded fact.
3. **Guesses are marked where they are made.** A synthesized record carries
   `confidence: low` on the record itself (not only in `metadata`), and the
   section is listed in `metadata.heuristic_fields` with a WARNING when a decode
   route actually switched — a valid download that fell back from nothing is
   never declared, however uncertain the bytes it carries (see §4).
4. **Nothing that was already correct changes.** This batch only *adds* fields
   and confidence metadata; no previously reported value, count or relationship
   was modified.

## 2. Verified source references

All quotations below were read from the consolidated texts in the batch's
`.audit/spec` working directory (not committed):

| Reference | Where | Establishes |
|---|---|---|
| Reg. 3821/85, Annex 1B §2.120 | `annex1b-1360-2002.txt`, printed pp. 86-87 | `VuCardIWRecord` field order (G1) |
| Annex 1B §2.85 | printed p. 79 | `PreviousVehicleInfo ::= SEQUENCE { vehicleRegistrationIdentification, cardWithdrawalTime }` |
| Annex 1B §2.114 | printed p. 84 (p. 86 is §2.120) | `VehicleRegistrationNumber ::= SEQUENCE { codePage INTEGER (0..255), vehicleRegNumber OCTET STRING (SIZE(13)) }` |
| Annex 1B §2.66 | printed p. 73 | `ManualInputFlag ::= INTEGER { noEntry(0), manualEntries(1) }` — "Value assignment: not further specified" |
| Reg. EU 2016/799, Annex 1C §2.177 | L 139/144-145 | `VuCardIWRecord` for generation 2: G1 structure **plus** a 19-byte `fullCardNumberAndGeneration` |
| Annex 1C §2.118 | L 139/126-127 | `PreviousVehicleInfo` — generation 1 structure, and "In addition to generation 1 the following data element is used: `vuGeneration`" |
| Annex 1C §2.167 / §2.93 | L 139/140, L 139/121 | `VehicleRegistrationNumber` (codePage + 13 characters) and `ManualInputFlag` |
| Annex 1B Appendix 1 §2.132 | `annex1b-1360-2002.txt`, printed pp. 89-90 | `VuEventRecord`: `eventType eventPurpose begin end driverBegin coDriverBegin driverEnd coDriverEnd similarEvents` (four card slots, DDP_031) |
| Annex 1B Appendix 1 §2.28 | printed p. 62 | `CardSlotsStatus ::= OCTET STRING (SIZE(1))`, octet aligned `'ccccdddd'B` — `cccc` co-driver slot card type, `dddd` driver slot card type; `0000` none, `0001` driver, `0010` workshop, `0011` control, `0100` company, `0101`..`1111` unassigned |
| Annex 1C §4.5.3.2.x | L 139/59-63 | the §4.5.3.2.x numbering is *card EF* (tachograph application) layout, starting with §4.5.3.2.1 "Application identification" |

Two consequences worth stating explicitly:

* **`Annex 1B §4.5.3.2.1` does not exist.** Annex 1B §4.5.3 is "Stored data
  integrity"; the four-level §4.5.3.2.x numbering belongs to Annex 1C card
  files. A docstring that cited it as the source of the sensor-download layout
  was therefore wrong and has been removed (see §4).
* **Neither regulation defines a "sensor download" payload.** There is no
  official byte map to demonstrate, so the layout kept in the code stays an
  empirical reading, labelled as such.

## 3. `VuCardIWRecord` — completed in both generations

`VuCardIWRecord` records one card insertion/withdrawal cycle: holder name, full
card number, expiry, insertion time + odometer, card slot, withdrawal time +
odometer, **the previous vehicle the driver used**, and **a manual-input flag**.

Both generations share the whole body; the tail is generation-specific:

| # | Field | G1 offset | G2 offset |
|---|-------|-----------|-----------|
| 1 | `holderSurname` (36) | 0 | 0 |
| 2 | `holderFirstNames` (36) | 36 | 36 |
| 3 | `fullCardNumber` (18) / `fullCardNumberAndGeneration` (19) | 72 | 72 |
| 4 | `cardExpiryDate` (4) | 90 | 91 |
| 5 | `cardInsertionTime` (4) | 94 | 95 |
| 6 | `vehicleOdometerValueAtInsertion` (3) | 98 | 99 |
| 7 | `cardSlotNumber` (1) | 101 | 102 |
| 8 | `cardWithdrawalTime` (4) | 102 | 103 |
| 9 | `vehicleOdometerValueAtWithdrawal` (3) | 106 | 107 |
| 10 | `previousVehicleInfo` (19 / 20) | 109 | 110 |
| 11 | `manualInputFlag` (1) | 128 | 130 |
| | **record size** | **129** | **131** |

Inside `previousVehicleInfo`:

| Field | Relative offset |
|---|---|
| `vehicleRegistrationNation` (NationNumeric, 1) | 0 |
| `vehicleRegistrationNumber.codePage` (1) | 1 |
| `vehicleRegistrationNumber.vehicleRegNumber` (13) | 2 |
| `cardWithdrawalTime` (TimeReal, 4) | 15 |
| `vuGeneration` (1) — **generation 2 only** | 19 |

### What the parser now emits

`core/decoders/vu_g1.py::_parse_trep_02_g1_structured` (G1) and
`core/parser/vu_dispatcher.py::decode_card_iw` (G2) add, per record:

* `previous_vehicle` — `registration_nation`, `registration_nation_code`,
  `registration_code_page`, `registration_plate`, `card_withdrawal_time`,
  `card_withdrawal_timestamp`, and (G2 only) `vu_generation`.
  The plate is decoded through the **declared code page**, so accented letters
  survive (`core/decoders/common.py::decode_coded_text`); an unknown code page
  falls back to latin-1, exactly like the existing string decoder.
* `manual_input_flag` — the **numeric** byte, plus `manual_input_flag_meaning`
  which is `noEntry` only for `0`, `manualEntries` only for `1`, and
  `undefined (not a ManualInputFlag value)` for everything else. The flag is an
  enumeration, not a boolean: `bool(byte)` used to report a reserved value as
  "manual entries", which was a claim the regulation does not support.
* `record_complete` — whether the record has the full normative length.

G1 keeps its existing `manual_input` boolean unchanged for backward
compatibility (the day-detail view reads it); the numeric flag now sits beside
it so the two can never be confused.

**Previous vehicle stays per record.** It describes the vehicle *that driver*
used before this insertion, so it is stored on the IW record. The file-level
`vehicle` mapping (current VIN / plate / nation) is never written from it — a
test pins that a body with two different previous vehicles leaves
`results["vehicle"]` untouched.

### Non-canonical lengths

| G2 record length | Result |
|---|---|
| 131 | Full decode, `confidence: high`, `record_complete: true` |
| < 110 | Not a `VuCardIWRecord` (`None`) — nothing is decoded from a fragment |
| 110…130 | Prefix decoded (unchanged between generations), `confidence: low`, `record_complete: false`, `missing_bytes`, and the bytes that *are* present in the tail in `raw_tail_hex`. The previous-vehicle fields are **not** emitted: a 20-byte structure cannot be proven from fewer bytes |
| > 131 | The 131 normative bytes are decoded, but the record is not a canonical `VuCardIWRecord`: `confidence: low`, `record_complete: false`, and the extension is preserved verbatim in `raw_tail_hex` / `raw_tail_bytes` with no interpretation |

In short: a record **shorter** than 131 bytes keeps the old prefix and its
uncovered bytes stay raw (the previous-vehicle block is *not* decoded from a
fragment); a record **longer** than 131 bytes has its 131 standard bytes decoded
— previous vehicle and flag included — and only the extension stays raw. Both
are reported incomplete and `confidence: low`, because neither is a canonical
`VuCardIWRecord`.

Generation 1 records are walked at a fixed 129-byte stride, so they are always
complete by construction.

## 3b. `VuEventRecord` — all four card slots (Gen1)

A `VuEventRecord` (Annex 1B Appendix 1 §2.132; DDP_031 fixes the per-TREP
layout) carries **four** `FullCardNumber` fields, in this order after
`beginTime`/`endTime`: the driver and co-driver cards as they were at the
beginning of the event, then the driver and co-driver cards at its end, followed
by `similarEvents`. The Gen1 emitter
(`core/decoders/vu_g1.py::_parse_trep_03_structured`) copied only
`card_driver_begin`, so three of the four cards the vehicle unit recorded were
lost.

The emitter now copies all four, under the key names the Gen2 emitter already
uses — `card_driver_begin`, `card_codriver_begin`, `card_driver_end`,
`card_codriver_end`. **A Gen1 event table therefore shows three more card
columns** (`Card Codriver Begin`, `Card Driver End`, `Card Codriver End`); those
heads already exist for Gen2 events, so no new *label text* is introduced and no
catalog entry is needed (the corpus-wide column union is unchanged — that is
what the column probe compares, and it is identical to the pre-batch baseline).

In a Gen1 download an empty slot renders with the filler the existing
`card_driver_begin` column already shows — nation `WLD` / "No information
available" — where a Gen2 table shows an em dash. That difference is
**pre-existing and was not changed here**: normalising it would alter a column
the owner already sees today.

On the real corpus this adds exactly the three missing keys to the 112 Gen1
events; the dedup key (`type`, `begin`, `end`, `purpose`) is untouched, and a
test pins that two identical records still collapse to one.

Deliberately **not** changed: the emergency heuristic emitters
(`_parse_trep_03_events_faults_heuristic`, both its record-boundary and its
byte-scan branch) still publish only `card_driver_begin`. Those records are
synthesized from a guessed offset, so filling in four inferred card numbers
would present guesses as data; the omission there is reported, not "fixed".

## 3c. `CardSlotsStatus` — two nibbles, not two bits (Gen1 Overview)

`CardSlotsStatus` (Annex 1B Appendix 1 §2.28) is one octet, octet aligned
`'ccccdddd'B`: the **high nibble is the card type in the co-driver slot**, the
low nibble the type in the **driver** slot. `0000` means no card, `0001` driver,
`0010` workshop, `0011` control, `0100` company card, and `0101`..`1111` are
unassigned.

The decoder used to test bit 0 for the driver slot and bit 1 for the co-driver
slot, which is not that layout: for `0x41` (a card in both slots) it reported the
co-driver slot as *empty*. It now reads the two nibbles
(`core/decoders/vu_g1.py::_card_slot_state`), keeping the published result shape
exactly — the same two keys plus `raw` — and it *extends* the value vocabulary
with a third word, `reserved`, for the unassigned codes `0101`..`1111`. Before,
those codes read as `occupied` or `empty` by accident (whatever bit 0/bit 1
happened to say); now they are reported as unassigned and never guessed into a
card type, because naming the type on screen would be new UI text. On the corpus the two files whose status byte is `0x41` now report
`codriver_slot: occupied`; `driver_slot` did not change anywhere.

## 4. The empirical exception: the TREP 0x11 sensor payload

`core/decoders/vu_g1.py::_parse_sensor_download` recovers a sensor identification
block and per-day speed statistics from a section that some vehicle units emit.
**No regulation describes this payload**, so:

* the false citation of `Annex 1B §4.5.3.2.1` was removed, and the docstrings now
  state plainly that the layout is a manufacturer extension;
* the recovery was **kept** — the values are real data the unit stored, and
  deleting a working recovery would lose evidence, not gain truth;
* everything it produces is labelled: `sensor_info["confidence"] = "low"` and
  every `sensor_daily_records` record `confidence: low`, carried to the JSON
  export;
* it is **not** declared as a heuristic fallback: no
  `metadata.heuristic_fields` entry and no WARNING. A valid, intact download did
  not fall back from anything here — TRTP `11`..`1F` are manufacturer-specific,
  so there is no normative layout that could have failed. The low-confidence
  marker carries the uncertainty; the "values were recovered heuristically"
  banner would be a false alarm on a healthy file;
* the original payload is still available untouched through `raw_tags`.

`tests/unit/test_vu_event_fault_conformance.py::TestPrivateCorpus` therefore stays
strict — `metadata.heuristic_fields` is empty and `decode_paths.fallback` is false
for **all 19** real files — and the sensor test in
`tests/unit/test_vu_g1_heuristic_labelling.py` asserts the low-confidence labels,
the absence of the metadata entry and the absence of a WARNING together.

## 5. Inferred records are now labelled at the record

Gen1 has a deterministic walk per TREP and, behind it, emergency scans for
non-standard or damaged downloads. The scans stay — they are the only thing that
recovers a driver from a malformed day — but every record they synthesize now
carries `confidence: low` where it is appended:

| Section | Synthesis | `metadata.heuristic_fields` key |
|---|---|---|
| `activities`, `inserted_drivers` | TREP 02 timestamp scan | `vu_activities_TREP02` |
| `events`, `faults`, `inserted_drivers` | TREP 03 record-boundary / byte scan | `vu_events_faults_TREP03` |
| `calibrations` | TREP 05 VIN-scan reconstruction | `vu_technical_TREP05` |
| `card_downloads`, `inserted_drivers` | TREP 06 pattern scan | `vu_card_download_TREP06` |
| `sensor_info`, `sensor_daily_records` | TREP 0x11 empirical payload | `vu_sensor_download` |

Two behaviours deserve a note:

* **The TREP 03 wrapper measures the driver too.** It used to compare only
  `events` and `faults`, so a scan that recovered a card holder and nothing else
  changed the results silently: no `heuristic_fields` entry, no WARNING. A
  driver-only gain is now declared and logged like any other.
* **The deterministic paths are unchanged and unlabelled.** A record decoded by
  the Annex 1B/1C layout carries no `confidence` key at all, so the absence of
  the marker keeps meaning "read from the standard". Negative tests assert this
  for TREP 02, 03, 05 and 06.

## 6. Proprietary and unsupported content stays raw

This batch did not add any new interpretation of manufacturer-specific data.
Where a record type or a byte range has no Annex 1C meaning, the existing rules
still hold and are worth restating:

* record types above `0x24` (RFU / manufacturer-specific) are reported with
  `normative: false` (`core/parser/vu_dispatcher.py::is_normative_record_type`);
* unknown trailing bytes are surfaced as hex (`raw_hex`, `raw_tail_hex`,
  `payload_hex`) instead of being decoded;
* `raw_tags` keeps the original bytes of every container;
* the sensor payload above is the worked example: decoded values *and* the raw
  payload, both labelled for what they are.

## 7. What the coverage audits do **not** claim

`scripts/coverage_audit.py` and `scripts/semantic_coverage_audit.py` answer
"were these bytes accounted for / semantically decoded?", not "is this
interpretation correct?". A file can reach 100 % tracked coverage while sections
of it are read by an empirical heuristic. Therefore:

* **100 % coverage is not a normative statement.** It never was, and this batch
  does not claim "all bytes are normative". The normative claim is made per
  structure, with its Annex reference, and only where the reference exists.
* The semantic audit cannot see *meaning*: a field name invented by a heuristic
  counts as decoded, which is why the record-level `confidence` marker and
  `metadata.heuristic_fields` — not coverage numbers — are the signal a consumer
  should use to separate fact from inference.
* Coverage also cannot see a *dropped* field: the old `VuCardIWRecord` walk read
  the whole record, so the bytes were "covered", while the previous-vehicle tail
  was silently discarded. Checking an offset table against the regulation is
  what catches that class of defect, which is what §3 does.

## 8. Scope of this batch

Implemented:

* `VuCardIWRecord` tails, both generations (offsets, code page, numeric flag,
  completeness/confidence markers).
* `confidence: low` at every Gen1 heuristic append site, and TREP 03 driver-only
  gain detection.
* Removal of the false sensor citation; labelling of the empirical sensor
  payload.
* `VuEventRecord`: the three missing Gen1 card slots (§3b).
* `CardSlotsStatus`: the two nibbles read as specified (§3c).
* Regression tests: `tests/unit/test_vu_card_iw_record_tail.py`,
  `tests/unit/test_vu_card_iw_reporting_surface.py`,
  `tests/unit/test_vu_g1_heuristic_labelling.py`,
  `tests/unit/test_vu_g1_event_slots_and_card_status.py`.

### The new fields are in the model and the JSON — and hidden from the tables

The `VuCardIWRecord` tail fields (`previous_vehicle`, `manual_input_flag`,
`manual_input_flag_meaning`, `record_bytes`, `record_complete`, `missing_bytes`,
`raw_tail_bytes`) are decoded data: they live on the record, appear in the JSON
export and are available to any consumer. They are **deliberately not** table or
report columns. The owner's rule is that the on-screen layout is preserved
exactly, and every new visible head would first need a translated label in all
33 locale catalogs — which nobody has produced. So the keys are listed in both
hidden-key sets (`core/utils/report_format.HIDDEN_KEYS`, `app/gui.HIDDEN_KEYS`),
exactly like `confidence`, `raw_hex` and the event/fault conformance bookkeeping,
and `tests/unit/test_vu_card_iw_reporting_surface.py` asserts that
`visible_columns()` of a record carrying them equals `visible_columns()` of the
same record without them.

Showing these fields is a *separate owner decision*: it needs 33 catalog entries
first, and it is not made here.

### Not done / deferred (recorded, not implemented)

* **Seal + serial subfield splitting** in the G2/G2.2 calibration extension
  (Annex 1C §2.71 `SealDataVu` / §2.72 `SealRecord` are currently read as raw
  hex, not as `equipmentType` + `extendedSealIdentifier` per seal).
* **`SensorPaired` (recordType 0x07)** — the G1 `SensorPaired` body is surfaced
  with a name and size but without a field-level decode.
* **The Gen1 calibration record dropped by the VIN / L-constant gates**: one
  sample declares 15 `VuCalibrationRecord`s and the parser emits 14, because
  `_decode_cal_record` rejects a record whose VIN or `lTyreCircumference` fails
  its plausibility gate. Tightening or relaxing that gate is a separate
  decision about a real value, so it was left alone.
* **Card-type names from `CardSlotsStatus`** (`0001` driver … `0100` company) —
  kept as `empty`/`occupied`/`reserved` on purpose (§3c): naming them would add
  user-visible text.
* **The workshop-card type of the Gen1 calibration** — the record's workshop
  `FullCardNumber` type byte is decoded but not interpreted into a card-type
  name.
* **The TREP 06 citation was wrong and is corrected**: Annex 1B §2.2.6 stops at §2.2.6.5, so the card layout is not there. The card download is the request in §2.2.2.9, the downloading protocol is §3 with the stored file format in §3.4.2, and the retrieval/storage rules are DDP_049/DDP_050 — the references in the code and docs now say that.
* A full field-by-field conformance verdict for every VU record type — the
  per-record `normative` verdict remains limited to Gen2 events and faults.
* A decoding of the sensor payload at a documented layout (none exists).
* **`decode_coded_text` inherits `decode_string`'s code-page table**, which has no
  KOI8-R/KOI8-U (codes `80`/`85`), and it strips a trailing `0xFF` byte that
  could in principle be a legal character. Both are shared with the pre-existing
  string decoder and were not changed here.
* **The Gen1 `manual_input` boolean** (kept for the day-detail view) is still
  `true` for the reserved flag values; the faithful fields are the numeric
  `manual_input_flag` and `manual_input_flag_meaning`.
* **`scripts/tachograph.asn` and `scripts/g2_g22_complete_structures.md`** still
  describe a different `VuCardIWRecord` layout and were not touched by this
  batch — read §3 above, not those files, for the decoded layout.
* **The Gen1 empty-slot filler in event card columns** (nation `WLD` / "No
  information available" instead of Gen2's em dash): pre-existing, left alone
  because normalising it would change a column the owner sees today.

No user-facing prose was added in any of this: locale catalogs are untouched.
The one place where the UI *content* changed is `CardSlotsStatus`: the same two
keys are now read from the nibbles the regulation specifies (corrected values),
and the value vocabulary gained the third word `reserved` for the unassigned
codes `0101`..`1111` — codes that previously read as `occupied`/`empty` by
accident.

## 9. All-TREP VU pass (generation 1, generation 2 v1, generation 2 v2)

A later pass worked through every transfer of the VU download protocol against
the primary texts. What changed is **decoding**, not presentation: no new
translatable label was introduced, and every key added for bookkeeping is in
both `HIDDEN_KEYS` sets (`core/utils/report_format.py`, `app/gui.py`).

### 9.1 Now decoded from the regulation

| Transfer | Decoded |
|---|---|
| G2.2 **TREP 00** | `DownloadInterfaceVersion` as two raw octets with the Annex 1C §2.60a codes; DDP_028a's "02,02 Hex" comment is carried alongside because the two texts of the same act disagree (`source_conflict: true`). No signature record belongs to this transfer, and the signature verifier says so instead of counting it invalid. |
| **Overview** (01/21/31) | `CardSlotsStatus` per `'ccccdddd'` nibble (short word unchanged), `CurrentDateTime` published to `metadata.current_datetime`, VRN decoded through its declared code page, certificates parsed with the existing CVC layer (trust stays a separate verdict). |
| **Activities** (02/22/32) | `EntryTypeDailyWorkPeriod` 0..5 (4/5 = "assumed by VU"), generation-local condition meanings, GNSS `0°/0°` as a real fix with ±90°/±180° range checks, GNSS-place variant chosen by the section's TREP, `PreviousVehicleInfo` + `ManualInputFlag` (already done at `6d72b34`), per-day IW association, zero-change days. |
| **Events & faults** (03/23/33) | Generation-1 point-2.70 table (from the readable consolidated list: `0A`H Vehicle Motion Conflict) and the two generation-2 versions; over-speed and power-interruption records inherit the section version; short/empty time adjustments are kept with a completeness flag instead of being dropped. |
| **Detailed speed** (04/24) | The normative 64-byte block is kept under the aggregated run with all 60 samples (FF = "no information"), and a block with an unusable time is kept rather than skipped. |
| **Technical data** (05/25/35) | `ExtendedSerialNumber` (serial, BCD month, two-digit year suffix, manufacturer-specific type, registered manufacturer) for VU/sensor/coupled/calibration/card serials; `ExtendedSealIdentifier` (`manufacturerCode` 2 + `sealIdentifier` 8); calibration variants 222/252 chosen by the section generation; `CardStructureVersion` halves; the G1 **activation calibration** with empty VIN and `l = 0` is no longer gated away. |
| **Card download** (06) | Inside a VU stream the region is bounded by the card's own STAP framing and handed to the card EF decoder; the resynchronisation fallback, if ever needed, is labelled in the report. |

### 9.2 Structural claims, and what they do not claim

* **Array order** is checked per section against Appendix 7 of Reg. (EU)
  2021/1228 (DDP_029…DDP_033, printed as text in that act) and reported in
  `metadata.vu_section_schema`: missing, out-of-order and unexpected arrays,
  plus zero-record arrays (which are *normative* for empty sections). Every real
  download validates `complete`. The check is descriptive — a schema defect is
  not a recovery route and never sets `metadata.heuristic_fields`.
* **Completeness** now requires that the walk consumed every byte: remaining
  bytes are counted (`vu_walk_truncated_bytes` / `_g1_walk_trailing_bytes`) and
  a byte-skip is counted too (`vu_walk_resync_bytes`). A cut signature can no
  longer report a complete download.
* **Signature structure ≠ cryptographic verification.** The per-TREP ECDSA
  verdict is unchanged and separate.

### 9.3 Explicitly unresolved (no source, nothing invented)

* `EntryTypeDailyWorkPeriod` — **resolved**: generation 1 assigns 0..5 (Annex 1B
  §2.51) and generation 2 adds the two GNSS-based values 6/7 ("Begin/End, related
  time based on GNSS data", Reg. (EU) 2016/799 Appendix 1 §2.66). Reg. (EU)
  2021/1228 replaced that block's prose with "according to ISO/IEC8824-1" and its
  ASN.1 figure lists 0..3 only, so 6/7 keep the 2016 meaning (status
  `assigned (Reg. 2016/799 sec. 2.66; 2021/1228 ASN.1 figure lists 0..3 only)`) —
  they are **not** newly authorised by the 2021 act. Codes above 7 stay
  `unknown`; generation 1 reports 6+ as `not assigned`. Both the VU place route
  and the card place route use the shared helper, so a place with 6/7 is
  published as a begin/end instead of being dropped.
* `digitalMapVersion` — **resolved as a type**: Reg. (EU) 2021/1228 prints the
  ASN.1 as `VuDigitalMapVersion ::= IA5String (SIZE(12))`, so the generation-2,
  version-2 `VuIdentification` ends at 138 bytes and the twelve octets are IA5
  (ASCII) characters. The decoder reports `valid (IA5String(12))` or
  `invalid IA5 (kept raw)` and keeps every byte after offset 126. What the
  characters *mean* (any date/century grammar or an official-map identifier) is
  not stated by the regulation and is deliberately not invented.
* The `ITSConsent` BOOLEAN wire rule — ASN.1 notation alone does not establish
  BER/non-zero; the measured low-bit reading is kept next to the raw octet.
* `manufacturerSpecificEventFaultData` octets — only the `ManufacturerCode` byte
  has a published vocabulary.
* Manufacturer-specific RecordTypes (`80`H..`FF`H) — no layout exists; the walk
  reports them as unmapped/schema-incomplete rather than inventing fields.
* The DDP_029 vs data-dictionary naming of the Overview registration array
  (`VehicleRegistrationNumberRecordArray` vs `VehicleRegistrationIdentification`)
  — both are accepted and the conflict is documented; no erratum is claimed.

No compliance statement is made for the unresolved items above, and none of them
is presented as a decoded field.

## 11. Fallback policy — integrity is not decodability

The heuristic route exists for one situation only: **the normative walk could
not decode data** (a declared structure does not fit the bytes, a section is
unknown/misplaced, a record size contradicts the standard, a normative decoder
raised). A download whose *records all decoded* but whose trailing bytes are
short is an **integrity** finding, and it is reported, never "recovered":

| Situation | Where it lands | Heuristic scan |
|---|---|---|
| final RSA/ECDSA block shorter than the normative length | `metadata.vu_integrity`: `{trep, status: signature_truncated, missing_bytes, trailing_bytes}`; `trep_report.complete_walk = False`; WARNING "VU download incomplete" | **no** — the data was decoded |
| bytes after the last complete message/signature | `vu_integrity … status: trailing_bytes` | **no** |
| RecordArray/array declares more bytes than exist | `vu_integrity … status: array_truncated` (Gen2 fails closed as partial, as before) | **no** — the sections that were read are decoded |
| count/size inside the DATA part contradicts the bytes, or an unparsable marker remains | not decodable | yes, declared (`decode_paths.fallback`, `heuristic_fields`, WARNING) |
| a **normative decoder raised** | our defect, not a damaged file | yes, declared with cause `normative_decoder_exception` → classification `decoder_defect_suspected`; the completeness flags of the failed walk never relabel it |
| a section's Appendix-7 array list is incomplete (missing, out of order or unexpected arrays) | structure violation | no — the records are already emitted; a `schema_violation` entry in `metadata.vu_integrity` makes the download partial |
| a lone `0x76` (first byte of a truncated marker) at EOF | integrity: `trailing_bytes` | no — only `0x00`/`0xFF` fill counts as padding, so the download is partial |

Evidence (damaged variants of the local corpus, offsets only): cutting the very
last byte of a signed generation-1 download used to switch to the byte scan and
add low-confidence duplicates (calibrations 7→13, certificates 2→4); it now keeps
the intact record counts, reports `signature_truncated` with `missing_bytes = 1`
and stays on the normative path. Gen2 `truncate1` variants behave the same way
(`array_truncated`, partial, no fallback).

### 11.1 `metadata.decode_paths.fallback_reasons`

When a backup route runs, the reason is recorded as a structured fact instead of
a sentence alone (model-only, hidden from tables and exports):

```
{"route": "vu_walk_incomplete", "trep": "0x05", "offset": 123456,
 "cause": "file_truncated", "detail": "...", "classification": "file_damaged"}
```

The cause vocabulary is closed (`core/parser/fallback_reasons.py`):

| cause | classification | meaning |
|---|---|---|
| `file_truncated` | `file_damaged` | EOF inside a declared structure |
| `count_exceeds_eof` | `file_damaged` | a declared count/size points past the data |
| `size_mismatch` | `file_damaged` | a record size contradicts the regulation |
| `unknown_or_misplaced_section` | `file_damaged` | unknown marker / marker where its transfer does not define one |
| `schema_violation` | `file_damaged` | the array order/placement does not match Appendix 7 |
| `normative_decoder_exception` | `decoder_defect_suspected` | our decoder raised on a structurally complete section |
| `normative_layout_not_matched` | `decoder_defect_suspected` | intact structure the normative layout did not read |

A section-level route (a heuristic sub-parser, the byte scan) inherits the cause
the caller already established, so a truncated file is never relabelled as a
decoder defect by the section that had to be scanned. All 19 intact local files
have an empty list; the damaged variants that fall back report `file_truncated`
(see `.audit/AUTHOR.md` for the per-variant table).

### 11.2 The three record-count differences on damaged variants

All three are normative gains, not regressions; each has a unit test.

| Variant (bytes touched) | baseline → candidate | why |
|---|---|---|
| `07-corrupt_header` — two octets of the FIRST section header | `vu_record_arrays` 35 → 36 | the candidate walks the `76 00` download-interface transfer of DDP_028a as a section (`test_interface_version_section_is_recognised_and_consumed`); the baseline treated those bytes as junk, so the count lacked the transfer that exists in the file |
| `09-corrupt_header` / `09-truncate1` — inside the calibration array | `calibrations` 4 → 5 | the activation calibration ("parameters known at VU activation": empty VIN, `l = 0`) is no longer deleted by the non-normative acceptance gate (`test_g1_activation_calibration_with_empty_vin_and_l_zero_is_kept`) |
| `11-truncate1` — the final marker byte | `activities` 0 → 1 | a downloaded day with no ActivityChangeInfo is a day: it is emitted with an empty change list and `source: "vu_trep02"` (`test_g1_zero_change_day_is_emitted`). The variant's scan re-reads the same day body, so the gain shows up on the fallback route too |

## 12. Stored records, integrity and the value gates

The owner's rule after the blind reviews: *normative decoding for every TREP; a
stored record that the counters declare is never dropped on the normative path — an
unusable value is withheld (`None`/N/A) next to the raw value and an explicit
status, never the record; plausibility windows are heuristic-scan gates only.*

What that changed:

| Area | Rule now |
|---|---|
| Emission (`_emit_section`) | every stored record reaches the results; `metadata.vu_section_schema` carries `stored_records`/`emitted_records`/`dropped_records` per array and a difference makes the walk partial |
| Times | `TimeReal` is a uint32: the ISO value is published only inside the calendar the app renders, otherwise `None` + `*_raw` + `time_status` |
| Record sizes | one shared rule (`CANONICAL_RECORD_SIZES`, version-aware for 56/57, 40/41, 126/138): exact size → normal confidence, any other size → incomplete/low with the canonical prefix and every extra byte in `raw_tail_hex` |
| De-duplication (G1) | identity = message identity + record position; a *different* body decoding to the same values is the same record re-read. Field tuples are never the identity |
| Generation 1 overview/activities | blank VIN/plate/company is a legal unset value; the 433-byte body and the byte counts are the structural proof, not field values |
| Card download inside a stream | bounded by the card's own two-byte STAP length (≤ 0xFFFE). A `76 06` wrapper keeps G1 framing but the card inside keeps its own generation |
| Section structure | duplicates, unexpected arrays, an out-of-order slot, a missing/duplicated signature array and a signature size outside 64..132 are INTEGRITY findings (`metadata.vu_integrity`, partial) — never a reason to re-scan |
| Calibration | `CalibrationPurpose` is generation-aware (G1 stops at 04); the variant label names the size actually decoded, with `calibration_variant_expected`/`_mismatch` beside it |

## 13. A TREP 06 envelope and the embedded card

Two shapes carry a card image: a **stand-alone** file that is the card plus the
VU's `76 06` header, and a **card section inside** a VU stream.

* Stand-alone: `core/parser/card_envelope.py` recognises the envelope structurally
  (STAP walk, first element a card file, the stream closing at EOF or at the
  tolerated `76 00` trailer) and the engine parses `raw[2:]` through the plain-card
  pipeline — same generation detection (including the `Tachograph_G2` DF), same EF
  signature verification, same certificate chain, same registry — then shifts every
  offset by two and records `metadata.envelope`. The file is *not* a VU stream: no
  TREP completeness report is produced. A header whose card image does not close is
  not an envelope; it stays on the VU path and reports
  `card_envelope_incomplete` in `metadata.vu_integrity`.
* Inside a VU stream: the bounded region is parsed by the same plain-card pipeline
  and its semantic keys are merged (generation-2 card EFs included), with its own
  verdict, generation and EF counts reported per region in
  `metadata.embedded_card_verdicts`. The VU keeps its own TREP decode and its own
  verdict; the two are never folded together.

A wrapped file must never be more or less trusted than its plain twin: for every
damage class (a flipped EF byte, a missing signature element, a missing certificate,
a cut inside the last element) the wrapped and plain routes print the same
`integrity_check` and the same EF verdicts, and a cut image is never `Verified`.

## 14. Presentation coherence

One row or column per datum, in the density and vocabulary of its neighbours:

* a decoded `ExtendedSerialNumber` is one compact scalar
  (`<decimal serial> · MM/YY · manufacturer short name`); an invalid BCD monthYear
  shows the raw two bytes, the year stays two digits and no status text is shown.
  Where a serial was already displayed as hex the compact form is appended to the
  same cell, never replacing it;
* the three calibration TimeReals are one set of timestamp columns carrying date and
  time of day (no duplicate `…Full` columns; the ISO values stay in the JSON);
* `Current Date Time` is the first row of the Overview panel in every generation that
  stores it, and `Download Interface Version` is one row for the files that carry the
  transfer (the DDP_028a conflict stays in the JSON and here);
* every new label is translated from each catalog's own vocabulary, and no two
  columns of one table may translate identically (pinned by a test over the catalogs);
* a partial download reaches the user through the existing completeness channel
  (`metadata.vu_integrity` → `trep_report.is_partial`/`complete_walk` → the GUI banner
  and the export TREP sheet) — no new text and no new UI.

## 15. The transfer header in front of a card image (customer notice)

Some tools save a card download *exactly as the vehicle unit relayed it*, so the file
starts with the SID `76` ("Positive response transfer data", Annex 1B §2.2.2.10 /
DDP_012) and the TREP `06` (card download), followed by the card's own TLV records
(tag = FID+`00`, signature = FID+`01`, two-byte length, the signature TLV directly
after its file — DDP_041/042/044/046). The standard storage form of a card file has no
such prefix: DDP_050 requires stripping headers, SIDs, TREPs, sub-message counters and
checksums, while DDP_034 keeps SID+TREP for *VU data transfers* — which is precisely
why a tool that saves a transfer verbatim produces the prefixed form.

Neither form is corrupt and this reader decodes both identically (`§13`). Because other
software rejects the prefixed form, the application says so instead of leaving the
customer guessing:

* the window adds ONE informational bullet to the established integrity list — on a
  healthy file the banner says `{count} note — click for details` (plural
  `{count} notes — click for details`) with a neutral
  icon (the File Info document mark already used elsewhere, never the warning
  triangle); with a real warning present the banner keeps the warning wording and
  counts only the warnings, and the dialog lists the warnings first and the note
  after them: the file is a card image downloaded
  through the vehicle unit, the two leading bytes are the transfer header kept by the
  saving tool and not the standard storage form, some other programs report such a
  file as corrupt, and the card data are complete with its signatures verified
  normally. It is phrased as a note — the file keeps its own verdict (`Verified` where
  the signatures verified) and every real warning still fires unchanged;
* the report summary carries the same clarification as a `Transfer header` row, so
  the PDF/Excel/CSV exports say it too (and a plain card carries no such row).

The notice is driven by the same model marker the envelope path already writes
(`metadata.envelope`); a card embedded inside a VU stream is *not* the standalone
storage-form question, so it does not get the notice — there the card's own verdict and
generation are reported per region in `metadata.embedded_card_verdicts`.

### 15.1 Verdict wording and empirical extensions

* The transfer-header notice never asserts the card's verdict: it states the *form*
  fact (a relayed card image, the kept SID+TREP 06 header, DDP_050) and points at the
  separately reported signature verdict, so a tampered wrapped card shows the real
  warning without the note contradicting it.
* A schema finding is reported as `Section structure (schema violation): <trep>:
  missing/out of order/unexpected [...]`; "the structural walk did not reach the end
  of file" is reserved for a truncated walk, and the completeness bullet is emitted
  only when a mandatory section is actually missing.
* Unexpected array types outside the normative enumeration (RFU `25`-`7F`,
  manufacturer-specific `80`-`FF`, and the observed `29`/`40`/`60` extensions) are
  recorded as `unmapped_record_type` observations: the download stays complete and the
  bytes stay raw.
* Trailing bytes are partial in **both** generations: a lone marker prefix or a
  truncated marker is `trailing_bytes`, only `00`/`FF` fill is padding.

### 15.2 Record identity and the recovery scan

A stored record's identity is `<identity>#<kind><index>`. The deterministic walk uses
the section-marker offset as `<identity>`; the byte-scan recovery passes the same
marker offset for the bytes it finds, so

* a re-read of bytes the walk already decoded collides with the walk's record and is
  dropped (no second copy — the regression this section records),
* two byte-identical messages at different offsets stay two stored records,
* one body without a position (a direct parser call) falls back to a content hash.

The transfer-header notice is card-type neutral ("Card image downloaded through the
vehicle unit …"): the envelope is keyed on the transfer header, so a company or
workshop card relayed by the VU carries the same `76 06`. A multi-card file with a
trailing `76 00` trailer remains deliberately out of scope for `trep06_card_regions`.

### 15.3 Manufacturer extensions are shown, not hidden

Data outside the regulation is displayed like everything else and explained as
information:

* the observed co-driver array (`0x29`, seen on Stoneridge V6006) is the
  `Co-Driver Activities` section — it is not part of the Annex 1C array list and its
  description says so;
* record arrays with a type that has no regulation-defined name (RFU `25`-`7F`,
  manufacturer-specific `80`-`FF`) are the `Manufacturer Extensions` section: one row
  per type with the code, the declared record size, the record count and the raw
  bytes, so a customer can see that the file carries an extension even when its
  layout is unknown;
* every such section carries the same informational note (`EMPIRICAL_NOTE`,
  `section_description()`): the layout is manufacturer-specific or empirical, no
  regulation defines the fields, the values are read with low confidence and the raw
  bytes are preserved — information, not a defect. The note never softens a real
  warning elsewhere, and a file with these sections is not partial, declares no
  fallback and sets no heuristic field.

### 15.4 Decode TREP by TREP

Every TREP is decoded by the normative decoder first. When a unit fails (its handler
raises or reports a structural failure) the heuristic runs **on that unit's byte range
only** and the next TREP resumes normatively from the verified marker; the scan is
handed the slice plus its file offset, so it can neither read outside the unit nor
publish a record under a foreign identity. Per-unit provenance is published in
`metadata.vu_units` (`{trep, offset, length, path}`), failed units additionally in
`metadata.vu_heuristic_units` and in `metadata.heuristic_fields` (`vu_trepNN`). An
intact file has only `normative` units and never touches the heuristic; a file with a
heuristic or unreadable unit is partial; manufacturer extensions are not failures.

### 15.5 Every byte belongs to a unit

After the walk, every byte range that no normative unit covers — a truncated last
message, junk, a resync remainder, the header of a late section, a TREP 00 interface
body — becomes **one zone unit** (`trep: 0x00`) with a `reason`. The scoped scan is
offered exactly those bytes (and their file offset); if it adds records the zone is
`heuristic` (and the sections stay marked), otherwise `unreadable`. The invariant
`sum(unit.length) == file size` is published as `metadata.vu_units_cover_file` and
asserted for the intact corpus, the mocks and the damaged variants. The units are shown
as the `Decode units` section in the window and in every export.

### 15.6 A message cut at its tail is read normatively up to the cut

Records inside a message are fixed-size sequences, so the complete records before a
truncation point are decoded by the *same* handler with the counts clamped to what fits
(`_complete_prefix_body` for the G1 TREPs 01–05, `floor(available / rs)` for the G2/G2.2
RecordArrays), and only the cut remainder becomes a failed range (one incomplete record,
declared `unreadable` or `heuristic` when the scoped scan recovers something). The
message/array header stays with the normative part, so the units still tile the file
exactly. Nothing is fabricated: a message whose header is itself cut, or whose layout
has no fixed record size, stays wholly unreadable, and the file keeps `is_partial`.

### 15.6 One truth across units, flags and screens

0x00/0xFF fill after the last message is *padding* — declared as a `padding` unit so
every byte is accounted for, and not a finding (any other trailing byte is an
`unreadable` unit with a `trailing_bytes` finding and a partial file). The unit list is
published at the top level of the parse result, which is where the GUI, CSV, Excel and
PDF read it, so the `Decode units` section actually renders. A schema violation stays a
*normative* section (its records were decoded) and is reported as a finding; the runtime
banner takes that bullet from the same helper the tests call. A walk that declared the
zones instead of scanning records the route `vu_walk_incomplete`, which says what ran.

### 15.6 A cut record says so

A published record whose own payload the file cut carries `truncated: true`, the
`declared_changes_count` when the header was readable, and an informational `note`
that every surface renders (a `Note` column appears in that section's table only
when such a record exists). Complete records never carry it, and no verdict of the
file changes because of it: it is information, never an error. Card files are out of
scope — their cut elementary files are declared by the card envelope.

### 15.6 Not-available sentinels are not values

CPR_072 gives every field a "not available or not requested" value (the FF range of its
width). OdometerShort (Annex 1C App.1 §2.113) is 3 bytes with an operating range of
0..9 999 999 km, so 0xFFFFFF is *not* 16 777 215 km. One helper
(`core.decoders.common.odometer_km`) is now used by every VU decoder that reads an
odometer, in G1, G2 and G2.2; it returns `None` for the sentinel and for anything
outside the operating range, keeps the raw value on the record
(`odometer_*_raw`), and the "not available" rendering is the same one the card
decoders already produced. The same rule applies to the 4-byte forms of the field.

### 15.7 A flood costs linear time and memory

The structural walk used to record one interval per byte, so a file of a single
repeated byte grew the tracker without bound (~600 MB per MB) . Adjacent intervals of
the same label are now one interval, and `MAX_COVERAGE_RANGES` freezes the list for
pathological inputs: the parse then records a `COVERAGE_RANGE_CAP` finding and marks
the file partial, never silently short of coverage. Measured on floods of 0x76, 0x00
and random bytes at 1, 4 and 16 MB: 16 MB now parses in ≤5 s with a flat ~65 MB RSS.
