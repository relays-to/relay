from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import SESSION_KEY

from root.middleware import SentryUserMiddleware


class FakeSession(dict):
    session_key = "session-key"


class UnreadSession(dict):
    """Fail the test when the middleware reads the session on success."""

    session_key = "session-key"

    def get(self, *args, **kwargs):
        raise AssertionError


class TestSentryUserMiddleware:
    def test_process_exception__sets_user_id(self):
        request = SimpleNamespace(session=FakeSession({SESSION_KEY: 42}))
        middleware = SentryUserMiddleware(lambda request: "response")

        with patch("root.middleware.sentry_sdk.set_user") as set_user:
            middleware.process_exception(request, RuntimeError())

        set_user.assert_called_once_with({"id": "42"})

    def test_process_exception__skips_anonymous_user(self):
        request = SimpleNamespace(session=FakeSession())
        request.session.session_key = None
        middleware = SentryUserMiddleware(lambda request: "response")

        with patch("root.middleware.sentry_sdk.set_user") as set_user:
            middleware.process_exception(request, RuntimeError())

        set_user.assert_not_called()

    def test_call__skips_session_on_success(self):
        request = SimpleNamespace(session=UnreadSession())
        middleware = SentryUserMiddleware(lambda request: "response")

        with patch("root.middleware.sentry_sdk.set_user") as set_user:
            response = middleware(request)

        assert response == "response"
        set_user.assert_not_called()
