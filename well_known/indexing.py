import datetime as dt
from http import HTTPStatus
from urllib.parse import urlsplit

import httpx
from django.conf import settings


class RateLimitError(Exception):
    """IndexNow asked the caller to slow down."""


class IndexNow:
    """
    Notify participating search engines that a page changed.

    The endpoint shares each submission with every participating search
    engine, so one request reaches each of them.
    """

    ENDPOINT = "https://api.indexnow.org/indexnow"
    TIMEOUT = dt.timedelta(seconds=10)

    @classmethod
    def submit(cls, url: str) -> None:
        """Notify the endpoint that a page was added, updated, or removed."""
        response = httpx.post(
            cls.ENDPOINT,
            json={
                "host": urlsplit(url).hostname,
                "key": settings.INDEXNOW_KEY,
                "urlList": [url],
            },
            timeout=cls.TIMEOUT.total_seconds(),
        )
        if response.status_code == HTTPStatus.TOO_MANY_REQUESTS:
            raise RateLimitError
        response.raise_for_status()
