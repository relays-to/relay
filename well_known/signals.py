from django.conf import settings
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from . import tasks


@receiver(post_save, sender="domains.DomainCheck")
def queue_domain_check_submission(sender, instance, raw, **kwargs):
    """Notify search engines after each completed scan."""
    if (
        not raw
        and settings.INDEXNOW_KEY
        and instance.status == instance.Status.COMPLETE
    ):
        transaction.on_commit(
            lambda: tasks.submit_domain_check.enqueue(name=instance.name),
            # The check is already stored, and a failed enqueue must not fail it.
            robust=True,
        )
