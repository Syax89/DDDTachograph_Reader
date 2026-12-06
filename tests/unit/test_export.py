import csv
import os
import sys
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timedelta
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.export import ExportManager
from core.utils.report_format import build_monthly_activity_report, summary_rows


MOCK_DATA = {
    "metadata": {
        "filename": "mock_file.ddd",
        "parsed_at": "2026-06-08 19:00",
        "integrity_check": "VERIFIED (LOCAL CHAIN)",
        "generation": "G2 (Smart)",
        "file_size_bytes": 12345,
        "coverage_pct": 100.0,
        "is_vu": False,
        "decoder_failure_count": 0,
    },
    "coverage": {
        "byte_accounted_bytes": 12345,
        "byte_accounted_pct": 100.0,
        "unknown_bytes": 12,
        "unknown_pct": 0.1,
        "structurally_identified_bytes": 12333,
        "structurally_identified_pct": 99.9,
    },
    "driver": {
        "firstname": "Mario",
        "surname": "Rossi",
        "card_number": "IT123456789"
    },
    "vehicle": {
        "plate": "AA123BB",
        "vin": "VIN1234567890"
    },
    "activities": [
        {
            "date": "01/06/2026",
            "odometer_km": 150,
            "changes": [
                {"activity": "DRIVE", "time": "08:00"},
                {"activity": "REST", "time": "12:00"}
            ]
        },
        {
            "date": "02/06/2026",
            "odometer_km": 200,
            "changes": [
                {"activity": "DRIVE", "time": "09:00"},
                {"activity": "REST", "time": "13:00"}
            ]
        }
    ],
    "events": [
        {"description": "Over speeding", "begin": "2026-06-01T10:30:00+00:00",
         "end": "2026-06-01T10:35:00+00:00", "confidence": "high"},
    ],
    "faults": [
        {"description": "Sensor fault", "begin": "2026-06-02T11:00:00+00:00",
         "end": "N/A", "confidence": "medium"},
    ],
    "locations": [
        {"date": "01/06/2026 10:00", "latitude": 45.4642, "longitude": 9.1900, "description": "Milano"},
        {"date": "02/06/2026 11:00", "latitude": 41.9028, "longitude": 12.4964, "description": "Roma"}
    ],
    "border_crossings": [
        {"confidence": "high", "country_left": "I", "country_entered": "F", "odometer_km": 12345},
    ],
}


