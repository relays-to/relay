"""Logging configuration shared by Django and Granian."""

import logging

import structlog

# Runs for structlog events and for records from the standard library.
# Renderers format exceptions themselves, so never add format_exc_info here.
PROCESSORS = [
    structlog.contextvars.merge_contextvars,
    structlog.stdlib.add_log_level,
    structlog.stdlib.add_logger_name,
    structlog.stdlib.ExtraAdder(),
    structlog.stdlib.PositionalArgumentsFormatter(),
    structlog.processors.TimeStamper(fmt="iso", utc=True, key="time"),
    structlog.processors.StackInfoRenderer(),
]


def configure_structlog() -> None:
    """Route structlog events through the standard library logging config."""
    structlog.configure(
        processors=[
            *PROCESSORS,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )


def json_formatter() -> logging.Formatter:
    """Create the formatter for Django's and Granian's logging config."""
    return structlog.stdlib.ProcessorFormatter(
        # JSON cannot serialise `exc_info`, and Dozzle reads `message`.
        processors=[
            structlog.processors.format_exc_info,
            structlog.processors.EventRenamer("message"),
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(),
        ],
        foreign_pre_chain=PROCESSORS,
    )


def console_formatter() -> logging.Formatter:
    """Create the colorized formatter for local development."""
    return structlog.stdlib.ProcessorFormatter(
        processors=[
            drop_queued_message,
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.dev.ConsoleRenderer(
                timestamp_key="time",
                exception_formatter=structlog.dev.rich_traceback,
            ),
        ],
        foreign_pre_chain=PROCESSORS,
    )


def drop_queued_message(logger, name, event_dict):
    """Drop the duplicate `message` that QueueHandler adds to worker records."""
    if event_dict.get("message") == event_dict.get("event"):
        event_dict.pop("message")
    return event_dict
