# Frequently Asked Questions

---

### What is a .ddd file?

A `.ddd` file is a binary download from a digital tachograph. It contains all recorded data from a specific period: driver identity, vehicle information, daily activity records (driving, work, rest), GNSS (GPS) positions, events, faults, and digital signatures that prove the data has not been tampered with.

There is no standard tool to open `.ddd` files on a normal computer. This application is designed to fill that gap.

---

### What's the difference between driver card and VU files?

| | Driver Card (Carta) | Vehicle Unit (VU) |
|---|---|---|
| **Source** | Downloaded from the driver's personal tachograph card | Downloaded from the tachograph unit installed in the vehicle |
| **Contains** | One driver's activities across multiple vehicles | Activities of all drivers who used that vehicle |
| **Typical use** | Driver monitoring | Fleet management, vehicle usage analysis |

The application detects the file type automatically and adapts the section tree accordingly (e.g., VU-specific sections such as sensor pairings, company locks, and detailed speed blocks only appear for VU files). Detection is content-based, so a driver-card image wrapped inside a VU download is still recognised and shown as a driver card.

---

### What about `.V1B`, `.C1B`, `.TGD`, or `.ESM` files?

These are mostly **the same EU tachograph download with a different file extension**, chosen by a country or by the download software rather than by a different data standard:

- **`.V1B`** — vehicle unit (mass memory), French naming.
- **`.C1B`** — driver card, French naming.
- **`.TGD`** — vehicle or driver file, Spanish naming.
- **`.ESM`** — vehicle or driver file produced by some third-party download tools.

The actual tachograph content is defined by the EU specifications (Annex 1B / Annex 1C), not by the extension. When the file holds the raw binary download, it is the same data as a `.ddd`, and you can open it by choosing **All Files** in the open dialog (or renaming it to `.ddd`).

The main exception is `.ESM`: some tools wrap or compress the payload (for example inside an archive) or emit a non-binary export. In that case the extension alone is not enough — the raw download has to be extracted first. If one of these files does not open, please open an issue with an anonymized sample so support can be confirmed.

---

### What do G1, G2, and G2.2 mean?

These are the three generations of digital tachographs:

- **G1 (Generation 1)**: The original digital tachograph standard (Annex IB of Reg. (EEC) No 3821/85, since replaced by Reg. (EU) No 165/2014). Uses STAP encoding.
- **G2 (Generation 2)**: First-generation Smart Tachograph (Annex 1C, Reg. EU 2016/799). Uses BER-TLV encoding. Adds GNSS recording and remote communication.
- **G2.2 (Generation 2.2)**: Smart Tachograph version 2 (Annex IC as amended by Reg. (EU) 2021/1228; Reg. (EU) 2023/980 added a transitional version for Galileo OSNMA). Adds new fields (border crossings, load/unload operations, trailer registrations) and enhanced security.

The application detects the generation of a vehicle-unit download from its file header (`0x7631` = G2.2, `0x7621`/`0x7622` = G2, other leading TREP markers = G1). Driver cards carry no such header: their generation is decided from generation-specific evidence in the decoded card data.

---

### Why are some GNSS positions missing?

GNSS positions are recorded by the tachograph at specific intervals (typically when the vehicle starts, every 3 hours of accumulated driving, and when it stops). Not every minute of driving has a GPS coordinate. Additionally, G1 tachographs do not have GNSS capability at all. Gaps in position data are normal and expected.

---

### What does "byte coverage" mean?

Byte coverage is the proportion of the `.ddd` file that the parser can interpret. Full coverage means every byte was accounted for (decoded data plus recognised padding). The reader sweeps any bytes missed by the structural walk and classifies them as padding or tracked unknown ranges, so undecoded regions are never silently dropped. All test files in the project achieve full coverage.

---

### What happens with a corrupted or partial download?

The parser is deterministic-first and resilient: it decodes according to the EU specification wherever possible, and falls back to best-effort recovery only when needed. For VU downloads it reports **TREP completeness** (which mandatory sections are present, missing, or suspect). If a file is genuinely partial or corrupted, the reader shows a **CORRUPTED / PARTIAL FILE** page listing what was recovered and what was discarded. Anything reconstructed by salvage is clearly flagged as low-confidence, so it is never confused with cleanly decoded data. An unusable value — an odometer at its "not available" sentinel, a timestamp outside the calendar the reader can render — is reported as not available beside the raw number it came from, and the record that carries it is still listed: the value is withheld, never the record. Plausibility windows only gate the recovery scan; they never delete a record the file declares.

---

### Does the tool check driving-time rules (EU 561/2006)?

