# GUI Guide — Tacho Explorer

The desktop application (**Tacho Explorer**, `app/gui.py`) provides a two-pane explorer for digital tachograph data: a regedit-style section tree on the left and, on the right, either an Excel-style data table or an interactive chart.

---

## Launching the Application

- **Windows**: Double-click `TachoReader.exe`.
- **macOS**: Right-click `TachoReader` → Open.
- **From source**: `python -m app.gui` from the repository root (running
  `python app/gui.py` by path fails: the package root is not on the import path).
- **With a file already open**: `python -m app.gui path/to/file.ddd`.

The packaged builds also answer `--version` (on Linux:
`flatpak run io.github.Syax89.TachoReader --version`).

---

## Product Tour

![Product tour](https://raw.githubusercontent.com/Syax89/DDDTachograph_Reader/master/docs/screenshots/product-tour.gif)

*Activity dashboard · daily activity timeline · speed dashboard · detailed speed graph. Preview uses synthetic test data: generated files, no real driver or vehicle.*

---

## Top Bar

| Control | Action |
|---------|--------|
| **Open DDD file** | Opens a file dialog to select a `.ddd` file |
| **Export** | Drop-down menu: *Pseudonymise personal data*, PDF (.pdf), Excel (.xlsx), CSV (.csv), JSON (.json), GPX (.gpx), KML (.kml) |
| **Language** (globe) | Shows the active language; opens the language menu (see [Languages](#languages)) |
| **Help** | Opens the Help window with the **Legal notice** and the project's links (Windows and Linux only — on macOS it is a menu, see [Help and About](#help-and-about)) |
| File label | Name of the currently loaded file |
| Integrity status | Quiet while the file verifies cleanly; the verdict (or a warning) otherwise, readable in full on hover |
| Generation badge | Detected generation (G1, G2, G2.2) and file type (Card / VU) |

The **status bar** at the bottom of the window carries the messages and, at its
right end, the **integrity banner**. The banner is shown only when there is
something to report — a warning, or a note about the file's form — click it (or
Tab to it and press Return/Space) for full details.

A file is parsed while the window stays responsive: a progress bar appears in
the status bar and keeps moving until the file is on screen. Open and Export are
disabled for the duration; a second open, a drop or a language switch during a
load is refused rather than queued.

If a file fails to parse, the error appears once loading has finished, the
previous file's name, generation badge and integrity banner are cleared so they
cannot be attributed to the file that just failed, and — if a file was loaded
before — its data stays on screen and exportable, with a status line naming it.
With nothing loaded before, the pane returns to the empty state.

### Before a File Is Open

The right pane starts on an empty state rather than a blank table: a large
**Open a DDD file** heading with the same open action as the top bar, and below
it **Recent files** — the last 8 files that were parsed successfully, each with
its name in bold and its folder underneath. Clicking one reopens it. Entries
whose file is no longer there (an unplugged USB stick, a deleted download) are
hidden until it comes back; a file that fails to parse is never added.
**Clear recent files**, under the list, forgets them all at once (the paths
often name a driver, a card or a plate); no file is deleted from the disk.

When drag & drop is available, a muted **or drop it here** line sits under the
button: dropping a file on the window opens it exactly like the dialog does
(folders and files that no longer exist open nothing and the status bar says
so; dropping several files opens the first one). If the optional
`tkinterdnd2` package or its platform binary is missing, the hint is not shown
and everything else works unchanged.

### Help and About

Where the entry point sits depends on the platform; the contents do not.

- **macOS** — a **Help** menu in the menu bar, holding the project's addresses.
  macOS adds its own search field to that menu. **About** stays where macOS puts
  it, in the application menu (the one named after the application), and shows
  the reader's name, version, licence and credits. `Cmd+?` opens the same Help
  window instead of an empty system panel.
- **Windows and Linux** — a **Help** button at the end of the toolbar opens one
  window with the same text and the same addresses. `Esc` closes it.

Both entry points also hold **Legal notice**: an item of the Help menu on
macOS, the first button of the Help window elsewhere (and when `Cmd+?` opens
it). It opens a short window saying that the program is not official control
software, that what it shows has no legal value, that the original `.ddd`
download is the reference, and that where the program judges the data its
result is indicative and not a legal determination. It points to the official
texts on EUR-Lex (Regulations (EC) No 561/2006 and (EU) No 165/2014) and links
to [what the program does not assess](#indicative-results-and-the-legal-notice).
`Esc` closes it.

The addresses are the project on GitHub, **Report an issue**, **Releases**, and
**Buy me a coffee** (the optional donation link the project publishes). They open
in your browser; on macOS the system opener is asked directly, so following a
link does not add a second application icon to the Dock. Only one Help window is
open at a time — choosing Help again brings the open one forward; the same goes
for the Legal notice window.

### Summary — the view a file opens on

A loaded file opens on **Summary**, the first node in the tree. It is a
single page of labelled rows, in this order:

| Block | What it shows |
|-------|---------------|
| **File** | File name, the period the records cover and, when it is past the legal maximum, the download interval |
| **Integrity** | The verdict, download completeness and any recovered-data note |
| **Cardholder** | Driver or cardholder identity (driver-card files) |
| **Vehicle** | Plate, VIN, registration nation and tachograph facts (VU files) |
| **Totals** | Drive, Work, Rest, Available, Unknown and Total in `h:mm`, plus days with activity |

A one-line note under the title of the Summary says what the verdict is: a
technical check, not an official verification, and certificate revocation is
checked only against the list built into this version of the program.

The block order is deliberate: a warning can never sit below the fold of a small
window. Section headers carry an icon, and a value wider than the panel is
revealed in full when you hover over it — translated integrity verdicts are long,
and they are never silently cut.

**Download interval** appears only when the days with a recorded activity since
the previous download recorded in the file exceed the maximum of Regulation (EU)
No 581/2010 (28 for a driver card, 90 for a vehicle unit), or when the file does
not reach back to that download (then calendar days, and no conclusion). It is
the same rule as the note in the exports. It is measured on the file's data,
not on the actual download dates: hovering over the row, or selecting it with
the keyboard, says so. Like every computed judgment it has the small note and
the *What is not assessed* link under the panel. **Help › Legal notice** recalls
the 28 / 90 / 56-day limits.

### Integrity Status

The integrity banner stays quiet when a file verifies cleanly. It only appears when there is something worth your attention, and clicking it opens a details popup covering:

- **TREP completeness** — which mandatory download sections are present, missing, or suspect.
- **Cryptographic validation** — the signature chain result (ERCA → MSCA → Card/VU) and, for cards, EF signature verification.
- **Recovered data** — anything reconstructed by best-effort salvage of a partial/corrupted download.

Possible signature outcomes include **Verified**, **Verified (VU Chain)**, a **Partial** form when part of the download is not covered by a signature (*Partial (VU — chain ok)*, *Partial (VU — unsigned bytes outside the signed sections)*), an **Unverified** form when the chain has no trusted root to anchor it (*Unverified (Missing ERCA Root)*, *Unverified (Local Chain Only — ERCA Missing)*, *Unverified (VU — TREP ok, no ERCA anchor)*), an **Invalid Certificate Chain** failure, or a **Parse error**. A partial or missing chain means the data is still readable — only the cryptographic proof is incomplete. The words never claim more than was checked: a chain that holds internally but is anchored to no trusted root is reported unverified rather than verified.

The top label, the Integrity row of the Summary and File Info, the overview's Status row and the PDF, Excel and CSV reports all give the verdict in the same four words: **Signatures verified**, **Not all signatures checked** (a signature could not be checked, or the certificates could not be confirmed — for example not trusted, invalid or expired at the time of the download — or some data is outside every signature), **Data incomplete** (part of the file could not be read or is missing) or **Signature mismatch** (a signature was computed and does not match). The detailed outcomes above stay available in File Info and the reports.

Wherever the program shows this verdict or a signature result in detail — the Summary, File Info, the Security sections of the tree, the SIGNATURES block of the Driver / Cardholder page and the details popup — it also says what the check is: a **technical check, not an official verification; certificate revocation checked only against the list built into this version**. The verdict never claims more than was checked.

**Revoked certificates.** The program works offline, so it cannot ask whether a certificate has been revoked. The European Commission's JRC publishes the status of the ERCA's certificates on its web site only (there is no revocation list to download and no online service); the program carries a copy of what the JRC marked as revoked on the day the copy was made, and renews it with every release. If a certificate in the signature chain of a file is on that list, the file is shown as **Not all signatures checked**, never as verified, and the window, File Info (row *Revoked certificate*), the *Security & Certificates* section, the PDF, Excel and CSV reports and the command line (`--summary`, JSON) say which certificate it is and the day the list was read. What this means, and what it does not:

- A revoked certificate does **not** by itself mean that the data is false or altered, and the signatures are not shown to be wrong: the results of each signature stay as they are.
- The JRC publishes no date of revocation, so the program cannot tell whether the file was signed before or after it. That is why it cannot call the file verified.
- The list is as old as the program: a certificate revoked after the day the list was read is not known to it. The JRC site (<https://dtc.jrc.ec.europa.eu/>) is the place to check.
- Today the list names three first-generation certificates (one Slovenian and two Dutch authority certificates); no second-generation certificate is marked revoked.

A note is not a warning. Two facts about the *form* of a file appear in the same banner without turning it into a problem: a card image downloaded through the vehicle unit (the two leading bytes are the transfer header the saving tool kept — see [Download Completeness](#download-completeness--corrupted-files)), and a card whose first record is not the record a standard download starts with. A file whose only findings are such notes shows a neutral **{count} note — click for details** banner (plural **{count} notes — click for details**) with a document icon; the dialog then states the form of the file and how many of its signatures could not be verified. It never says the file is complete or authentic.

---

## Section Tree (Left Pane)

The tree organizes all parsed data into sections. Clicking a section shows its records (as a table or chart) on the right. Every node carries an icon drawn from the monochrome PNG set shipped with the application, so the picture does not depend on the fonts a machine happens to have; a long list of sections can be told apart at a glance. Typical top-level sections:

| Section | Contents |
|---------|----------|
| **Summary** | The view a file opens on (always the first node): file name and the period it covers, driver and/or vehicle, activity totals, and integrity |
| **File Info** | File name, origin (Driver Card / Vehicle Unit, including "from VU download"), generation, integrity, decoder failures |
| **Driver / Cardholder** | Card holder identity (driver card files) |
| **Vehicle** / **Sensor** | VIN, plate, registration nation, tachograph (next calibration, tyre size, authorised speed) — or the sensor identification of a vehicle unit that reports one. When the next calibration is past or less than 90 days away, its date is followed by **EXPIRED (N days ago, as of today)** or **Due in N days (from today)**: the count runs from today's date, not from the day the file was downloaded, so an old file reads "expired" for today. The page then carries the small note described in [Indicative Results](#indicative-results-and-the-legal-notice) |
| **Daily Activities**, **Detailed Speed** | Views over the whole file: one node per day with its activity chart (and the day-detail window), and the daily speed charts of a vehicle unit |
| **File Structure** | The file as it is stored, part by part, in file order. A vehicle-unit download is a list of TREP sections (*Overview*, one *Activities* section per day, *Events and faults*, *Detailed speed*, *Technical data*), each made of its RecordArrays; a generation-1 vehicle unit lists its messages with their RSA signature. A driver card lists its elementary files (EF) in the two applications it holds — generation 1 and generation 2 — each EF with the signature that follows it. A node is marked only when something is wrong — a red mark for a signature that did not verify, a warning for unrecognised bytes; a verified part is drawn plain, and its verdict is in the table header. Parts are named in words (*Activity changes · 90*, *Card Insertion / Withdrawal · 1*). Selecting a section shows a summary of what it holds — the day, the odometer at midnight, who inserted a card and when, the activity totals, the places, the signature — with offsets, sizes and the regulation's record names behind *Technical columns*. Selecting a node decodes that part of the file on its own; the **Bytes** switch in the table bar shows the same part as a hex dump (offset, hex, text). Bytes that belong to no part of the file are listed as *Padding* or *Unrecognised bytes* |
| **Controls Performed** | On a control card: the controls the card made (date, type of control, the card and vehicle controlled), with card types and nations in words — the same section and columns as in the exports. A workshop card's calibrations (EF 050Ah, *Workshop Calibration Data* in File Structure) are exported as *Calibrations* |
| **Co-Driver Activities**, **Manufacturer Extensions** | Shown only when the file has them: an observed co-driver activity array, and record types with no regulation-defined layout, listed with their raw bytes |
| **Security & Certificates** | Signature results, decoded certificates, card chip identification, and EF signature verification details |
| **Raw / Unparsed Data** | Every byte range the structural walk could not decode, with its offset, length and hex preview — shown only when there is one |

Sections only appear when the loaded file actually contains that kind of data. When the file itself can no longer be read (moved or deleted after it was opened), the records are grouped by generation instead of by file structure.

Nation fields (registration, issuing, sensor) are shown with their **full country name** (e.g. *Italy*, *Germany*) rather than the raw code; with **Translate file contents** ticked the name appears in the interface language, otherwise in English.

---

## Daily Activities

Selecting the **Daily Activities** parent node opens an **activity dashboard**: KPI cards (total drive/work/rest hours, active days) plus a table grouped by month with per-month totals.

Expanding the node lists one entry per day. Selecting a day opens the **activity timeline chart**:

- A 24-hour timeline with coloured bands for **Drive**, **Work**, **Available**, and **Rest/Break**.
- A fifth row, **Unknown**, when the day holds minutes that are none of them: a period with no card inserted, an activity code the reader does not recognise, or a day whose status at midnight is missing. Those minutes are counted in the totals and painted in the chart's neutral colour, so the timeline and the dashboard agree. A day with no such minutes keeps the four rows.
- Activity names — in the bands, the legend and the tooltips — follow the selected interface language.
- Crew (dual-slot) days are drawn per slot, so two drivers recording at once are not flattened together; the day detail can be switched between slots.
- Out-of-scope periods and specific-condition markers appear as triangles.
- For **driver-card** files, the info line shows the **vehicle(s) driven that day** — a single plate, or every plate with its start–end window when the driver changed vehicle during the day.

Each day also keeps a raw-record child table (time, activity type, card slot, crew status, distance or odometer, daily counter). The column is labelled **Odometer km** for a vehicle-unit day, which stores an odometer reading, and **Distance km** for a card day, which stores the kilometres driven that day.

### Driving and Rest Times (Regulation (EC) No 561/2006)

For a **driver card**, the Daily Activities dashboard also shows the result of the indicative analysis of Regulation (EC) No 561/2006 — the same analysis as the command line's `--rules` (see the [CLI Guide](cli_guide.md#driving-and-rest-times-regulation-ec-no-5612006)). It is a help to find periods worth a closer look, not a legal determination.

The same column, cards and panel also show the one check taken from another act: the **country at the start and end of the daily working period** (art. 34(7) of Regulation (EU) No 165/2014), with the same *Infringement* / *To be checked* rule; the conditions are in the [CLI Guide](cli_guide.md#driving-and-rest-times-regulation-ec-no-5612006). The country after a border crossing is not checked.

A note of the same act is shown there too: **card out, no manual entry** (art. 34(3) of Regulation (EU) No 165/2014). When the card was taken out and the time up to the next insertion is not covered by a manual entry (or only in part), the window shows one line at the right end of the status bar, *Card out, no manual entry (art. 34(3)): N. Data of the card, not an infringement.* (when the bar is narrow, only its first sentence, or only the sign *ⓘ 34(3): N*; the whole note then shows as a tip on hover and on keyboard focus; the line is never cut: the status message gives way to it first, then the integrity link). A click on it, or Return or space with it selected, opens a window with the full explanation and the list (start, end in UTC, time out and time not covered; the list scrolls). The line takes no room from the table, on any window size. It is information: these periods are not counted in the column, the cards or the month rows. The card shows the gap, not what the driver did; the gap is not proof of rest or of a break, but its unrecorded time is read like any unrecorded period: the favourable reading takes it as rest, so a gap can turn an infringement into To be checked, never into an infringement.

- **A "Reg. 561/2006 + 165/2014" column.** Each result is on the last day of its period (a week or two weeks included), or on the nearest earlier day the file has when that day has no row. The cell says **—** when nothing was found, or **Infringement · *rule*** / **To be checked · *rule*** with the rule's short name (for example *daily driving*); **(+2)** after it means two more results on the same day. The panel below gives the rule's full title and its article. A day with a result is also tinted (red for an infringement, amber for "To be checked"), but the words say the same, so no colour is needed to read it.
- **Month rows** total the results of the month: *2 infringements · 1 to be checked*.
- **Two cards**, *Reg. 561/2006 + 165/2014 · infringements* and *Reg. 561/2006 + 165/2014 · to be checked*, count what the table shows.
- **An explanation panel** under the table follows the selected day. For an infringement it gives the recorded value against the limit. For **To be checked** it says why the card cannot decide, in plain words: a period without records (card not inserted, or days missing) that could have been rest; a two-driver (crew mode) question the card cannot answer (a period only partly recorded as crew or entered by hand without the card, a break or part of a split break that may have been taken in the vehicle, a rest that is a reduced one on one reading only); driving recorded as out of scope (OUT); a ferry or train crossing; or a derogation that depends on facts the card does not record (an occasional passenger service, two reduced weekly rests in a row in international goods transport, a weekly rest postponed up to 12 days); or, for a missing country, why the card cannot show that it was not entered (an uncertain start or end, older places already overwritten, a smart tachograph that may have recorded the position).
- **Transport type** (*Not specified*, *Goods*, *Passengers*), above the table. The card does not record the kind of transport, so *Not specified* is the default and keeps every derogation open. Choosing a type only removes the derogations of the other sector; it does not prove that a derogation applies. The analysis then runs again.
- **Not analysed** stretches, above the table. When a card has a gap of more than 56 days with no record, the middle of it is left out of the analysis and nothing in it is judged; a line gives its dates (UTC) and the reason, once per stretch. Reduced daily rests are counted afresh after it. A wrong date in the file can leave such a gap too.

Periods the card did not record never produce an infringement: when a result depends on them, it is **To be checked**. The rules assessed, and those that are not, are listed in the CLI Guide and in the window opened by *What is not assessed ›*. A vehicle-unit download is not analysed — the table says so ("Driving and rest times are analysed only for driver-card downloads.") — because a vehicle unit records per vehicle and card slot, not per driver.

![Activity dashboard](https://raw.githubusercontent.com/Syax89/DDDTachograph_Reader/master/docs/screenshots/01_activity_dashboard.png)

![Daily activity timeline](https://raw.githubusercontent.com/Syax89/DDDTachograph_Reader/master/docs/screenshots/02_activity_timeline.png)

---

## Working Time (Directive 2002/15/EC)

A driver card has a section of its own, **Working time (Dir. 2002/15/EC)** (Italy: D.Lgs. 234/2007), apart from the Regulation (EC) No 561/2006 results: nothing in it enters their column, cards, month rows or counts. A vehicle-unit download does not have it.

- **The table** lists one result per row: **Infringement** or **To be checked**, its start and end (UTC), the rule with its article, the value measured and the explanation.
- **The panel** under the table explains the selected result and then says what holds for all of them: what counts as working time, availability not counted (unless national law or a collective agreement says otherwise), the 4-month reading, other employers and self-employed drivers, derogations, the night set by the local clock (the times here are in UTC and differ from local time by up to 3 hours), and OUT driving counted as work only in the unfavourable reading (results that depend on it are To be checked). Working days with work between 21:00 and 07:00 UTC but not between 01:00 and 04:00 are counted as possible night work, not judged.
- **Weekly working time**, under the section, lists every week (Monday to Sunday, UTC) with driving, other work, availability, unrecorded time and, when the data reach back 4 months, the weekly average.
- **Over 10 h across 2 days**, under the section and only when there are such periods, lists the periods over 10 hours of work in 24 with night work that appear only when two working days are counted together. They are not results: whether the "daily" limit of art. 7(1) reaches them is uncertain. A note above the list and in the panel gives their number.
- Copying rows adds the line *Working time (Dir. 2002/15/EC): Indicative only; not a legal determination.*
- **When there is not enough room** (a small window or a large display scale) the table keeps at least two whole rows: the explanation moves to a window of its own, opened by **Explanation ›** next to the filter, the sentence under the title is reduced to the counts or left to that window, the title becomes **Working time** and the link *What is not assessed ›* may go under its note.
- **A name cut in the tree** (this section and the two under it) is shown in full in a small tip, when you move to it with the keyboard or point at it; Escape closes the tip.

Only a break rule the card proves is an **Infringement**; the weekly and night limits, and anything that rests on unrecorded time, availability or the edge of the data, are **To be checked**. No result does not show that the limits were respected. The rules and how they are read are in the [CLI Guide](cli_guide.md#working-time-directive-200215ec).

---

## Detailed Speed (VU files)

Selecting **Detailed Speed** opens a **speed dashboard** (KPI cards + per-day statistics). Its *Time above 90 km/h* and *Periods above 90 km/h* are measured against a fixed 90 km/h the program chose: it is not the speed limit of the vehicle or of the road, and hovering over the card or the column heading says so. Expanding it lists each day; selecting a day opens the **speed graph**:

- The min–max speed envelope as a filled band under a 2 px mean line, with
  horizontal gridlines carrying the km/h scale. The plot opens on the hours the
  day actually has samples in; zooming still reaches the full day.
- The stretches above the dashed line are drawn in grey-blue, not red, and a
  segment that crosses the line is cut at the crossing. Red is kept for a
  Regulation (EC) No 561/2006 infringement.
- A dashed reference line: **Authorised speed N km/h (calibration)** when the most
  recent calibration holds one, otherwise **Reference 90 km/h**. Neither is the
  speed limit of the road, and what is measured against it is not an
  infringement; hover over — or Tab to — the card or the legend line to read this.
- **Overspeeding events recorded by the unit** are the tachograph's own events,
  with its own threshold and duration, drawn as dots in the warning colour with
  hover details. They appear only on a day that has any.
- Stretches the unit recorded nothing in are shaded and explained in the legend,
  so a gap is not mistaken for a vehicle standing still; the "internal gaps"
  figure counts those holes.
- Above the plot, cards show the day's maximum and average speed, the **time above
  the line** (*Time above 90 km/h*, or above the authorised speed), time moving,
  and the number of overspeeding events the unit recorded. Those events are
  recorded by the unit and their peak can be higher than any sampled speed.
- Time labels thin out on a narrow window instead of crowding.

![Speed dashboard](https://raw.githubusercontent.com/Syax89/DDDTachograph_Reader/master/docs/screenshots/03_speed_dashboard.png)

![Detailed speed graph](https://raw.githubusercontent.com/Syax89/DDDTachograph_Reader/master/docs/screenshots/04_speed_graph.png)

---

## Indicative Results and the Legal Notice

This program is not official control software, and what it shows has no legal value: it shows what it decoded from the file, and the original `.ddd` download is the reference. There is no banner across the window. Instead, wherever the window shows a result that **the program computed itself** and that could be read as a legal judgment, one small line sits under that result, on the same screen and never hidden:

> Indicative only; not a legal determination. *What is not assessed ›*

It cannot be closed. It appears:

| Where | Why |
|-------|-----|
| **Daily Activities** of a driver card | The Regulation (EC) No 561/2006 results, including a table with only "—" |
| **Working time (Dir. 2002/15/EC)** of a driver card | The working-time results, including an empty table |
| **Detailed Speed**, the dashboard and each day's chart | Time above a fixed 90 km/h, or above the calibration's authorised speed |
| The **Vehicle** summary, when it shows a calibration status | "EXPIRED" and "Due in" are counted from today |

The **integrity verdict** has its own note instead (a technical check, not an official verification — see [Integrity Status](#integrity-status)). Raw data views, such as a record table or a vehicle unit's activities, show no note: they show what the file holds, not a judgment.

The link *What is not assessed ›* opens a window that starts with the statement above and then lists what the Regulation (EC) No 561/2006 analysis does **not** assess — for example what the card does not say about two drivers (crew mode), occasional passenger services, where a rest was taken, ferry and train details, the country after a border crossing, the authorisation for a withdrawal of the card, exemptions, the parts of working time that the *Working time* section does not read (rest periods, derogations, other employers, the employer's records), severity and penalties — and what happens when a result could change because of one of them: it is shown as **To be checked**, not as an infringement. **Help › Legal notice** opens the full notice (see [Help and About](#help-and-about)).

![Legal notice window](https://raw.githubusercontent.com/Syax89/DDDTachograph_Reader/master/docs/screenshots/05_legal_notice.png)

The reports carry their own notices — see the [Export Guide](export_guide.md#notices-in-the-reports).

---

## Download Completeness & Corrupted Files

For **VU downloads**, a **TACHOGRAPH DOWNLOAD** panel reports completeness against the mandatory TREP sections for that generation (present / missing / suspect, plus a completeness percentage).

If a VU download is genuinely partial or corrupted, a **CORRUPTED / PARTIAL FILE** page is shown and auto-selected. It lists the completeness, sections present, missing mandatory sections, sections whose data was discarded as implausible, and any data recovered by best-effort salvage.

Note that a driver-card image wrapped inside a stand-alone VU download is **not** treated as corrupt — the reader detects it from its content and shows it as a normal driver card (File Info marks the origin as *Driver Card (from VU download)*).

---

## Data Table (Right Pane)

For non-chart sections the right pane shows a sortable grid:

- **Sort**: click any column header to sort; click again to reverse.
- **Filter**: type in the filter box (the magnifier on its left) to show only matching rows, or press `Ctrl+F` to jump to it.
- **Resizable columns**: columns auto-fit on first load, then keep the width you set; you can widen a column past the window edge and scroll horizontally. The scrollbars appear only while the content does not fit.
- **Copy**: select a row and press `Ctrl+C` (`Cmd+C` on macOS) to copy it to the clipboard as tab-separated text. Rows copied from the Daily Activities table of a driver card (it has a Reg. 561/2006 column) are followed by a last line, "Indicative only; not a legal determination.", in the interface language; the rows themselves are unchanged.
- **Record count**: shown next to the section title.

Values are formatted for readability: timestamps as `YYYY-MM-DD HH:MM`, coordinates with 5 decimals, nations as full country names, and the tachograph "not available" sentinel values shown as an em-dash or empty. The internal record-type code is not shown as a column — it is part of the record, not something to read on screen, and the exports keep it. Calibration purposes are named, including *Entry of VRN by company* and *Time adjustment without calibration* for Gen-2 files; a reserved or manufacturer-specific code says so instead of showing a bare number.

---

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| `Tab` / `Shift+Tab` | Move focus between the toolbar, the tree, the table and — while a warning is showing — the integrity banner |
| `↑` `↓` `←` `→` | Move through the section tree, opening and collapsing nodes |
| `Return` | On a day node: open the day detail; on other nodes: open or collapse the row; on the integrity banner: open the details |
| `Space` | On the integrity banner: open the details |
| `Ctrl+O` / `Cmd+O` | Open a `.ddd` file |
| `Ctrl+E` / `Cmd+E` | Open the Export menu (while Export is enabled; in a text field the key stays with the field) |
| `Ctrl+F` / `Cmd+F` | Focus the filter box (views that have one; in a text field the key stays with the field) |
| `Ctrl+C` / `Cmd+C` | Copy the selected table row as tab-separated text (from the Daily Activities table of a driver card, with the indicative-result line) |
| `Cmd+?` (macOS) | Open the Help window |
| Double-click | Open a day node, like `Return` |

---

## Languages

The application ships in 34 languages: English, the 23 other official EU
languages, and Norwegian, Icelandic, Russian, Ukrainian, Belarusian, Turkish,
Serbian, Bosnian, Albanian and Macedonian.

1. Click the **language button** in the top bar — it shows the current language
   in its own script.
2. Choose **Language** and pick one. Every language is listed in its own
   language, in three columns; the tick marks the current one.
3. The window restarts in the new language and **reopens the file that was
   showing**. The choice is saved in the per-user settings file and remembered the
   next time you start the program.

English is the default and the source language: anything a translation is missing
falls back to English, so the window is never half-empty, and the program never
picks a language from the operating system on its own. Switching is refused
while a file is being parsed, rendered or exported.

**Translate file contents** — the second entry in the same menu, under a
separator — decides whether the values *decoded from the file* are translated
too: activity names, country names, record purposes, specific conditions, event
and fault descriptions, signature statuses, card and chip labels. It is off by
default, so every cell shows exactly what the decoder produced; tick it and the
window re-renders in place, without a restart. Either way, these are never
translated: free text carried by the file (driver, company and workshop names,
addresses, plates), identifiers and codes, timestamps, and the exported reports,
which are always English.

See [CONTRIBUTING.md](../../CONTRIBUTING.md) to add or improve a language.

---

## Export

The **Export** menu saves the currently loaded file's data:

| Format | Description |
|--------|-------------|
| **PDF** | A4 landscape report: cover with identity, file state and activity totals, the operational sections, then a Technical Appendix (signature material, certificates, calibrations, unit identification, parse details). Wide records print as field/value cards; a list section is capped at 1,500 rows and says so |
| **Excel** | Multi-sheet workbook (.xlsx) with typed cells (dates, timestamps, numbers, durations), a Summary sheet that indexes every sheet, and the activity report split into `Daily Activities` and `Monthly Activities` |
| **CSV** | All sections in one semicolon-separated UTF-8 file, separated by titled blocks — one text block per section |
| **JSON** | The complete parsed structure with all decoded fields (not a byte copy of the original file) |

Exports are always written in English, whatever the interface language, and a
progress bar shows while the file is being written. Click a format, choose a save
location, and the file is produced; the previously loaded file stays exportable
even after a failed re-open. For details on each format — including the row
limits, the typed-cell rules and what each format is best at — see the
[Export Guide](export_guide.md).

**Pseudonymise personal data**, the first entry of the menu, makes PDF, Excel,
CSV and JSON replace names, card numbers, plates, VINs and serial numbers with
placeholders and leave out the birth date, addresses and GNSS positions (GPX
and KML are greyed out meanwhile). It is a pseudonymisation, not an
anonymisation: see [Pseudonymised Export](export_guide.md#pseudonymised-export).
