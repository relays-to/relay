from contextlib import contextmanager
from functools import wraps

from django.core.signals import request_finished, request_started


@contextmanager
def request_scope(function):
    """
    Emit `request_started` and `request_finished` around a non-HTTP request.

    Django's built-in receivers run for the request unit, so pooled database
    connections return to the pool and the query log resets as for HTTP.
    """
    request_started.send(sender=function)
    try:
        yield
    finally:
        request_finished.send(sender=function)


def request_scoped(function):
    """Emit `request_started` and `request_finished` around a non-HTTP request."""

    @wraps(function)
    def wrapper(*args, **kwargs):
        with request_scope(function):
            return function(*args, **kwargs)

    return wrapper
