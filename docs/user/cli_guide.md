# Command-Line Interface (CLI) Guide

The DDD Tachograph Reader provides `app/cli.py` for command-line parsing, export,
and reporting. `app/main.py` is a compatibility entry point that delegates to the
same CLI. Run both **as modules from the repository root** — calling
`python app/cli.py` by path fails with `ModuleNotFoundError: No module named
'core'`, because the package root is not on the import path:

```bash
python -m app.cli --help
python -m app.main --help   # identical
```

The CLI is meant for scripts and automation: it never opens a window, its output
is always English (the interface language and the *Translate file contents*
preference do not apply here), and it writes nothing except the files you ask
for.

---

## Basic Usage

With a file and no output flag, the CLI prints the compact summary **and** the
JSON. The JSON owns standard output and the summary goes to standard error, so
the parsed structure can be piped straight into another tool while a human
reading the terminal still sees both:

```bash
python -m app.cli file.ddd
python -m app.cli file.ddd | jq '.metadata.integrity_check'
```

### Parse and Display Summary

```bash
python -m app.cli file.ddd --summary
```

The summary shows file metadata (type and generation), signature verification
status, driver and vehicle identity, and per-activity totals (drive / work /
available / rest) computed from the daily activity records. For a vehicle-unit
download it also reports TREP completeness as `OK:` or `Warning:`.

### JSON Output

The default invocation above already prints the JSON after the summary. To keep
the parsed structure on its own, write it to a file:

```bash
python -m app.cli file.ddd --json output.json
```

With `--json` and no filename, an auto-named file is written to the current
directory:

```bash
python -m app.cli file.ddd --json
# Creates: ./file_20261019_143022.json
```

Auto names are second-granular and never overwrite: a second run in the same
second gets a numeric suffix (`file_20261019_143022_1.json`). An explicit path is
used exactly as given — except `-`, which means standard output:

```bash
python -m app.cli file.ddd --json - > result.json
```

The JSON is the **complete parsed output** of the reader — metadata, driver,
vehicle, activities, records, raw tags and verification results — and not a
reversible copy of the original `.ddd` file. Keep the source file for archival.

### Export Formats

**Excel** (multi-sheet workbook, typed cells):

```bash
python -m app.cli file.ddd --excel report.xlsx
```

**PDF** (formatted report with cover and Technical Appendix):

```bash
python -m app.cli file.ddd --pdf report.pdf
```

**CSV** (one semicolon-separated UTF-8 block per section):

```bash
python -m app.cli file.ddd --csv report.csv
```

**GNSS positions for a map** (G2/G2.2 files; generation 1 records no
positions, so its file is empty but valid):

```bash
python -m app.cli file.ddd --gpx route.gpx
python -m app.cli file.ddd --kml route.kml
```

The route (positions recorded every 3 h of accumulated driving) is a track;
the start/end of each daily work period, border crossings and load/unload
operations are waypoints. No driver name or card number is written. GPX/KML
are not part of `--all`; a bare `--gpx`/`--kml` next to `--all` writes into
that directory, and in a batch `--gpx DIR`/`--kml DIR` write one file per input.

**All formats at once** (JSON, PDF, Excel, CSV into a directory):

```bash
python -m app.cli file.ddd --all output_dir/
```

`--all` creates the directory if needed and can be combined with explicit file
names; a bare `--json` / `--pdf` / `--excel` / `--csv` inside `--all` writes the
auto-named file into that directory instead of the current one. If the path
exists and is not a directory, the CLI stops with an error. A bare `--all` uses
`<file>_output/`.

Exports are written as they are generated: if one format fails (for example a
missing `reportlab`), the others are still produced, the failure is reported on
standard error as a `Warning: …` line (for a missing `reportlab`: `Warning: PDF export
requires reportlab (pip install reportlab): …`; other failures read
`Warning: … generation failed: …`), and the process exits non-zero.

### Driving and Rest Times (Regulation (EC) No 561/2006)

