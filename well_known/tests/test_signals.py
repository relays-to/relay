import pytest
from django.apps import apps

from well_known.signals import queue_domain_check_submission

DomainCheck = apps.get_model("domains", "DomainCheck")


class Queue:
    def __init__(self):
        self.calls = []

    def enqueue(self, **kwargs):
        self.calls.append(kwargs)


@pytest.fixture
def queue(monkeypatch):
    queue = Queue()
    monkeypatch.setattr("well_known.signals.tasks.submit_domain_check", queue)
    return queue


@pytest.fixture
def indexnow_key(settings):
    settings.INDEXNOW_KEY = "secret"


@pytest.mark.django_db
class TestQueueDomainCheckSubmission:
    def test_save__enqueues_the_completed_check(
        self, queue, indexnow_key, django_capture_on_commit_callbacks
    ):
        check = DomainCheck.objects.create(
            name="example.com", status=DomainCheck.Status.RUNNING
        )
        check.status = DomainCheck.Status.COMPLETE

        with django_capture_on_commit_callbacks() as callbacks:
            check.save()

            assert queue.calls == []

        callbacks[0]()
        assert queue.calls == [{"name": "example.com"}]

    def test_save__skips_a_failed_check(
        self, queue, indexnow_key, django_capture_on_commit_callbacks
    ):
        with django_capture_on_commit_callbacks(execute=True):
            DomainCheck.objects.create(
                name="example.com", status=DomainCheck.Status.FAILED
            )

        assert queue.calls == []

    def test_save__skips_without_a_key(
        self, queue, settings, django_capture_on_commit_callbacks
    ):
        settings.INDEXNOW_KEY = ""

        with django_capture_on_commit_callbacks(execute=True):
            DomainCheck.objects.create(
                name="example.com", status=DomainCheck.Status.COMPLETE
            )

        assert queue.calls == []

    def test_queue_domain_check_submission__skips_raw_fixture_rows(
        self, queue, indexnow_key, django_capture_on_commit_callbacks
    ):
        check = DomainCheck.objects.create(
            name="example.com", status=DomainCheck.Status.RUNNING
        )
        check.status = DomainCheck.Status.COMPLETE

        with django_capture_on_commit_callbacks(execute=True):
            queue_domain_check_submission(sender=DomainCheck, instance=check, raw=True)

        assert queue.calls == []

    def test_save__keeps_the_check_when_enqueue_fails(
        self, queue, indexnow_key, django_capture_on_commit_callbacks
    ):
        calls = []

        def raise_error(**kwargs):
            calls.append(kwargs)
            raise RuntimeError

        queue.enqueue = raise_error
        check = DomainCheck.objects.create(
            name="example.com", status=DomainCheck.Status.RUNNING
        )
        check.status = DomainCheck.Status.COMPLETE

        with django_capture_on_commit_callbacks(execute=True):
            check.save()

        assert calls == [{"name": "example.com"}]
        assert (
            DomainCheck.objects.get(pk=check.pk).status == DomainCheck.Status.COMPLETE
        )
