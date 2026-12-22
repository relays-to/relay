import datetime as dt


class ChartData:
    """Chart series and rows for a stacked bar chart."""

    DAYS = 30

    @classmethod
    def create(cls, rows, choices, colors, start_at, group_field):
        """
        Return chart series and rows for a stacked bar chart.

        Args:
            rows: pre-aggregated queryset rows with keys `day`, `group_field`
                and `count`.
            choices: list of choice enum values (for example, `list(Model.Status)`).
            colors: dict mapping choice value to a CSS color string.
            start_at: start `date` for the chart range.
            group_field: key in each row dict that holds the group value
                (for example, `status`, `disposition`).

        """
        counts = {}
        for row in rows:
            counts.setdefault(row["day"], {})[row[group_field]] = row["count"]
        series = [
            {
                "key": choice.value,
                "label": str(choice.label),
                "color": colors.get(choice.value, "var(--color-chart-gray)"),
            }
            for choice in choices
        ]
        days = [start_at + dt.timedelta(days=offset) for offset in range(cls.DAYS)]
        return {
            "series": series,
            "rows": [
                {
                    "day": day.isoformat(),
                    **{
                        choice.value: counts.get(day, {}).get(choice.value, 0)
                        for choice in choices
                    },
                }
                for day in days
            ],
        }