`--rules` adds an **indicative** check of a driver card's recorded activity
against the driving-time, break and rest rules of Regulation (EC) No 561/2006.
The window shows the same results for a driver card, in the Daily Activities
dashboard (see the [GUI Guide](gui_guide.md#driving-and-rest-times-regulation-ec-no-5612006)):
it runs this analysis and has no check of its own; its *Transport type* menu is
`--transport` (*Not specified* is the default of both). On the command line:

```bash
python -m app.cli card.ddd --rules              # text report on screen
python -m app.cli card.ddd --rules --json -     # JSON, with the report under "regulation_561"
python -m app.cli card.ddd --rules --transport goods   # rule out the passenger-only derogations
```

On its own, `--rules` prints only the report (add `--summary` for the summary
too). With `--json` the report is added to the JSON under the key
`regulation_561` — only when `--rules` is given, so the default JSON keeps its
shape. The report lists *findings*, each with the rule, its article, the period
(UTC), the measured value, the limit and an explanation, plus a per-rule count
of what was assessed.

What is checked — the days are joined into one continuous UTC timeline, so
periods running over midnight are measured as a whole:

| Rule | Article | Limit |
|------|---------|-------|
| Break after driving | 7 | 4 h 30 driving, then 45 min — or 15 min followed by 30 min — of rest (occasional passenger services, from 22 May 2024: two breaks of at least 15 min each, 45 min in total, in either order) |
| Daily driving | 6(1) | 9 h between two daily rests, 10 h at most twice per fixed week |
| Weekly / fortnightly driving | 6(2), 6(3) | 56 h per Monday–Sunday week, 90 h in two consecutive weeks |
| Daily rest | 8(1)–(2) | 11 h (or 3 h + 9 h, or reduced 9 h) within 24 h of the previous rest |
| Reduced daily rests | 8(4) | at most three between two weekly rests |
| Weekly rest | 8(6), 8(9) | starts within six 24-hour periods of the previous one; two per two weeks, one of them ≥ 45 h; a rest falling in two weeks counts in one of them, not both |
| Compensation of a reduced weekly rest | 8(6b)–(7) | the reduced rest that counts for its week (the one closest to the six-day deadline) is made up before the end of the third week after its week, en bloc by a rest of at least 9 h holding the missing hours (a rest of 45 h or more gives only its hours beyond 45 h); one rest may make up several reductions, each with hours of its own; only where four consecutive calendar weeks hold more than two reduced weekly rests is just one per week compensated, the others being additional (Commission guidance, not binding); after two consecutive reduced weekly rests the next weekly rest must be preceded by the compensation (before it or attached to it, one block); a 24–44 h rest in the same week as a regular weekly rest (in either order) and falling in the window of an earlier reduction may make that reduction up instead of being a reduced weekly rest of its own |
| Country at the start of the daily working period | 34(7) Reg. (EU) No 165/2014 | the card holds the country where the period started, unless the tachograph recorded the position by itself (from 2 March 2015) |
| Country at the end of the daily working period | 34(7) Reg. (EU) No 165/2014 | the card holds the country where the period finished, with the same exception |

Only *Rest* counts as a break or rest: *Work* and *Availability* do not. A
finding is either an **infringement** or **indeterminate**. Periods the card did
not record (card not inserted, missing days, the time after the download) can
never produce an infringement: when a result depends on whether such a period
was rest, it is indeterminate. That includes the weekly rests of two consecutive
weeks: unrecorded time that, read as two weekly rests with a short activity
between them, would meet art. 8(6) and 8(9) makes the result indeterminate, not
an infringement. Two drivers (multi-manning, art. 4(o)) are read from the crew
status of the card. Where it covers the whole daily driving period, from one hour
after its first driving, a daily rest of 9 h within 30 h is enough (art. 8(5)),
and a rest of 9 h to under 11 h taken that way is a reduced daily rest (art. 8(4)),
also when it ends after the 24th hour. Any time without crew status after the
first hour counts, a change of seats or of card included. Entries made by hand
without the card do not say whether there was a second driver. A period with no
crew status (no second card in the tachograph) in its first 24 hours is judged as
one driver's, unless it holds such entries and no driving after the first hour. A
period recorded only partly in crew mode, or left open by such entries, is
indeterminate unless it fails the 30 h too: then it is an infringement. In the
co-driver slot, availability (with any rest next to it) may be the break, or a
part of a split break, taken in the vehicle (art. 7): the card does not say
whether the driver was helping, or when, so one stretch may hold both a break
and, after a moment of helping, the first part of a split one. A break or
driving-time result that only this could clear is indeterminate. So is a fourth
reduced daily rest that is one on one reading of the card only. That includes a
rest of 11 h or more with less than 11 h of it inside the 30 hours: readings of
that case differ, a limit of this program. Driving limits are the same for
one driver and two. Art. 12 departures and exemptions are not
modelled, and a closed rest under 45 h that
makes up a reduced weekly rest no longer counts as a weekly rest (the report lists
the rule under *Not modelled*).

**Country at the start and end of the daily working period** (art. 34(7) of
Regulation (EU) No 165/2014). This is not a rule of Regulation 561/2006 and has
no severity level. A daily working period is what lies between two stretches of
at least 9 h with no driving, work or availability, so a night shift is one
period and the change of day adds nothing. An entry counts when the card holds a
country of the right kind (*begin* or *end*) inside that rest, or within one hour
of the start or end of the period (the hour is this program's choice). It is an
**infringement** only when the card proves the entry is missing, and
**indeterminate** when it cannot:

- the start or end is not certain: time without records or the edge of the data
  next to it, work entered by hand without the card, or more than 24 h without a
  9-hour break;
- a ferry or train crossing is recorded next to it;
- the card holds a country at another time of the period, or one assumed by the
  tachograph;
- the card's place records are cyclic: periods older than the ones it still
  holds are not listed one by one, one result per side says how many they are;
- a place record cannot be read, or the end entered at withdrawal may have been
  replaced (a smart tachograph keeps it only provisionally);
- from 15 June 2019, when Annex IC starts to apply (art. 6 of Implementing
  Regulation [(EU) 2016/799](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32016R0799),
  as replaced by [(EU) 2018/502](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32018R0502)),
  the card does not show which tachograph was used, so a smart one may have
  recorded the position by itself;
- no driving is recorded in the period, or out-of-scope driving is.

No result at all is given for a period for which the card shows an automatically
recorded position (a satellite position, or the records of a second-generation
card written by the smart tachograph used on that day). A driver card with both
G1 and G2 data is judged once. Without place records on the card the two rules
are not assessed. The country to be entered after **crossing a border** (from
2 February 2022) is not checked (listed under *Not modelled*): without a smart
tachograph version 2 the card does not show the crossing, and such a tachograph
records it by itself (the vehicle unit from 21 August 2023, Implementing
Regulation [(EU) 2021/1228](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32021R1228);
on a card only version 2, G2.2, cards can hold the record, EF 0x0528).

**Card out, no manual entry** (art. 34(3) of Regulation (EU) No 165/2014): information, not a rule. When the driver is away from the vehicle, other work, availability and rest while away must be entered by hand at the next insertion (art. 34(3)(b); from 2 March 2015); the card cannot show whether such work happened, so a gap is never an infringement. The card shows, for the time between a withdrawal and the next insertion, which parts were entered (*known*) and which not (*unknown*; Annex IC §2.1 of Regulation (EU) 2016/799, and Annex IB, Appendix 1 (data dictionary), §2.1 of Regulation (EC) No 1360/2002 for first-generation cards, the same bits). The device lets the driver leave any part of that time undeclared (Annex IC requirement 61), so the card cannot show that an entry was missed: whether it had to be made is a question of art. 34(3)(b) that the card does not answer, and the card proves a **gap**, not an infringement. A withdrawal is written with the *unknown* mark and a manual entry written over it replaces it, so an entry that covers the whole time leaves no gap.

- The gaps are **not** results: they are not counted among the infringements or the *indeterminate* results, in `--rules`, in the window or in the period report.
- `--rules` prints one `[INFORMATION]` block per card (number of periods and time not entered, the note, one line per period with start, end, time out and time not covered); the analysis keeps the same list in a separate field (`card_gaps`, kind `gap`).
- No tolerance is applied (the regulations give none) and no severity level (Regulation (EU) 2016/403 has no entry for the gap itself).
- The uncovered time is not proof of rest or of a break, and what the driver did in it is not on the card. It is read like any unrecorded period: the favourable reading takes it as rest, so a gap can turn an infringement into an indeterminate result, never into an infringement.

Only a gap whose withdrawal and next insertion are both on the card is listed: not one open at the first or last record, and not one that reaches into a stretch left out because no day is recorded for too long (see below). A day with no record after a withdrawal is part of the gap. The country rules (art. 34(7)) cover the start and end of the daily working period; this rule does not check them. The card shows the withdrawals but not the authorisation for them (art. 34(1)); driving without a card and vehicle-unit data are not modelled either (listed under *Not modelled*).

When more than 56 days in a row have no day record (two downloads far apart, or
a wrong date in the file), the middle of that gap is left out: the report has a
*Not analysed* line with the period and the reason, and nothing in it is judged.
Reduced daily rests (art. 8(4)) are counted afresh after it, so a *To be checked*
that came only from counting them across the gap is no longer listed. The 56 days are this program's choice, not a rule of the Regulation.

Driving the card records as **out of scope** (OUT) is not driving time. Inserting
or withdrawing the card ends the condition (Annex IC, requirement 62): where one
of the two OUT records is missing, only the driving between the other one and
the nearest such moment is left in doubt. Around a recorded **ferry/train
crossing** a rest may be interrupted twice, for 1 h in total (art. 9(1)), over
any number of crossings, provided the rest without the interruptions still
reaches 11 h; the interruptions never count as rest. Some derogations depend on
facts the card does not record, so a finding
they could lift is **indeterminate**: two consecutive reduced weekly rests in
international goods transport (art. 8(6)), and for occasional passenger
services the split break (art. 7, from 22 May 2024), the daily rest within
25 h (art. 8(2a), from 22 May 2024; the card does not record where a service
starts or ends, so every use stays indeterminate) and the
weekly rest postponed up to twelve days (art. 8(6a)). The same derogation can
lift a compensation finding: two consecutive reduced weekly rests in goods
transport, where the card cannot show the transport.
`--transport goods` or `--transport passenger` rules out the other sector's
derogations.

The weeks of art. 4(i) run from Monday 00:00 to the next Monday 00:00 in UTC, the
time the tachograph records. Regulation (EC) No 561/2006 names no time zone and
the program does not know which one a check uses, so a result near the start or
end of a week can differ. `--week-timezone NAME` counts the weeks in an IANA
zone instead (for example `--week-timezone Europe/Rome`); a week is then 167 or
169 hours long around a change of the clock. It applies to `--rules` and to
`--period-report`; a name that does not exist is an error. Instants in the
results stay in UTC; a weekly result (weekly or two-week driving, weekly rests in two
weeks) also gives its week as `local_start` / `local_end`, Monday 00:00 in the zone with
the offset, and the text report prints those. The report says which zone the weeks were
counted in.

Vehicle-unit downloads are not analysed: a vehicle unit records per vehicle and
card slot, not per driver, so the report only says so. Analyse the driver card.

> **The result is indicative, not a legal determination.** It reflects only
> the recorded data and a subset of the Regulation; use it to find periods
> worth a closer look, not to decide whether a driver broke the law.

### Working Time (Directive 2002/15/EC)

`--rules` also prints, for a driver card, an **indicative** check of the working
time of mobile workers under Directive
[2002/15/EC](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32002L0015)
(Italy: D.Lgs. 234/2007). It is a report of its own, with `--json` under
`working_time_2002_15`; nothing in it is added to the Regulation (EC) No
561/2006 results. The window shows the same results (see the
[GUI Guide](gui_guide.md#working-time-directive-200215ec)).

| Rule | Article | Result |
|------|---------|--------|
| No more than 6 consecutive hours of work without a break | art. 5(1) | Infringement, or To be checked |
| 30 minutes of break for more than 6 and up to 9 hours of work, 45 above 9, in parts of at least 15 | art. 5(1)-(2) | Infringement, or To be checked |
| 60 hours of work in a week | art. 4 | To be checked |
| Average of 48 hours a week over 4 months | art. 4 | To be checked |
| A working day with over 10 hours of work in 24 hours with night work | art. 7(1) | To be checked |

How the card is read (where the texts leave a question open, the reading that
cannot make a false infringement; these are the program's inferences):

- **Working time** is driving and other work, as marked on the card. Availability
  is not counted as working time (unless national law or a collective agreement
  says otherwise) and is not a break.
- **Break** is recorded rest of at least 15 minutes.
- **Working day**: the work between two stretches without work that hold 9 hours
  of rest in one piece, or that hold unrecorded time and last 9 hours. The
  Directive does not define it. A shorter rest counts as a break of the day.
- **Night work**: work that touches 01:00-04:00 UTC is taken as possible night
  work. This is a reading: the national night is set by the local clock (the
  03:00-04:00 local hour at UTC+0 to UTC+2), and at other offsets this window
  does not match every admissible night period. The result stays **To be
  checked**, never an infringement. Work between 21:00 and 07:00 UTC that does
  not touch 01:00-04:00 is only possibly night work (a note): the night is set
  by the local clock, and in summer it is 22:00-05:00 UTC in Italy. The times
  here are in UTC and differ from local time by up to 3 hours.
- **Out-of-scope (OUT) driving**: counted as work only in the unfavourable
  reading; a result that depends on it is **To be checked**, never an
  infringement. Confirmed findings use only proven work, even if OUT driving
  joins two separate stretches in the other reading. The summary totals and
  weekly table include OUT driving (the unfavourable reading).
- **10 hours with night work**: a result is a working day whose own work is over
  10 hours within 24 hours that hold its own night work. Art. 7(1)
  ([CELEX:32002L0015](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32002L0015))
  limits the "daily" working time "in each 24 period" (the words of the English
  text), so whether 24 hours
  that take in parts of two working days count is **uncertain**: those periods
  are not results. One note gives their number, the report lists them after the
  results and `--json` has them in `night_across_days` (`start`, `end`,
  `measured`, `limit`, `unit`). Periods that overlap a result are not listed
  again.
- **Week**: Monday 00:00 to Sunday 24:00, in UTC.
- **4 months**: the period of the 48-hour average is the program's reading: the
  texts fix it for the 60-hour case; a collective agreement may use up to 6
  months.
- **Infringement** only when the card proves it. Availability or unrecorded time
  that may hide a break, and data that start or end inside the working day, make
  the result **To be checked**.

Not assessed: penalties, derogations of collective agreements or national law and
compensation for night work, rest periods (art. 6: see the driving and rest times
above), the employer's working-time records, work not marked on the card (also for
other employers, which art. 4(b) counts: the hours are a minimum), and vehicle-unit
downloads. The card does not say whether the holder is self-employed.

### Verbose Output

Use `-v` or `--verbose` for detailed debug logs and full Python tracebacks on errors:

```bash
python -m app.cli file.ddd --verbose --summary
```

### Quiet Output

`-q` / `--quiet` suppresses everything on screen, so only the files are written:

```bash
python -m app.cli file.ddd --pdf report.pdf --quiet
```

`--json -` is the one exception: it explicitly asks for the JSON on standard
output, so `-q --json -` still prints the payload there (and nothing else —
summary, warnings and progress stay silent). Redirect it if only the file
matters: `python -m app.cli file.ddd --json out.json --quiet`.

---

## Period Report (per driver / vehicle and month)

```bash
python -m app.cli downloads/ -r --period-report months.xlsx   # or .csv
python -m app.cli card.ddd --period-report                    # print the table
```

One row per driver card (card downloads) or vehicle (VU downloads, by plate)
and month: days recorded, days with driving, Drive/Work/Rest/Available/Unknown
minutes, distance and — for drivers — the number of indicative Regulation (EC)
No 561/2006 infringements and indeterminate results (see `--rules`; they include the two
country-of-work-day rules of art. 34(7) of Regulation (EU) No 165/2014), counted in
the month their period starts. A result that starts in a month with no record
counts in the first recorded month its period touches; one that touches none
gets a row with 0 recorded days, so no result is left out. Overlapping downloads
of the same driver or vehicle are merged day by day, so a day held by two files
counts once (the more complete copy wins). Distance is the card's daily distance, or for a VU
the odometer increase from the previous calendar day. The report can be
combined with any other option; without FILE the table goes to the screen.

Two more columns, for drivers, count the infringements and the results to be checked
under Directive 2002/15/EC ([working time](#working-time-directive-200215ec), in UTC), apart
from the 561 counts; the 4-month average is counted in the month its 4 months end
in. Their line under the table starts with *2002/15 counts*, and the `.csv` and
`.xlsx` files carry the same note.

A further column, *Card out, no manual entry (periods, information)* (*34(3) info* on the screen), counts the periods of the note above for drivers, in the month the period starts, and is empty for vehicles. It is information outside the totals: the infringement and indeterminate counts do not include it. A line under the table repeats the note.

The 561 counts are indicative, and every output says so: the terminal table ends
with the line *561 counts: Indicative only; not a legal determination.*; the
`.csv` file has its header in the first row and the data below it, then a blank
row and three label/text rows (the 561 note, the 2002/15 note and the legal notice); the `.xlsx`
file keeps the table alone on the *Period report* sheet and puts the notes on a
*Notes* sheet and as comments on the column headings of the 561 and 2002/15
counts.

## Complete Option Reference

| Flag | Argument | Description |
|------|----------|-------------|
| *(positional)* | `PATH …` | One or more `.ddd` files or directories (required); more than one, or any directory, makes a [batch](#batch-processing) |
| `-r`, `--recursive` | — | In a batch, also scan the subdirectories of a directory argument |
| `--json` | `[FILE]` | Generate JSON output (optional output path) |
| `--pdf` | `[FILE]` | Generate PDF report (optional output path; needs `reportlab`) |
| `--excel` | `[FILE]` | Generate Excel report (optional output path; needs `openpyxl`) |
| `--csv` | `[FILE]` | Generate CSV report (optional output path) |
| `--gpx` | `[FILE]` | Export the GNSS positions as GPX (optional output path) |
| `--kml` | `[FILE]` | Export the GNSS positions as KML (optional output path) |
| `--period-report` | `[FILE]` | Monthly totals per driver/vehicle over every input (`.csv`/`.xlsx`; printed without FILE) |
| `--all` | `[DIR]` | Generate all four formats into a directory (in a batch: every file's reports into that one directory) |
| `--summary` | — | Show the compact text summary on screen |
| `--rules` | — | Indicative Regulation (EC) No 561/2006 driving/rest-time analysis (driver cards); added to `--json` as `regulation_561`. Also the [working time](#working-time-directive-200215ec), as `working_time_2002_15` |
| `--transport` | `goods`\|`passenger` | With `--rules`: the kind of transport; rules out the other sector's derogations |
| `--week-timezone` | IANA name (default `UTC`) | With `--rules` or `--period-report`: the time zone the weeks of art. 4(i) of Reg. 561/2006 run in (the working time is always in UTC) |
| `--version` | — | Print the reader version (`TachoReader 2.12.2`) |
| `-v`, `--verbose` | — | Verbose debug output |
| `-q`, `--quiet` | — | Suppress all screen output (files only); `--json -` still writes the JSON to standard output |

**Exit codes:** `0` on success; `1` when the file is missing, cannot be parsed,
carries no decodable tachograph structure (`Error: no tachograph structure was
decoded` — no card, VU or certificate record could be decoded from it), or an
export failed; `2` for a usage error (unknown flag, missing file argument,
`--json -` with several inputs). In a batch, `0` means every input was processed
and `1` that at least one failed — the others were still processed.

---

## Batch Processing

Give several paths, or a directory, and the CLI processes them all in one run:

```bash
python -m app.cli DDD/ --summary                   # every .ddd in DDD/
python -m app.cli DDD/ --recursive --all reports/   # sub-folders too, all formats
python -m app.cli a.ddd b.ddd "c d.ddd" --excel xlsx/
```

**Which files.** A file argument is processed as given. A directory contributes
the `.ddd` files directly inside it (the extension in any letter case: `.ddd`,
`.DDD`), in name order; `-r` / `--recursive` adds those in its subdirectories.
Other files are ignored. A file reached twice (a file and its own folder) is
processed once. A directory holding no `.ddd` file is reported as an error.

**When it is a batch.** More than one path, or any directory — even one that
holds a single file — is a batch. A single file path is the classic run
described above, unchanged.

**Where the outputs go.** In a batch an output argument names a **directory**,
created if needed, and every input gets its own auto-named file in it
(`<file>_<timestamp>.<ext>`, with a numeric suffix rather than an overwrite when
two inputs share a name):

| Flag in a batch | Writes |
|-----------------|--------|
| `--json DIR` / `--pdf DIR` / `--excel DIR` / `--csv DIR` | one file per input into `DIR` |
| bare `--json` / `--pdf` / `--excel` / `--csv` | one auto-named file per input in the current directory |
| `--all DIR` | all four formats of every input into `DIR` |
| bare `--all` | one `<file>_output/` directory per input, as for a single file |
| `--json -` | refused (exit `2`): standard output cannot hold several JSON documents |

If an output path exists and is not a directory, the run stops with exit `1`
before any file is parsed.

**What is printed.** A batch never writes JSON to standard output. Each input
prints its summary when `--summary` is given or when no output flag is, then its
list of generated files; errors and warnings go to standard error and name the
file (`Error: DDD/x.ddd: no tachograph structure was decoded`). The run ends
with a table of every input:

```
============================================================
BATCH SUMMARY: 3 inputs, 2 OK, 1 failed
============================================================
File            Gen              Type  Integrity   Days  Errors
DDD/card.ddd    G1 (Digital)     Card  verified     242  -
DDD/vu.ddd      G2.2 (Smart V2)  VU    partial       31  -
DDD/broken.ddd  -                -     -              -  no tachograph structure was decoded
```

*Integrity* is the canonical verdict — `verified`, `partial`, `unverified` or
`corrupt` — the same classification the window's integrity badge uses; *Days*
counts the distinct days with activity records. `-q` holds back the summaries,
the file lists and the table; errors still reach standard error.

A file whose signature chain passes through a certificate on the program's
built-in list of revoked certificates is `unverified`, never `verified`. With
`--summary` a *Revoked certificate* line names it and the day the list was read;
the JSON has the matches under `certificate_revoked`. The exports carry the same
sentence as a *Revoked certificate* row of the summary. The JRC gives no date of
revocation, so this does not by itself show the data to be false (see the GUI
guide, *Revoked certificates*).

**Errors.** One bad input never stops the batch: it is reported, gets its row in
the table, and the next input is processed. The exit code is `1` if any input
failed (missing, unparsable, not a tachograph download, an export failed, or an
empty directory), `0` otherwise.

Files are processed one after another in a single process; there is no parallel
mode.

---

## Integrating with Scripts

The default invocation puts the JSON on standard output and the human summary on
standard error, so a script can pipe the default output directly. It can equally
ask for a JSON file and parse that:

```bash
python -m app.cli file.ddd --json result.json --quiet

jq '.driver' result.json
jq '.metadata.integrity_check' result.json
jq '.activities[].date' result.json
jq '.metadata.coverage_pct' result.json
```

`--quiet` keeps standard output empty, so a loop's log stays readable and nothing
is lost if the caller redirects it.
