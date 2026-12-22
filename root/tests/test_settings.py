import importlib
import logging
from unittest import mock

import pytest
import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration

import root.settings


@pytest.fixture(autouse=True)
def restore_settings(monkeypatch):
    yield
    monkeypatch.undo()
    importlib.reload(root.settings)


def test_sentry_logging_integration__captures_stdlib_logs(monkeypatch):
    """Send stdlib log records to Sentry when a DSN is configured."""
    monkeypatch.setenv("SENTRY_DSN", "https://key@o1.ingest.sentry.io/2")
    monkeypatch.setenv("TEST", "false")
    monkeypatch.setenv("DEBUG", "false")

    with mock.patch.object(sentry_sdk, "init") as sentry_init:
        importlib.reload(root.settings)

    sentry_init.assert_called_once()
    logging_integration = next(
        integration
        for integration in sentry_init.call_args.kwargs["integrations"]
        if isinstance(integration, LoggingIntegration)
    )
    assert logging_integration._logs_handler.level == logging.INFO
    assert logging_integration._event_handler.level == logging.ERROR


def test_sentry__restricts_data_collection(monkeypatch):
    """Match the data collection of send_default_pii=False."""
    monkeypatch.setenv("SENTRY_DSN", "https://key@o1.ingest.sentry.io/2")
    monkeypatch.setenv("TEST", "false")
    monkeypatch.setenv("DEBUG", "false")

    with mock.patch.object(sentry_sdk, "init") as sentry_init:
        importlib.reload(root.settings)

    data_collection = sentry_init.call_args.kwargs["data_collection"]
    assert data_collection["user_info"] is False
    assert data_collection["http_bodies"] == []
    assert data_collection["database_query_data"] is False
    assert data_collection["queues"] is False
    assert data_collection["stack_frame_variables"] == {"mode": "denylist"}
