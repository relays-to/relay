import datetime as dt

from django.db.models import TextChoices

from abstract.charts import ChartData


class Status(TextChoices):
    PASS = "pass", "Pass"
    FAIL = "fail", "Fail"


STATUS_COLORS = {"pass": "green", "fail": "red"}


class TestChartData:
    def test_create__returns_series_for_all_choices(self):
        result = ChartData.create(
            [], list(Status), STATUS_COLORS, dt.date(2026, 1, 1), "status"
        )
        assert len(result["series"]) == 2
        assert result["series"][0]["key"] == "pass"
        assert result["series"][0]["color"] == "green"

    def test_create__returns_rows_for_chart_days(self):
        result = ChartData.create(
            [], list(Status), STATUS_COLORS, dt.date(2026, 1, 1), "status"
        )
        assert len(result["rows"]) == ChartData.DAYS
        assert result["rows"][0]["day"] == "2026-01-01"

    def test_create__fills_zero_for_missing_days(self):
        result = ChartData.create(
            [], list(Status), STATUS_COLORS, dt.date(2026, 1, 1), "status"
        )
        assert result["rows"][0]["pass"] == 0
        assert result["rows"][0]["fail"] == 0

    def test_create__aggregates_counts_from_rows(self):
        start_at = dt.date(2026, 1, 1)
        rows = [
            {"day": start_at, "status": "pass", "count": 5},
            {"day": start_at, "status": "fail", "count": 3},
        ]
        result = ChartData.create(rows, list(Status), STATUS_COLORS, start_at, "status")
        assert result["rows"][0]["pass"] == 5
        assert result["rows"][0]["fail"] == 3

    def test_create__uses_gray_color_for_unknown_choice(self):
        class Extra(TextChoices):
            UNKNOWN = "unknown", "Unknown"

        result = ChartData.create(
            [], [Extra.UNKNOWN], {}, dt.date(2026, 1, 1), "status"
        )
        assert result["series"][0]["color"] == "var(--color-chart-gray)"
