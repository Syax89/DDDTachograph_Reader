"""Legal notice and download-interval notes in every export (core/utils/legal_notice.py)."""
import csv
from copy import deepcopy
from unittest.mock import patch

import pytest

from app.export import ExportManager
from core.utils.legal_notice import (
    DOWNLOAD_LIMITS_NOTE, LABEL_INTERVAL, LABEL_LIMITS, LABEL_NOTICE, LEGAL_NOTICE, SHORT_NOTICE,
    download_interval_notes, legal_notice_rows,
)

CARD = {
    "metadata": {"filename": "card.ddd", "is_vu": False, "generation": "G2 (Smart)"},
    "activities": [
        {"date": "01/03/2025", "changes": [{"activity": "DRIVE", "time": "08:00"}]},
        {"date": "31/03/2025", "recorded_until": "10:00",
         "changes": [{"activity": "REST", "time": "00:00"}]},
    ],
}


def _card(previous):
    data = deepcopy(CARD)
    data["card_downloads"] = [{"download_time": previous}]
    return data


def _days(first, count, step=1, inserted=True):
    """``count`` day records from ``first`` every ``step`` days, each with one change."""
    from datetime import date, timedelta
    start = date.fromisoformat(first)
    return [{"date": (start + timedelta(days=k * step)).strftime("%d/%m/%Y"),
             "changes": [{"activity": "REST", "time": "00:00", "card_inserted": inserted}]}
            for k in range(count)]


class TestDownloadInterval:
    def test_card_within_28_days_has_no_note(self):
        assert download_interval_notes(_card("2025-03-04T09:00:00+00:00")) == []

    def test_only_days_with_recorded_activity_count(self):
        # 581/2010 recital 3: 30 calendar days, but only two days with activity.
        assert download_interval_notes(_card("2025-03-01T09:00:00+00:00")) == []

    def test_card_beyond_28_days_with_recorded_activity(self):
        data = {"metadata": {"is_vu": False}, "activities": _days("2025-03-01", 30),
                "card_downloads": [{"download_time": "2025-03-01T09:00:00+00:00"}]}
        (note,) = download_interval_notes(data)
        assert note.startswith("29 days with a recorded activity")
        assert "581/2010, art. 1(3)(b)" in note and "recital 3" in note

    def test_28_days_with_activity_spread_over_more_calendar_days_is_fine(self):
        data = {"metadata": {"is_vu": False}, "activities": _days("2025-03-01", 29, step=2),
                "card_downloads": [{"download_time": "2025-03-01T09:00:00+00:00"}]}
        assert download_interval_notes(data) == []

    def test_days_without_a_card_do_not_count(self):
        data = {"metadata": {"is_vu": False},
                "activities": _days("2025-03-01", 1) + _days("2025-03-02", 40, inserted=False),
                "card_downloads": [{"download_time": "2025-03-01T09:00:00+00:00"}]}
        assert download_interval_notes(data) == []

    def test_file_not_reaching_back_gives_the_calendar_interval_only(self):
        (note,) = download_interval_notes(_card("2025-01-01T09:00:00+00:00"))
        assert "calendar days" in note and "No conclusion" in note

    def test_the_newest_previous_download_counts(self):
        data = _card("2025-01-01T00:00:00+00:00")
        data["card_downloads"].append({"download_time": "2025-03-20T00:00:00+00:00"})
        assert download_interval_notes(data) == []

    def test_interval_uses_utc_dates_not_elapsed_hours(self):
        # Previous download 1 Mar 23:00, activity on every day from 2 to 30 Mar: 29 activity
        # days, although under 29 x 24 hours have passed.
        data = {"metadata": {"is_vu": False},
                "activities": _days("2025-03-01", 1) + [
                    dict(day, recorded_until="01:00") if day["date"] == "30/03/2025" else day
                    for day in _days("2025-03-02", 29)],
                "card_downloads": [{"download_time": "2025-03-01T23:00:00+00:00"}]}
        (note,) = download_interval_notes(data)
        assert note.startswith("29 days with a recorded activity")

    def test_vu_reports_last_activity_and_downloadable_end_separately(self):
        data = {"metadata": {"is_vu": True}, "activities": _days("2025-01-01", 89),
                "download_activities": [{"downloading_time": "2025-01-01T00:00:00+00:00"}],
                "downloadable_periods": [{"max_downloadable_time": "2025-07-01T00:00:00+00:00"}]}
        # 88 activity days after the download: within 90, whatever the downloadable period says.
        assert download_interval_notes(data) == []
        data["activities"] = _days("2025-01-01", 95)
        (note,) = download_interval_notes(data)
        assert "last recorded activity is on 2025-04-05" in note
        assert "downloadable period ends on 2025-07-01" in note

    def test_vu_beyond_90_days(self):
        data = {"metadata": {"is_vu": True}, "activities": _days("2024-12-31", 105),
                "download_activities": [{"downloading_time": "2025-01-01T00:00:00+00:00"}],
                "downloadable_periods": [{"min_downloadable_time": "2024-06-01T00:00:00+00:00",
                                          "max_downloadable_time": "2025-04-15T00:00:00+00:00"}]}
        (note,) = download_interval_notes(data)
        assert note.startswith("103 days with a recorded activity") and "art. 1(3)(a)" in note

    def test_g1_vu_overview_fields(self):
        data = {"metadata": {"is_vu": True},
                "vu_overview": {"last_download": {"time": "2025-01-01T00:00:00+00:00"},
                                "downloadable_period": {"min": "N/A", "max": "2025-03-01T00:00:00+00:00"}}}
        assert download_interval_notes(data) == []
        data["vu_overview"]["downloadable_period"]["max"] = "2025-06-01T00:00:00+00:00"
        assert len(download_interval_notes(data)) == 1

    @pytest.mark.parametrize("data", [None, {}, {"metadata": "x", "card_downloads": "x"}, CARD,
                                      _card("garbage"), {"activities": [{"date": "bad"}],
                                                         "card_downloads": [{"download_time": "2020-01-01"}]}])
    def test_missing_or_malformed_data_gives_no_note(self, data):
        assert download_interval_notes(data) == []

    def test_rows(self):
        rows = legal_notice_rows(_card("2025-01-01T00:00:00+00:00"))
        assert [label for label, _ in rows] == [LABEL_NOTICE, LABEL_LIMITS, LABEL_INTERVAL]
        assert "no legal value" in rows[0][1]
        assert "56 days" in rows[1][1] and "165/2014" in rows[1][1]


