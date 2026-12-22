import datetime as dt

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from domains.models import Domain
from services.email.message.models import Transmission
from services.email.msa.models import OutgoingMessage
from services.email.mta.models import IncomingMessage
from services.email.reputation.charts import ReputationChart, VolumeChart


def freeze_today(monkeypatch, day):
    monkeypatch.setattr(
        "services.email.reputation.charts.timezone.localdate",
        lambda: day,
    )


def create_message(org, day):
    domain = Domain.objects.get_or_create(name="acme.com", org=org)[0]
    message = OutgoingMessage.objects.create(
        org=org,
        domain=domain,
        mail_from="sender@acme.com",
        rcpt_to="rcpt@example.com",
        raw_body=SimpleUploadedFile("message.eml", b"body"),
    )
    OutgoingMessage.objects.filter(pk=message.pk).update(
        created_at=timezone.make_aware(dt.datetime.combine(day, dt.time(hour=12)))
    )
    return message


def create_received_message(org, day):
    domain = Domain.objects.get_or_create(name="acme.com", org=org)[0]
    message = IncomingMessage.objects.create(
        org=org,
        domain=domain,
        mail_from="report@gmail.com",
        rcpt_to="postmaster@acme.com",
    )
    IncomingMessage.objects.filter(pk=message.pk).update(
        created_at=timezone.make_aware(dt.datetime.combine(day, dt.time(hour=12)))
    )
    return message


@pytest.mark.django_db
class TestReputationChart:
    def test_create__with_a_zero_window_counts_as_one_day(
        self, org, settings, monkeypatch
    ):
        freeze_today(monkeypatch, dt.date(2026, 9, 19))
        settings.REPUTATION_WINDOW_DAYS = 0

        chart = ReputationChart.create(org)

        assert len(chart["rows"]) == 1
        assert chart["rows"][0]["day"] == "2026-09-19"
        assert chart["rows"][0]["hard_bounce_rate"] is None
        assert chart["rows"][0]["complaint_rate"] is None

    def test_create__with_a_negative_window_counts_as_one_day(
        self, org, settings, monkeypatch
    ):
        freeze_today(monkeypatch, dt.date(2026, 9, 19))
        settings.REPUTATION_WINDOW_DAYS = -7

        chart = ReputationChart.create(org)

        assert len(chart["rows"]) == 1
        assert chart["rows"][0]["day"] == "2026-09-19"

    def test_create__reports_the_cumulative_rates(self, org, settings, monkeypatch):
        freeze_today(monkeypatch, dt.date(2026, 9, 19))
        settings.REPUTATION_WINDOW_DAYS = 7
        create_message(org, dt.date(2026, 9, 15))
        bounced = create_message(org, dt.date(2026, 9, 16))
        Transmission.objects.create(
            message=bounced,
            status=Transmission.Status.BOUNCED,
            code=550,
            started_at=timezone.now(),
            finished_at=timezone.now(),
        )

        chart = ReputationChart.create(org)

        rows = chart["rows"]
        assert rows[2]["hard_bounce_rate"] == 0.0
        assert rows[3]["hard_bounce_rate"] == 50.0
        assert rows[-1]["hard_bounce_rate"] == 50.0
        assert rows[-1]["complaint_rate"] == 0.0

    def test_create__reports_the_cumulative_soft_bounce_rate(
        self, org, settings, monkeypatch
    ):
        freeze_today(monkeypatch, dt.date(2026, 9, 19))
        settings.REPUTATION_WINDOW_DAYS = 7
        hard = create_message(org, dt.date(2026, 9, 16))
        soft = create_message(org, dt.date(2026, 9, 16))
        soft.status = OutgoingMessage.Status.SOFT_BOUNCED
        soft.save(update_fields=["status"])
        Transmission.objects.create(
            message=hard,
            status=Transmission.Status.BOUNCED,
            code=550,
            started_at=timezone.now(),
            finished_at=timezone.now(),
        )
        Transmission.objects.create(
            message=soft,
            status=Transmission.Status.SOFT_BOUNCED,
            code=450,
            started_at=timezone.now(),
            finished_at=timezone.now(),
        )

        chart = ReputationChart.create(org)

        assert chart["hard_bounce_chart"]["series"][0]["key"] == "hard_bounce_rate"
        assert chart["soft_bounce_chart"]["series"][0]["key"] == "soft_bounce_rate"
        rows = chart["rows"]
        assert rows[2]["soft_bounce_rate"] is None
        assert rows[3]["soft_bounce_rate"] == 50.0
        assert rows[-1]["hard_bounce_rate"] == 50.0
        assert rows[-1]["soft_bounce_rate"] == 50.0
        assert (
            chart["hard_bounce_chart"]["subtitle"]
            == "1 hard bounce of 2 sent, limit 5.00%"
        )
        assert chart["soft_bounce_chart"]["subtitle"] == "1 soft bounce of 2 sent"
        assert chart["soft_bounce_chart"]["threshold"] is None


