import datetime as dt

from django.db.models import Count
from django.db.models.functions import TruncDate
from django.utils import timezone

from abstract.charts import ChartData

from .models import SuppressionEntry


class SuppressionChart:
    """Chart data for suppression entries grouped by reason."""

    COLORS = {
        "bounce": "var(--color-chart-red)",
        "manual": "var(--color-chart-gray)",
    }

    @classmethod
    def create(cls, org):
        """Return chart data for suppression entries grouped by reason."""
        start = timezone.localdate() - dt.timedelta(days=ChartData.DAYS - 1)
        rows = (
            SuppressionEntry.objects.filter(org=org, created_at__date__gte=start)
            .annotate(day=TruncDate("created_at"))
            .values("day", "reason")
            .annotate(count=Count("id"))
        )
        return ChartData.create(
            rows,
            list(SuppressionEntry.Reason),
            cls.COLORS,
            start,
            "reason",
        )
