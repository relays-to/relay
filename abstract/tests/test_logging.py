import json
import logging

import pytest

from abstract.logging import json_formatter


def format_log_record(record: logging.LogRecord) -> dict[str, object]:
    return json.loads(json_formatter().format(record))


def test_json_formatter__standard_library_record():
    record = logging.LogRecord(
        "demo", logging.WARNING, __file__, 1, "Hello %s", ("world",), None
    )

    formatted = format_log_record(record)

    assert formatted["message"] == "Hello world"
    assert formatted["level"] == "warning"
    assert formatted["logger"] == "demo"
    assert formatted["time"].endswith("Z")


def test_json_formatter__extra_fields():
    record = logging.LogRecord("demo", logging.INFO, __file__, 1, "Sent", (), None)
    record.message_id = "abc"

    assert format_log_record(record)["message_id"] == "abc"


def test_json_formatter__formats_exceptions():
    with pytest.raises(ValueError, match="boom") as error:
        raise ValueError("boom")
    record = logging.LogRecord(
        "demo", logging.ERROR, __file__, 1, "Failed", (), error.value
    )

    assert "ValueError: boom" in format_log_record(record)["exception"]
