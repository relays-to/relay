import pytest

from well_known.tasks import submit_domain_check


class IndexNowStub:
    def __init__(self):
        self.urls = []

    def submit(self, url):
        self.urls.append(url)


@pytest.fixture
def indexnow(monkeypatch):
    stub = IndexNowStub()
    monkeypatch.setattr("well_known.tasks.IndexNow", stub)
    return stub


def test_submit_domain_check__submits_the_detail_page(indexnow, settings):
    settings.PLATFORM_URL = "https://relay.example"

    submit_domain_check.func(name="example.com")

    assert indexnow.urls == ["https://relay.example/domain-check/example.com/"]
