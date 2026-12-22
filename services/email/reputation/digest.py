import datetime as dt
import typing

from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from django.utils.safestring import mark_safe
from django.utils.translation import gettext, ngettext

from accounts.models import Organization
from services.email.msa.models import OutgoingMessage

from .billing import calculate_month_cost
from .chart import WeekChart
from .charts import VolumeChart, sent_per_day
from .evaluation import ReputationSummary, create_reputation_stats


def create_org_digest(org: Organization) -> dict[str, typing.Any]:
    """Return the numbers the mail shows for one organization."""
    volume_chart = VolumeChart.create(org)
    window_days = max(settings.REPUTATION_WINDOW_DAYS, 1)
    start_at = timezone.localdate() - dt.timedelta(days=window_days - 1)
    window_counts = sent_per_day(org, start_at)
    return create_digest_context(
        org,
        stats=create_reputation_stats(org),
        month_messages=volume_chart["this_month_total"],
        daily_counts=[
            window_counts.get(start_at + dt.timedelta(days=offset), 0)
            for offset in range(window_days)
        ],
        recipients=count_window_recipients(org, window_days),
    )


def count_window_recipients(org: Organization, window_days: int) -> int:
    """Return how many distinct addresses the window's messages were addressed to."""
    # Keep the window and the filters in step with `calculate_org_reputation`.
    return (
        OutgoingMessage.objects.filter(
            org=org,
            created_at__gte=timezone.now() - dt.timedelta(days=window_days),
        )
        .exclude(status=OutgoingMessage.Status.SANDBOXED)
        .exclude(is_sandbox=True)
        .values("rcpt_to")
        .distinct()
        .count()
    )


def get_illustration(stats: ReputationSummary) -> tuple[str, str]:
    """Return the light and dark illustrations for one window, none on a breach."""
    match stats:
        case _ if stats["hard_bounce_over_limit"] or stats["complaint_over_limit"]:
            return "", ""
        case _:
            return (
                "img/illustrations/all-the-data-light.svg",
                "img/illustrations/all-the-data-dark.svg",
            )


def format_message_interval(daily_average: int) -> str:
    """Return how often a message left the building, in words."""
    # The minute arm starts at 90 seconds, so only the seconds arm has a singular.
    interval = dt.timedelta(days=1) / daily_average if daily_average else dt.timedelta()
    match seconds := int(interval.total_seconds()):
        case 0 if daily_average:  # the interval truncates below one second
            return gettext("more than one a second")
        case 0:
            return ""
        case _ if interval < dt.timedelta(seconds=90):
            return ngettext(
                "one every second", "one every %(count)d seconds", seconds
            ) % {"count": seconds}
        case _ if interval < dt.timedelta(minutes=90):
            return gettext("one every %(count)d minutes") % {
                "count": round(interval / dt.timedelta(minutes=1))
            }
        case _:
            return gettext("one every %(count)d hours") % {
                "count": round(interval / dt.timedelta(hours=1))
            }


def create_digest_context(
    org: Organization,
    stats: ReputationSummary,
    month_messages: int,
    daily_counts: list[int],
    recipients: int,
) -> dict[str, typing.Any]:
    """Return the rates, their limits, and the month so far for one organization."""
    window_days = max(settings.REPUTATION_WINDOW_DAYS, 1)
    free_monthly_messages = settings.FREE_MONTHLY_MESSAGES
    illustration = get_illustration(stats)
    return {
        "stats": stats,
        "organization": org.slug,
        "window_phrase": ngettext("last %d day", "last %d days", window_days)
        % window_days,
        "daily_average": round(stats["total_sent"] / window_days),
        "illustration_light": illustration[0],
        "illustration_dark": illustration[1],
        "message_interval": format_message_interval(
            round(stats["total_sent"] / window_days)
        ),
        "bounce_threshold": settings.REPUTATION_BOUNCE_RATE_THRESHOLD,
        "complaint_threshold": settings.REPUTATION_COMPLAINT_RATE_THRESHOLD,
        "month_messages": month_messages,
        "recipients": recipients,
        "week_chart": (
            # The week chart builds its markup from integer counts.
            mark_safe(WeekChart.create(daily_counts))  # noqa: S308
            if any(daily_counts)
            else ""
        ),
        "cost": calculate_month_cost(month_messages, is_free=org.is_free),
        "is_free": org.is_free,
        "free_monthly_messages": free_monthly_messages,
        "dashboard_path": reverse("monitoring:overview", kwargs={"org_slug": org.slug}),
    }


def create_sample_digest() -> dict[str, typing.Any]:
    """Return a busy window for the mail preview."""
    return create_digest_context(
        Organization(slug="acme"),
        stats=ReputationSummary(
            total_sent=12480,
            hard_bounces=0,
            soft_bounces=17,
            complaints=0,
            hard_bounce_rate=0.0,
            complaint_rate=0.0,
            hard_bounce_over_limit=False,
            complaint_over_limit=False,
        ),
        month_messages=42100,
        daily_counts=[980, 1420, 2310, 1750, 2640, 1880, 1500],
        recipients=214,
    )
