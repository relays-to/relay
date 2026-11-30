import datetime as dt
from types import SimpleNamespace

from services.email.message.templatetags.message import scheduled_at

SCHEDULED_AT = dt.datetime(2026, 12, 1, 12, tzinfo=dt.UTC)


class TestScheduledAt:
    def test_scheduled_at__reads_the_field_of_an_outgoing_message(self):
        message = SimpleNamespace(scheduled_at=SCHEDULED_AT)

        assert scheduled_at(message) == SCHEDULED_AT

    def test_scheduled_at__follows_the_outgoing_child_of_a_base_message(self):
        message = SimpleNamespace(
            outgoingmessage=SimpleNamespace(scheduled_at=SCHEDULED_AT)
        )

        assert scheduled_at(message) == SCHEDULED_AT

    def test_scheduled_at__returns_none_without_an_outgoing_child(self):
        message = SimpleNamespace(outgoingmessage=None)

        assert scheduled_at(message) is None
