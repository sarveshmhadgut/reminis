import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.service import (
    assert_thread_access,
    extract_interrupt_info,
    extract_text_content,
    format_sse,
    stream_workflow_events,
)


def test_format_sse_serializes_data_frame() -> None:
    """format_sse formats a JSON payload as an SSE data frame."""
    frame: str = format_sse({"type": "token", "content": "hello"})
    assert frame.startswith("data: ")
    assert frame.endswith("\n\n")
    assert json.loads(frame.removeprefix("data: ").strip()) == {"type": "token", "content": "hello"}


def test_extract_text_content_variants() -> None:
    """extract_text_content handles strings, block lists, and empty inputs."""
    assert extract_text_content("hello") == "hello"
    assert extract_text_content([{"text": "a"}, {"text": "b"}]) == "ab"
    assert extract_text_content(["x", "y"]) == "xy"
    assert extract_text_content(None) == ""


def test_extract_interrupt_info() -> None:
    """extract_interrupt_info extracts interrupt status and required tool names."""
    not_interrupted = SimpleNamespace(tasks=())
    assert extract_interrupt_info(not_interrupted) == (False, [])  # type: ignore[arg-type]

    interrupted = SimpleNamespace(
        tasks=(SimpleNamespace(interrupts=(SimpleNamespace(value={"required_tools": ["web_search", "math"]}),)),)
    )
    assert extract_interrupt_info(interrupted) == (True, ["web_search", "math"])  # type: ignore[arg-type]

    malformed = SimpleNamespace(tasks=(SimpleNamespace(interrupts=(SimpleNamespace(value="bad"),)),))
    assert extract_interrupt_info(malformed) == (True, [])  # type: ignore[arg-type]


def test_assert_thread_access_denies_non_owner() -> None:
    """assert_thread_access raises PermissionError when thread ownership check fails."""
    with patch("app.service.verify_thread_owner", return_value=False):
        with pytest.raises(PermissionError, match="Access denied"):
            assert_thread_access(thread_id="t1", user_id="u1")


def test_stream_workflow_events_sanitizes_internal_errors() -> None:
    """stream_workflow_events emits a generic error SSE frame without leaking internal exceptions."""
    with (
        patch("app.service.assert_thread_access"),
        patch("app.service.load_thread_mapping", return_value={}),
        patch("app.service.get_active_document", return_value=None),
        patch("app.service.get_workflow", side_effect=RuntimeError("secret-db-password-leak")),
    ):
        frames: list[str] = list(stream_workflow_events(thread_id="t1", user_id="u1", message="hi"))

    assert len(frames) == 1
    payload = json.loads(frames[0].removeprefix("data: ").strip())
    assert payload["type"] == "error"
    assert "secret-db-password-leak" not in payload["detail"]
