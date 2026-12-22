import pytest

from domains.models import Domain
from services.email.mta.models import Webhook


@pytest.mark.django_db
def test_synchronize_webhook_address_patterns__domain_rename_synchronizes_pattern(
    org,
):
    domain = Domain.objects.create(name="example.com", org=org)
    webhooks = [
        Webhook.objects.create(
            org=org,
            url=f"https://example.com/{prefix}",
            address_pattern=f"{prefix}@example.com",
            domain=domain,
        )
        for prefix in ("support", "alerts")
    ]

    domain.name = "renamed.example.com"
    domain.save(update_fields=["name"])

    for webhook, prefix in zip(webhooks, ("support", "alerts"), strict=True):
        webhook.refresh_from_db()
        assert webhook.address_pattern == f"{prefix}@renamed.example.com"


@pytest.mark.django_db
def test_synchronize_webhook_address_patterns__other_domain_update_keeps_pattern(
    org,
):
    domain = Domain.objects.create(name="example.com", org=org)
    webhook = Webhook.objects.create(
        org=org,
        url="https://example.com/hook",
        address_pattern="support@example.com",
        domain=domain,
    )

    domain.verified_at = None
    domain.save(update_fields=["verified_at"])

    webhook.refresh_from_db()
    assert webhook.address_pattern == "support@example.com"
