import datetime as dt
import typing

from django.db import models
from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from abstract.charts import ChartData
from services.email.dmarc.models import DmarcFailureReport, DmarcRecord, DmarcReport
from services.email.mta.models import TlsReport
from services.email.reputation.models import FblReport


class ReportType(models.TextChoices):
    DMARC = "dmarc", _("DMARC")
    DMARC_FAILURES = "failures", _("DMARC failures")
    TLS = "tls", _("TLS")
    FBL = "fbl", _("FBL")


class ChartSeries(typing.NamedTuple):
    value: str
    label: str


DMARC_SERIES = (
    (
        ChartSeries("dmarc-pass", _("DMARC passed")),
        DmarcReport.Disposition.NONE,
        "var(--color-chart-green)",
    ),
    (
        ChartSeries("dmarc-quarantine", _("DMARC quarantined")),
        DmarcReport.Disposition.QUARANTINE,
        "var(--color-chart-yellow)",
    ),
    (
        ChartSeries("dmarc-reject", _("DMARC rejected")),
        DmarcReport.Disposition.REJECT,
        "var(--color-chart-red)",
    ),
)


def create_report_chart(org, report_types):
    """Return chart data per day, grouped by report series."""
    start_at = timezone.localdate() - dt.timedelta(days=ChartData.DAYS - 1)
    rows = []
    series = []
    colors = {}

    def add_series(chart_series, color, counts):
        series.append(chart_series)
        colors[chart_series.value] = color
        rows.extend(
            {
                "day": row["day"],
                "series": chart_series.value,
                "count": row["count"] or 0,
            }
            for row in counts
        )

    if ReportType.DMARC in report_types:
        for chart_series, disposition, color in DMARC_SERIES:
            counts = (
                DmarcRecord.objects.filter(
                    report__org=org,
                    report__created_at__date__gte=start_at,
                    disposition=disposition,
                )
                .annotate(day=TruncDate("report__created_at"))
                .values("day")
                .annotate(count=Sum("count"))
            )
            add_series(chart_series, color, counts)

    if ReportType.DMARC_FAILURES in report_types:
        counts = (
            DmarcFailureReport.objects.filter(org=org, created_at__date__gte=start_at)
            .annotate(day=TruncDate("created_at"))
            .values("day")
            .annotate(count=Count("pk"))
        )
        add_series(
            ChartSeries("failures", _("DMARC failures")),
            "var(--color-chart-gray)",
            counts,
        )

    if ReportType.TLS in report_types:
        counts = (
            TlsReport.objects.filter(org=org, created_at__date__gte=start_at)
            .annotate(day=TruncDate("created_at"))
            .values("day")
            .annotate(count=Sum("failed_session_count"))
        )
        add_series(
            ChartSeries("tls", _("TLS failures")),
            "var(--color-chart-blue)",
            counts,
        )

    if ReportType.FBL in report_types:
        counts = (
            FblReport.objects.filter(org=org, created_at__date__gte=start_at)
            .annotate(day=TruncDate("created_at"))
            .values("day")
            .annotate(count=Count("pk"))
        )
        add_series(ChartSeries("fbl", _("FBL")), "var(--color-chart-orange)", counts)

    return ChartData.create(rows, series, colors, start_at, "series")
