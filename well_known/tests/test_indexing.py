from http import HTTPStatus
from types import SimpleNamespace

import pytest

from well_known.indexing import IndexNow, RateLimitError


class Response:
    def __init__(self, status_code=200):
        self.status_code = status_code
        self.raised = False

    def raise_for_status(self):
        self.raised = True


@pytest.fixture
def post(monkeypatch):
    calls = []
    response = Response()

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return response

    monkeypatch.setattr("well_known.indexing.httpx.post", post)
    return SimpleNamespace(calls=calls, response=response)


def test_submit__posts_the_url_to_indexnow(post, settings):
    settings.INDEXNOW_KEY = "secret"

    IndexNow.submit("https://relay.example/domain-check/example.com/")

    assert post.calls == [
        (
            "https://api.indexnow.org/indexnow",
            {
                "json": {
                    "host": "relay.example",
                    "key": "secret",
                    "urlList": ["https://relay.example/domain-check/example.com/"],
                },
                "timeout": 10.0,
            },
        )
    ]
    assert post.response.raised


def test_submit__raises_a_rate_limit_error(monkeypatch, settings):
    settings.INDEXNOW_KEY = "secret"
    response = Response(HTTPStatus.TOO_MANY_REQUESTS)
    monkeypatch.setattr(
        "well_known.indexing.httpx.post", lambda *args, **kwargs: response
    )

    with pytest.raises(RateLimitError):
        IndexNow.submit("https://relay.example/domain-check/example.com/")

    assert not response.raised