@pytest.mark.django_db
class TestVolumeChart:
    def test_create__covers_the_whole_month(self, org, monkeypatch):
        freeze_today(monkeypatch, dt.date(2026, 9, 19))

        chart = VolumeChart.create(org)

        assert len(chart["rows"]) == 30
        assert chart["rows"][0]["day"] == "2026-09-01"
        assert chart["rows"][-1]["day"] == "2026-09-30"

    def test_create__a_free_organization_has_no_free_tier_threshold(self, org):
        org.is_free = True
        org.save(update_fields=["is_free"])

        chart = VolumeChart.create(org)

        assert chart["threshold"] is None
        assert chart["subtitle"] == "Cumulative, this month and last month"

    def test_create__covers_a_short_month(self, org, monkeypatch):
        freeze_today(monkeypatch, dt.date(2026, 2, 15))

        chart = VolumeChart.create(org)

        assert len(chart["rows"]) == 28
        assert chart["rows"][0]["day"] == "2026-02-01"

    def test_create__at_a_month_end_stops_at_that_month(self, org, monkeypatch):
        freeze_today(monkeypatch, dt.date(2026, 3, 31))

        chart = VolumeChart.create(org)

        assert len(chart["rows"]) == 31
        assert chart["rows"][-1]["day"] == "2026-03-31"

    def test_create__at_a_short_month_end_stops_at_that_month(self, org, monkeypatch):
        freeze_today(monkeypatch, dt.date(2026, 2, 28))

        chart = VolumeChart.create(org)

        assert len(chart["rows"]) == 28
        assert chart["rows"][-1]["day"] == "2026-02-28"

    def test_create__at_a_year_end_stops_at_that_month(self, org, monkeypatch):
        freeze_today(monkeypatch, dt.date(2026, 12, 31))

        chart = VolumeChart.create(org)

        assert len(chart["rows"]) == 31
        assert chart["rows"][-1]["day"] == "2026-12-31"

    def test_create__reports_the_cumulative_volume(self, org, monkeypatch):
        freeze_today(monkeypatch, dt.date(2026, 9, 19))
        create_message(org, dt.date(2026, 8, 10))
        create_message(org, dt.date(2026, 9, 1))
        create_message(org, dt.date(2026, 9, 1))
        create_message(org, dt.date(2026, 9, 3))

        chart = VolumeChart.create(org)

        rows = chart["rows"]
        assert rows[0]["last_month"] == 0
        assert rows[0]["this_month"] == 2
        assert rows[2]["this_month"] == 3
        assert rows[9]["last_month"] == 1
        assert rows[18]["this_month"] == 3
        assert rows[19]["this_month"] is None
        assert rows[-1]["this_month"] is None

    def test_create__reports_the_month_total(self, org, monkeypatch):
        freeze_today(monkeypatch, dt.date(2026, 9, 19))
        create_message(org, dt.date(2026, 8, 10))
        create_message(org, dt.date(2026, 9, 1))
        create_message(org, dt.date(2026, 9, 18))

        chart = VolumeChart.create(org)

        assert chart["this_month_total"] == 2
        assert chart["rows"][-1]["last_month"] == 1

    def test_create__counts_received_mail(self, org, monkeypatch):
        freeze_today(monkeypatch, dt.date(2026, 9, 19))
        create_message(org, dt.date(2026, 8, 10))
        create_received_message(org, dt.date(2026, 8, 10))
        create_message(org, dt.date(2026, 9, 1))
        create_received_message(org, dt.date(2026, 9, 1))
        create_received_message(org, dt.date(2026, 9, 3))

        chart = VolumeChart.create(org)

        rows = chart["rows"]
        assert rows[0]["last_month"] == 0
        assert rows[0]["this_month"] == 2
        assert rows[2]["this_month"] == 3
        assert rows[9]["last_month"] == 2
        assert chart["this_month_total"] == 3

    def test_create__at_a_short_month_folds_the_previous_months_tail(
        self, org, monkeypatch
    ):
        freeze_today(monkeypatch, dt.date(2026, 2, 28))
        create_message(org, dt.date(2026, 1, 15))
        create_message(org, dt.date(2026, 1, 29))
        create_message(org, dt.date(2026, 1, 30))
        create_message(org, dt.date(2026, 1, 31))
        create_message(org, dt.date(2026, 2, 28))

        chart = VolumeChart.create(org)

        rows = chart["rows"]
        assert rows[13]["last_month"] == 0
        assert rows[14]["last_month"] == 1
        assert rows[-2]["last_month"] == 1
        assert rows[-1]["last_month"] == 4
        assert rows[-1]["this_month"] == 1