class TestExportManager(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.excel_path = os.path.join(self.tmpdir, "export_test.xlsx")
        self.csv_path = os.path.join(self.tmpdir, "export_test.csv")
        self.pdf_path = os.path.join(self.tmpdir, "export_test.pdf")
        self.mock_data = MOCK_DATA

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmpdir)

    @staticmethod
    def _cover_stats(captured):
        """Label → value of the cover's activity-totals grid.

        The grid's cells are Paragraphs, so the captured creation order holds
        each label immediately before its value.
        """
        stats = {}
        for index, text in enumerate(captured[:-1]):
            if text in {"Drive", "Work", "Rest", "Available", "Unknown", "Total"}:
                stats.setdefault(text, captured[index + 1])
        return stats

    def test_export_to_excel(self):
        ExportManager.export_to_excel(self.mock_data, self.excel_path)
        self.assertTrue(os.path.exists(self.excel_path))

        from openpyxl import load_workbook
        wb = load_workbook(self.excel_path)
        sheets = set(wb.sheetnames)

        self.assertIn("Summary", sheets)
        self.assertIn("Daily Activities", sheets)
        self.assertIn("Events", sheets)
        self.assertIn("Faults", sheets)
        self.assertIn("GPS Locations", sheets)
        self.assertIn("Border Crossings", sheets)

        # Summary carries file, driver and vehicle info
        summary_text = "\n".join(
            str(c.value) for row in wb["Summary"].iter_rows() for c in row if c.value)
        self.assertIn("mock_file.ddd", summary_text)
        self.assertIn("Mario Rossi", summary_text)
        self.assertIn("AA123BB", summary_text)
        self.assertIn("Byte-accounted coverage", summary_text)
        self.assertIn("Unknown bytes", summary_text)
        self.assertNotIn("Coverage", [cell.value for cell in wb["Summary"]["A"]])

        # Daily Activities: the shared report's day rows with typed cells; the
        # monthly subtotal rows are on their own sheet (test_export_excel_layout).
        ws = wb["Daily Activities"]
        # Description in row 1, headers in row 2
        self.assertIn("Daily activity", str(ws.cell(row=1, column=1).value))
        headers = [c.value for c in ws[2]]
        self.assertIn("Date", headers)
        self.assertIn("Drive (h:mm)", headers)
        self.assertIn("Work (h:mm)", headers)
        self.assertIn("Rest (h:mm)", headers)
        self.assertIn("Available (h:mm)", headers)
        self.assertIn("Unknown (h:mm)", headers)
        self.assertIn("Total (h:mm)", headers)
        rows_read = ws.max_row - 2  # skip desc row and header
        self.assertEqual(rows_read, 2)  # the 2 days, not the monthly subtotal
        self.assertEqual(ws.cell(row=3, column=1).value, datetime(2026, 6, 1))
        self.assertEqual(ws.cell(row=3, column=3).value, timedelta(hours=4))
        self.assertEqual(wb["Monthly Activities"].cell(row=3, column=1).value,
                         "06/2026 TOTAL")
        self.assertEqual(wb["Monthly Activities"].cell(row=3, column=3).value,
                         timedelta(hours=8))

        # Events: humanised columns, typed UTC timestamps, hidden keys dropped
        ws = wb["Events"]
        # Row 1 = description, row 2 = headers, row 3+ = data
        headers = [c.value for c in ws[2]]
        self.assertIn("Description", headers)
        self.assertNotIn("Confidence", headers)
        values = [c.value for c in ws[3]]
        self.assertIn(datetime(2026, 6, 1, 10, 30), values)
        begin = ws.cell(row=3, column=headers.index("Begin") + 1)
        self.assertEqual(begin.number_format, 'yyyy-mm-dd hh:mm"Z"')
        # Description is in a merged cell row 1
        desc = ws.cell(row=1, column=1).value
        self.assertIsNotNone(desc)

    def test_export_to_csv(self):
        ExportManager.export_to_csv(self.mock_data, self.csv_path)
        self.assertTrue(os.path.exists(self.csv_path))

        with open(self.csv_path, encoding="utf-8-sig") as handle:
            text = handle.read()

        self.assertIn("DDD TACHOGRAPH REPORT", text)
        self.assertIn("Mario Rossi", text)
        self.assertIn("Byte-accounted coverage;100.0% (12 345 / 12 345 bytes)", text)
        self.assertIn("Unknown bytes;12 (0.1%)", text)
        self.assertIn("=== DAILY ACTIVITIES ===", text)
        self.assertIn("=== EVENTS ===", text)
        # Section description row
        self.assertIn("Logged events", text)
        # Monthly activity report: Date, Odometer, hours columns + monthly totals
        self.assertIn("Date;Odometer km;Drive (h);Work (h);Rest (h);Available (h);Unknown (h);Total (h)", text)
        self.assertIn("01/06/2026", text)
        self.assertIn("04:00", text)
        self.assertIn("06/2026 TOTAL", text)
        # UTC note
        self.assertIn("UTC", text)
        # Formatted timestamp, not raw ISO
        self.assertIn("2026-06-01 10:30", text)
        self.assertNotIn("2026-06-01T10:30:00+00:00", text)

    def test_csv_section_titles_are_not_escaped_as_formulas(self):
        """A title row is a marker, not data: ``=== X ===`` must not gain a
        leading apostrophe (it would stop being the documented marker)."""
        ExportManager.export_to_csv(self.mock_data, self.csv_path)

        with open(self.csv_path, encoding="utf-8-sig") as handle:
            lines = handle.read().splitlines()

        titles = [line for line in lines if line.startswith(("===", "'==="))]
        self.assertIn("=== DAILY ACTIVITIES ===", titles)
        self.assertIn("=== EVENTS ===", titles)
        self.assertEqual([line for line in titles if line.startswith("'")], [])
        # Every emitted title is one of the exported sections, unabridged.
        self.assertTrue(all(line.endswith(" ===") for line in titles))

    def test_csv_lists_the_signature_material_the_other_formats_carry(self):
        """Excel and the PDF carry the TREP verdicts and the VU certificates.

        The CSV is one block per section of the same report, so those blocks
        must be there too — a VU download's signature result is not a
        workbook-only fact.
        """
        data = deepcopy(self.mock_data)
        data["signature_verification"] = {
            "summary": "All TREPs valid (root anchored)",
            "treps": [{"trep": "0x21", "status": "valid", "length": 64}],
        }
        data["vu_certificates"] = [{"car": "IT", "format": "CVC"}]

        ExportManager.export_to_csv(data, self.csv_path)

        with open(self.csv_path, encoding="utf-8-sig") as handle:
            text = handle.read()

        self.assertIn("=== TREP SIGNATURES ===", text)
        self.assertIn("=== VU CERTIFICATES ===", text)
        trep_block = text.split("=== TREP SIGNATURES ===")[1].split("\n\n")[0]
        self.assertIn("valid", trep_block)
        self.assertIn("Signature verification of each TREP block (VU files).", text)
        self.assertIn("Certificates found in the file (VU files).", text)

    def test_csv_section_marker_rows_bypass_the_formula_guard(self):
        """The marker rows — and only they — are written unescaped.

        ``=== EVENTS ===`` starts with ``=``, so a marker written through the
        formula guard would become ``'=== EVENTS ===`` and stop being the
        documented section marker. Everything else stays protected: the
        description under the marker keeps its own row, and a formula-shaped
        value (an event description) still gains the guarding apostrophe.
        """
        data = deepcopy(self.mock_data)
        data["events"][0]["description"] = "=cmd|' /c calc'!A0"
        ExportManager.export_to_csv(data, self.csv_path)

        with open(self.csv_path, newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle, delimiter=";"))
        first_column = [row[0] for row in rows if row]

        self.assertIn("=== EVENTS ===", first_column)
        self.assertNotIn("'=== EVENTS ===", first_column)
        self.assertEqual([v for v in first_column if v.startswith("'===")], [])

        # The row after the marker is the section's description, not a second
        # marker (nothing re-uses the marker exemption for it).
        marker = first_column.index("=== EVENTS ===")
        self.assertEqual(
            first_column[marker + 1],
            "Logged events (card insertion, power loss, security breach, "
            "motion conflicts, etc.).")

        # A formula-shaped description is still data: it keeps the apostrophe.
        self.assertIn("'=cmd|' /c calc'!A0", first_column)
        self.assertNotIn("=cmd|' /c calc'!A0", first_column)

    def test_summary_expands_nation_codes_the_way_the_tables_do(self):
        """The cover and the workbook Summary print a nation as the tables do:
        a country name, not the bare code (``I`` beside ``Italy``)."""
        data = deepcopy(self.mock_data)
        data["driver"]["issuing_nation"] = "I"
        data["vehicle"]["registration_nation"] = "D"

        rows = dict(summary_rows(data))

        self.assertEqual(rows["Issuing Nation"], "Italy")
        self.assertEqual(rows["Vehicle Registration Nation"], "Germany")

    def test_summary_labels_distinguish_accounted_unknown_and_structural_metrics(self):
        rows = dict(summary_rows(self.mock_data))

        self.assertEqual(rows["Byte-accounted coverage"], "100.0% (12 345 / 12 345 bytes)")
        self.assertEqual(rows["Unknown bytes"], "12 (0.1%)")
        self.assertEqual(
            rows["Structurally identified coverage"],
            "99.9% (not a semantic decoding rate)",
        )
        self.assertNotIn("Coverage", rows)

    def test_export_to_pdf(self):
        ExportManager.export_to_pdf(self.mock_data, self.pdf_path)
        self.assertTrue(os.path.exists(self.pdf_path))
        with open(self.pdf_path, "rb") as handle:
            head = handle.read(5)
        self.assertEqual(head, b"%PDF-")
        self.assertGreater(os.path.getsize(self.pdf_path), 1000)

    def test_spreadsheet_exports_neutralize_formula_text(self):
        data = deepcopy(self.mock_data)
        formulas = ["=SUM(1,1)", "+SUM(1,1)", "-SUM(1,1)", "@SUM(1,1)"]
        data["metadata"]["filename"] = formulas[0]
        data["events"] = [
            {"description": formula, "begin": "2026-06-01T10:30:00+00:00"}
            for formula in formulas
        ]
        data["events"][0]["=untrusted_header"] = "value"
        data["events"][0]["negative_number"] = -42

        ExportManager.export_to_csv(data, self.csv_path)
        with open(self.csv_path, newline="", encoding="utf-8-sig") as handle:
            csv_values = [value for row in csv.reader(handle, delimiter=";") for value in row]

        for formula in formulas:
            self.assertIn("'" + formula, csv_values)
        self.assertIn("'=untrusted Header", csv_values)
        self.assertIn("-42", csv_values)
        self.assertNotIn("'-42", csv_values)
        self.assertIn("2026-06-01 10:30Z", csv_values)

        ExportManager.export_to_excel(data, self.excel_path)
        from openpyxl import load_workbook
        wb = load_workbook(self.excel_path)
        excel_values = [
            cell.value for sheet in wb.worksheets for row in sheet.iter_rows() for cell in row
            if cell.value is not None
        ]

        for formula in formulas:
            self.assertIn("'" + formula, excel_values)
        self.assertIn("'=untrusted Header", excel_values)
        self.assertIn("-42", excel_values)
        self.assertNotIn("'-42", excel_values)
        # A UTC timestamp is a real date-time cell; its zone survives in the
        # cell's number format (Excel has no time zones).
        self.assertIn(datetime(2026, 6, 1, 10, 30), excel_values)
        self.assertNotIn("2026-06-01 10:30Z", excel_values)

    def test_spreadsheet_formula_protection_handles_leading_whitespace(self):
        from app.export import _spreadsheet_value

        for formula in ("\t=SUM(1,1)", "\r+SUM(1,1)", "\n@SUM(1,1)", "  =SUM(1,1)"):
            assert _spreadsheet_value(formula) == "'" + formula
        assert _spreadsheet_value("  -42") == "  -42"

    def test_excel_drops_control_bytes_from_every_cell_it_writes(self):
        """A decoded field can carry a control byte; XML 1.0 forbids it.

        Data cells were already cleaned, so a byte in the summary block or in a
        column header used to abort the whole workbook export.
        """
        data = deepcopy(self.mock_data)
        data["driver"]["firstname"] = "TEST\x01NAME_D"
        data["events"][0]["description"] = "Over \x02speeding"
        data["events"][0]["\x01untrusted_header"] = "value"

        ExportManager.export_to_excel(data, self.excel_path)

        from openpyxl import load_workbook
        wb = load_workbook(self.excel_path)
        values = [cell.value for sheet in wb.worksheets
                  for row in sheet.iter_rows() for cell in row
                  if isinstance(cell.value, str)]

        self.assertIn("TESTNAME_D Rossi", "\n".join(values))
        self.assertIn("Over speeding", values)
        self.assertIn("untrusted Header", values)
        self.assertFalse([value for value in values if "\x01" in value or "\x02" in value])

    def test_excel_control_bytes_cannot_smuggle_a_formula_in(self):
        """A control byte must not hide a formula from the guard.

        The XLSX writer drops XML-illegal bytes, so a value that begins with one
        was never recognised as a formula candidate: stripping afterwards left a
        cell that *starts* with "=", which openpyxl stores as a live formula.
        Strip first, then guard — in the summary block and in a data cell alike.
        """
        data = deepcopy(self.mock_data)
        data["driver"]["firstname"] = "\x01=1+1"
        data["events"][0]["description"] = "\x02=2+2"

        ExportManager.export_to_excel(data, self.excel_path)

        from openpyxl import load_workbook
        wb = load_workbook(self.excel_path)
        formulas = [(sheet.title, cell.coordinate, cell.value)
                    for sheet in wb.worksheets
                    for row in sheet.iter_rows() for cell in row
                    if cell.data_type == "f"]
        self.assertEqual(formulas, [])

        values = [cell.value for sheet in wb.worksheets
                  for row in sheet.iter_rows() for cell in row
                  if isinstance(cell.value, str)]
        self.assertIn("'=1+1 Rossi", "\n".join(values))
        self.assertIn("'=2+2", values)

    def test_excel_skips_sections_without_visible_columns(self):
        data = deepcopy(self.mock_data)
        data["events"] = [{"source": "internal", "confidence": "low"}]

        ExportManager.export_to_excel(data, self.excel_path)

        self.assertTrue(os.path.exists(self.excel_path))

    def test_pdf_escapes_dynamic_paragraph_text(self):
        data = deepcopy(self.mock_data)
        data["metadata"]["filename"] = "file & <alter> >.ddd"
        data["metadata"]["generation"] = "G2 <untrusted>"
        data["driver"]["surname"] = "<b>Rossi</b> & Co"
        data["events"][0]["description"] = "Text & <b>must not be markup</b> >"

        from reportlab.platypus import Paragraph as ReportLabParagraph

        paragraph_text = []

        def capture_paragraph(text, *args, **kwargs):
            paragraph_text.append(text)
            return ReportLabParagraph(text, *args, **kwargs)

        with patch("reportlab.platypus.Paragraph", side_effect=capture_paragraph):
            ExportManager.export_to_pdf(data, self.pdf_path)

        self.assertIn("Text &amp; &lt;b&gt;must not be markup&lt;/b&gt; &gt;", paragraph_text)
        self.assertIn(
            "file &amp; &lt;alter&gt; &gt;.ddd  ·  G2 &lt;untrusted&gt;  ·  Driver Card",
            paragraph_text,
        )
        self.assertIn("Mario &lt;b&gt;Rossi&lt;/b&gt; &amp; Co", paragraph_text)

    def test_pdf_handles_malformed_activity_times_without_corrupting_the_row(self):
        _, valid_rows = build_monthly_activity_report(self.mock_data["activities"])
        self.assertEqual(valid_rows[0][2], "04:00")
        self.assertEqual(valid_rows[0][4], "12:00")
        # 00:00-08:00 has no leading 00:00 status entry -> UNKNOWN; the day spans
        # 00:00→24:00 instead of shrinking to 16h (REPORT-OVERNIGHT-GAP).
        self.assertEqual(valid_rows[0][6], "\u26a0 08:00")
        self.assertEqual(valid_rows[0][-1], "24:00")

        malformed_activities = [{
            "date": "03/06/2026",
            "changes": [
                {"activity": "DRIVE", "time": "not-a-time"},
                {"activity": "REST", "time": "12:00"},
            ],
        }]
        _, malformed_rows = build_monthly_activity_report(malformed_activities)
        self.assertEqual(malformed_rows[0][2], "00:00")
        self.assertEqual(malformed_rows[0][4], "12:00")
        self.assertEqual(malformed_rows[0][-1], "24:00")

        data = deepcopy(self.mock_data)
        data["activities"] = malformed_activities
        ExportManager.export_to_pdf(data, self.pdf_path)
        self.assertTrue(os.path.exists(self.pdf_path))

    def test_pdf_cover_and_report_handle_unknown_activity_consistently(self):
        """An unrecognised activity label must not vanish, and the PDF cover
        (which sums only DRIVE/WORK/REST) must stay consistent with the report.

        Both ways: the report's Unknown column becomes real, and the cover's
        Drive/Rest figures equal the report's (single source of truth) instead
        of silently absorbing the unknown minutes.
        """
        data = deepcopy(self.mock_data)
        data["activities"] = [{
            "date": "01/06/2026",
            "changes": [
                {"activity": "DRIVE", "time": "08:00"},
                {"activity": "MYSTERY", "time": "10:00"},  # unrecognised
                {"activity": "REST", "time": "12:00"},
            ],
        }]

        captured = []
        from reportlab.platypus import Paragraph as ReportLabParagraph

        def capture(text, *args, **kwargs):
            captured.append(text)
            return ReportLabParagraph(text, *args, **kwargs)

        with patch("reportlab.platypus.Paragraph", side_effect=capture):
            ExportManager.export_to_pdf(data, self.pdf_path)

        # The cover states every bucket the table engine reports (XF-F3) in the
        # same h:mm style the monthly table uses. The 00:00-08:00 gap is UNKNOWN
        # 8 h and the MYSTERY 10:00-12:00 is UNKNOWN 2 h, so Unknown = 10 h and
        # the Total matches the table (24 h).
        stats = self._cover_stats(captured)
        self.assertEqual(stats["Drive"], "02:00")
        self.assertEqual(stats["Rest"], "12:00")
        self.assertEqual(stats["Available"], "00:00")
        self.assertEqual(stats["Unknown"], "10:00")
        self.assertEqual(stats["Total"], "24:00")

        # The report shows the SAME Drive/Rest and keeps the unknown hours.
        _, rows = build_monthly_activity_report(data["activities"])
        row = rows[0]
        self.assertEqual(row[2], "02:00")          # Drive matches the cover
        self.assertEqual(row[4], "12:00")          # Rest matches the cover
        self.assertEqual(row[6], "\u26a0 10:00")   # Unknown hours kept
        self.assertEqual(row[7], "24:00")          # Table total == cover total


if __name__ == "__main__":
    unittest.main()