Only indicatively. The tool is first a **parser and integrity validator**, and it adds an indicative analysis of a driver card against the driving-time, break and rest rules of Regulation (EC) No 561/2006, plus a check of the country entered at the start and end of the daily working period (art. 34(7) of Regulation (EU) No 165/2014) and a note on the time with the card out that no manual entry covers (art. 34(3); information only, never a result). The window shows it in the **Daily Activities** of a driver card (a *Reg. 561/2006 + 165/2014* column, two cards and an explanation panel; see the [GUI guide](gui_guide.md#driving-and-rest-times-regulation-ec-no-5612006)); the command line has `--rules` and the monthly `--period-report` (see the [CLI guide](cli_guide.md)). Results the card cannot decide — for example periods it did not record, whether a driver in a crew (multi-manning) was helping during a break in the vehicle, or whether there was a second driver during entries made by hand without the card — are reported as *indeterminate*, never as infringements; the report lists the provisions it does not model. It is not type-approved control software, its results have no legal value, and it does not estimate fines. Vehicle-unit downloads are not analysed. Under the results the window shows a small line, *Indicative only; not a legal determination.*, and a link, *What is not assessed ›*, that opens the list of provisions the analysis does not cover.

---

### Why does a result say "To be checked" and not "Infringement"?

Because the card cannot decide it. The program never assumes driving: a period the card did not record (card not inserted, missing days) can only make a result *To be checked*, and so can some two-driver (crew mode) cases (including entries made by hand without the card, which do not say whether there was a second driver), driving recorded as out of scope, a ferry or train crossing, or a derogation that depends on facts the card does not hold (the kind of transport, where a rest was taken). Select the day: the panel under the table says which of these applies and what to check. The *Transport type* menu above the table only removes the derogations of the other sector; it does not prove that one applies.

---

### Is the program official control software?

No. It is open-source software, not official or type-approved control software; what it shows has no legal value, and the original `.ddd` download is the reference. Where the program judges the data (the 561 results, the speed figures, the calibration status) it says so in a small line under the result, and **Help › Legal notice** (an item of the Help menu on macOS, a button of the Help window elsewhere) holds the full notice. For legal questions, use the official texts on EUR-Lex. These are the program's own statements, not legal advice.

---

### Why does the vehicle say "EXPIRED" for a file downloaded long ago? And what is the 90 km/h?

The calibration status is counted from **today's date**, not from the day the file was downloaded, and the page says so ("EXPIRED (N days ago, as of today)", "Due in N days (from today)"). In *Detailed Speed*, *Time above 90 km/h* and *Periods above 90 km/h* are measured against a fixed 90 km/h chosen by the program; it is not the speed limit of the vehicle or of the road. The chart's line is the authorised speed set at the last calibration when the file holds one, and "Reference 90 km/h" otherwise. The *Overspeeding events recorded by the unit* are the tachograph's own, with its own threshold and duration.

---

### Is my data secure?

Yes. All processing is **local** — your `.ddd` files never leave your computer. There is no cloud upload, no telemetry, and no data sharing. Signature verification uses the ERCA root certificates bundled with the application in the `certs/` folder.

---

### How do I report a bug?

Open an issue on the [GitHub repository](https://github.com/Syax89/DDDTachograph_Reader/issues). Please include:
- The operating system you're using
- The `.ddd` file generation (G1, G2, or G2.2)
- A description of what happened vs. what you expected
- Any error messages displayed

---

### What regulations are supported?

- **Reg. (EU) No 165/2014**: the tachograph regulation (it repealed Reg. (EEC) No 3821/85)
- **Reg. (EEC) No 3821/85, Annex IB**: first-generation (G1) specification
- **Implementing Reg. (EU) 2016/799, Annex IC**: Smart Tachograph specification
- **Implementing Reg. (EU) 2021/1228**: Smart Tachograph version 2 (amends Annex IC)
- **Implementing Reg. (EU) 2023/980**: transitional version 2 tachograph and Galileo OSNMA (amends Annex IC and 2021/1228)
- **Reg. (EC) No 561/2006**: driving and rest times, for the indicative analysis only (the Daily Activities results of a driver card, `--rules` and `--period-report`)

---

### Can the tool edit or modify .ddd files?

No. The application is **read-only**. It parses, analyzes, and exports data from `.ddd` files but never modifies them. This ensures the original file remains forensically intact.

---

### Does the tool work on Linux?

Yes. Releases include a **Linux x86_64 Flatpak** alongside native Windows
and macOS builds. It needs Flatpak and, on Wayland, XWayland. Running from Python
source also works. See the
[Linux installation guide](installation.md#linux-flatpak-x86_64) for downloads,
installation, updates and sandbox permissions (home read/write, no network).

---

### In which languages is the interface available?

34: English, the 23 other official EU languages, Norwegian, Icelandic, Russian,
Ukrainian, Belarusian, Turkish, Serbian, Bosnian, Albanian and Macedonian. The
language button in the top bar lists them, each in its own script, and remembers
your choice. English stays the default, and anything a translation does not cover
falls back to English.

Labels **decoded from the file** (activity names, country names, record purposes,
event descriptions) stay exactly as the decoder names them unless you tick
**Translate file contents** in the same menu. Free text from the file — names,
addresses, plates — identifiers and timestamps are never translated.

---

### Why is my exported report in English?

Exports are deliberately language-neutral: they are the artefacts people file,
share and compare, so they are written in English whatever the interface language
is. The interface language and the *Translate file contents* switch do not change
them.

---

### Can I open a file without the file dialog?

The window accepts a dropped `.ddd` file (one file at a time; if you drop several,
the first is opened and the status bar says so), and the empty pane lists the last
8 files that were parsed successfully. Both are one click away from the same open
action as the dialog. If drag & drop is unavailable in your build, the hint is not
shown and everything else works unchanged.