class TestExports:
    def test_csv_starts_with_the_notice(self, tmp_path):
        path = tmp_path / "out.csv"
        ExportManager.export_to_csv(_card("2025-01-01T00:00:00+00:00"), str(path))
        with open(path, encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle, delimiter=";"))
        assert rows[1] == [LABEL_NOTICE, LEGAL_NOTICE]
        assert rows[2] == [LABEL_LIMITS, DOWNLOAD_LIMITS_NOTE]
        assert rows[3][0] == LABEL_INTERVAL

    def test_excel_summary_carries_the_notice(self, tmp_path):
        openpyxl = pytest.importorskip("openpyxl")
        path = tmp_path / "out.xlsx"
        ExportManager.export_to_excel(_card("2025-01-01T00:00:00+00:00"), str(path))
        sheet = openpyxl.load_workbook(path)["Summary"]
        values = [cell.value for row in sheet.iter_rows() for cell in row if cell.value]
        assert any(str(v).startswith(LEGAL_NOTICE) for v in values)
        assert LABEL_LIMITS in values and DOWNLOAD_LIMITS_NOTE in values
        assert LABEL_INTERVAL in values

    def test_pdf_cover_and_footer_carry_the_notice(self, tmp_path):
        pytest.importorskip("reportlab")
        from reportlab.pdfgen.canvas import Canvas
        from reportlab.platypus import Paragraph as RealParagraph
        texts, drawn = [], []
        real_draw = Canvas.drawString

        def capture(text, *args, **kwargs):
            texts.append(text)
            return RealParagraph(text, *args, **kwargs)

        def draw(self, x, y, text, *args, **kwargs):
            drawn.append(text)
            return real_draw(self, x, y, text, *args, **kwargs)

        with patch("reportlab.platypus.Paragraph", side_effect=capture), \
                patch.object(Canvas, "drawString", draw):
            ExportManager.export_to_pdf(_card("2025-01-01T00:00:00+00:00"), str(tmp_path / "out.pdf"))
        joined = "\n".join(map(str, texts))
        assert "no legal value" in joined
        assert "581/2010" in joined and "56 days" in joined
        assert SHORT_NOTICE in drawn
