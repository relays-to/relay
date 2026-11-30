import datetime as dt

import httpx
from django.conf import settings
from django.tasks import DEFAULT_TASK_QUEUE_NAME, task
from django.urls import reverse
from threadmill.retry import ExponentialBackoff

from .indexing import IndexNow, RateLimitError


@task(
    queue_name=DEFAULT_TASK_QUEUE_NAME,
    retry=ExponentialBackoff(
        base_delay=dt.timedelta(seconds=10),
        max_retries=3,
        expected_exceptions=(httpx.TransportError, RateLimitError),
    ),
)
def submit_domain_check(name: str) -> None:
    path = reverse("domain_check:detail", kwargs={"name": name})
    IndexNow.submit(f"{settings.PLATFORM_URL}{path}")
