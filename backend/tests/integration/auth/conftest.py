import io

import pytest

from app.core.logging import configure_logging, remove_logging_handler


@pytest.fixture
def log_buffer():
    """Capture the app's JSON log output as raw text."""
    buf = io.StringIO()
    handler = configure_logging(stream=buf)
    yield buf
    remove_logging_handler(handler)
